"""Tahap 3: menempelkan bukti dari data/bukti.csv ke perubahan yang ditemukan."""

import csv
import os
from contextlib import contextmanager
from datetime import date
from pathlib import Path

import psycopg
from psycopg.rows import namedtuple_row
from psycopg.types.json import Jsonb

from app.text import is_link, say_list

COLUMNS = ["jenis_objek", "objek_id", "tentang", "hanya_halte", "judul", "verdict", "berlaku_sejak",
           "pengganti", "rute_pengganti", "sumber_url"]  # versi_data boleh tidak ada
# Kolom "tentang" di bukti.csv menentukan jenis perubahan yang dibuktikan. Berita soal tarif
# tidak boleh dipakai sebagai bukti bahwa rutenya pindah jalur.
KINDS = {
    "jalur": ["route_removed", "route_added", "stop_removed_from_route", "stop_added_to_route"],
    "nama": ["route_renamed", "stop_renamed"],
    "tarif": ["fare_changed"],
}
CHOICES = {
    "jenis_objek": ["rute", "halte"],
    "tentang": [*KINDS],
    "verdict": ["real", "seasonal", "late_data", "name_only", "data_fix"],
}


class EvidenceError(Exception):
    """bukti.csv belum bisa dipakai. Pesannya ditulis untuk pemilik aplikasi."""


@contextmanager
def explained():
    """Masalah waktu membuka filenya dijelaskan dengan kalimat biasa."""
    try:
        yield
    except OSError as error:
        raise EvidenceError(f"bukti.csv tidak bisa dibuka ({error.strerror}). "
                            "Kalau sedang terbuka di Excel, tutup dulu.") from error
    except UnicodeDecodeError as error:
        raise EvidenceError("bukti.csv harus disimpan dengan encoding UTF-8.") from error


def evidence_path() -> Path:
    default = Path(__file__).resolve().parent.parent / "data" / "bukti.csv"
    return Path(os.environ.get("EVIDENCE_PATH", default))


@explained()
def read_evidence() -> list[dict[str, str]]:
    """Semua baris bukti.csv. Filenya bisa diisi dengan tangan, jadi salah ketiknya dicari dulu."""
    with evidence_path().open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        if missing := [name for name in COLUMNS if name not in (reader.fieldnames or [])]:
            raise EvidenceError(f"Di bukti.csv tidak ada kolom {say_list(missing)}. "
                                "Periksa ejaannya, dan pastikan pemisah kolomnya koma.")
        rows = []
        for row in reader:
            if mistake := find_mistake(row):
                raise EvidenceError(f"Di bukti.csv baris {reader.line_num}, {mistake}.")
            rows.append(row)
    return rows


def find_mistake(row: dict[str, str]) -> str | None:
    """Salah ketik di satu baris. Tanpa ini, buktinya diam-diam menempel ke perubahan yang salah."""
    if None in row or None in row.values():
        return "jumlah kolomnya tidak pas. Isi yang memuat koma harus diapit tanda kutip dua"
    for column, choices in CHOICES.items():
        if row[column] not in choices:
            return f"isi {column} harus {say_list(choices, 'atau')}, bukan “{row[column]}”"
    for column in ("berlaku_sejak", "versi_data"):
        if (day := row.get(column)) and not is_date(day):
            return f"isi {column} harus tanggal seperti 2026-07-01, bukan “{day}”"
    for column in ("objek_id", "judul"):
        if not row[column]:
            return f"{column} masih kosong"
    for_riders = row["verdict"] in ("real", "seasonal")  # yang ini wajib punya sumber
    if (for_riders or row["sumber_url"]) and not is_link(row["sumber_url"]):
        return "sumber_url harus tautan yang diawali http:// atau https://"
    return None


def is_date(text: str) -> bool:
    """Hanya bentuk 2026-07-01, karena 07/01/2026 bisa berarti 7 Januari atau 1 Juli."""
    try:
        return date.fromisoformat(text).isoformat() == text
    except ValueError:
        return False


