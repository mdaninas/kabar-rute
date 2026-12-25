"""Tahap 3: menempelkan bukti dari data/bukti.csv ke perubahan yang ditemukan."""

import csv
import os
from pathlib import Path

import psycopg
from psycopg.rows import namedtuple_row
from psycopg.types.json import Jsonb

# Kolom "tentang" di bukti.csv menentukan jenis perubahan yang dibuktikan. Berita soal tarif
# tidak boleh dipakai sebagai bukti bahwa rutenya pindah jalur.
KINDS = {
    "jalur": ["route_removed", "route_added", "stop_removed_from_route", "stop_added_to_route"],
    "nama": ["route_renamed", "stop_renamed"],
    "tarif": ["fare_changed"],
}


def evidence_path() -> Path:
    default = Path(__file__).resolve().parent.parent / "data" / "bukti.csv"
    return Path(os.environ.get("EVIDENCE_PATH", default))


def read_evidence() -> list[dict[str, str]]:
    with evidence_path().open(encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def add_evidence(row: dict[str, str]) -> None:
    """Tambahkan satu baris di akhir bukti.csv."""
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