@explained()
def add_evidence(row: dict[str, str]) -> None:
    """Tambahkan satu baris di akhir bukti.csv."""
    if mistake := find_mistake(row):  # supaya filenya selalu bisa dibaca lagi
        raise EvidenceError(f"Kabar ini tidak bisa disimpan, karena {mistake}.")
    path = evidence_path()
    with path.open(encoding="utf-8-sig", newline="") as file:
        columns = next(csv.reader(file))
    ends_with_newline = path.read_bytes().endswith(b"\n")
    with path.open("a", encoding="utf-8", newline="") as file:
        if not ends_with_newline:
            file.write("\n")
        csv.DictWriter(file, columns, extrasaction="ignore", lineterminator="\n").writerow(row)


def link_evidence(conn: psycopg.Connection, evidence: list[dict[str, str]]) -> None:
    """Buat satu kejadian per baris bukti, lalu tandai perubahan yang dijelaskannya."""
    with conn.transaction():
        conn.execute("DELETE FROM events")
        # Bukti halte diproses belakangan supaya menang kalau rutenya juga punya bukti sendiri
        for row in sorted(evidence, key=lambda row: row["jenis_objek"] == "halte"):
            event_id = conn.execute(
                """INSERT INTO events (title, verdict, effective_date, impact, evidence_url)
                   VALUES (%s, %s, %s, %s, %s) RETURNING event_id""",
                [
                    row["judul"], row["verdict"], row["berlaku_sejak"] or None,
                    Jsonb({
                        "pengganti": row["pengganti"] or None,
                        "rute_pengganti": row["rute_pengganti"].split(),
                    }),
                    row["sumber_url"] or None,
                ],
            ).fetchone()[0]
            changes = explained_by(conn, row)
            conn.execute("UPDATE changes SET event_id = %s WHERE change_id = ANY(%s)",
                         [event_id, [change.change_id for change in changes]])
            if not changes:
                print(f"Peringatan: bukti \"{row['judul']}\" tidak cocok dengan perubahan apa pun.")


def explained_by(conn: psycopg.Connection, row: dict[str, str]) -> list:
    """Perubahan yang dijelaskan satu baris bukti.

    Rute yang sama bisa berubah beberapa kali, sedangkan satu berita cuma tentang satu kejadian.
    Jadi yang diambil hanya perubahan yang waktunya paling dekat. Kalau beritanya menyebut nama
    haltenya, yang paling dekat dicari untuk tiap halte. Rute musiman memang datang dan pergi,
    jadi semua perubahannya diambil.
    """
    return [change for change in matching_changes(conn, row)
            if change.nearness == 1 or row["verdict"] == "seasonal"]


def matching_changes(conn: psycopg.Connection, row: dict[str, str]) -> list:
    """Semua perubahan rute atau halte ini, mulai dari yang waktunya paling dekat.

    gap adalah jaraknya dalam hari: 0 kalau tanggalnya di antara kedua versi data. Kalau tanggalnya
    tidak ada, yang paling dekat berarti yang paling baru.
    """
    target = "place_id" if row["jenis_objek"] == "halte" else "route_id"
    return conn.cursor(row_factory=namedtuple_row).execute(
        f"""SELECT c.*, f.feed_date AS seen_after, t.feed_date AS seen_by, gap,
                   (SELECT stop_name FROM stops s WHERE s.stop_id = c.place_id
                    AND s.version_id IN (c.from_version, c.to_version) LIMIT 1) AS place_name,
                   rank() OVER (PARTITION BY CASE WHEN %(only)s::text[] <> '{{}}' THEN place_id END
                                ORDER BY gap, t.feed_date DESC) AS nearness
            FROM changes c
            JOIN feed_versions f ON f.version_id = c.from_version
            JOIN feed_versions t ON t.version_id = c.to_version
            CROSS JOIN LATERAL greatest(f.feed_date - %(day)s::date + 1,
                                        %(day)s::date - t.feed_date, 0) AS gap
            WHERE {target} = %(object)s AND kind = ANY(%(kinds)s)
              AND (%(only)s::text[] = '{{}}' OR place_id = ANY(%(only)s))
            ORDER BY gap, t.feed_date DESC""",
        {
            "object": row["objek_id"],
            "kinds": KINDS[row["tentang"]],
            "only": row["hanya_halte"].split(),
            "day": row.get("versi_data") or row["berlaku_sejak"] or None,
        },
    ).fetchall()
