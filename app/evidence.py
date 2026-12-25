"""Tahap 3: menempelkan bukti dari data/bukti.csv ke perubahan yang ditemukan."""

import csv
import os
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

# Kolom "tentang" di bukti.csv menentukan jenis perubahan yang dibuktikan. Berita soal tarif
# tidak boleh dipakai sebagai bukti bahwa rutenya pindah jalur.
KINDS = {
    "jalur": ["route_removed", "route_added", "stop_removed_from_route", "stop_added_to_route"],
    "nama": ["route_renamed", "stop_renamed"],
    "tarif": ["fare_changed"],
}


COLUMNS = ["jenis_objek", "objek_id", "tentang", "hanya_halte", "judul", "verdict",
           "berlaku_sejak", "pengganti", "rute_pengganti", "sumber_url"]


def evidence_path() -> Path:
    default = Path(__file__).resolve().parent.parent / "data" / "bukti.csv"
    return Path(os.environ.get("EVIDENCE_PATH", default))


def read_evidence() -> list[dict[str, str]]:
    with evidence_path().open(encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def add_evidence(row: dict[str, str]) -> None:
    """Tambahkan satu baris di akhir bukti.csv."""
    path = evidence_path()
    ends_with_newline = path.read_bytes().endswith(b"\n")
    with path.open("a", encoding="utf-8", newline="") as file:
        if not ends_with_newline:
            file.write("\n")
        csv.DictWriter(file, COLUMNS, lineterminator="\n").writerow(row)


def link_evidence(
    conn: psycopg.Connection, evidence: list[dict[str, str]], old: int, new: int
) -> None:
    """Buat satu kejadian per baris bukti, lalu tandai perubahan yang dijelaskannya."""
    # Bukti halte diproses belakangan supaya menang kalau rutenya juga punya bukti sendiri
    rows = sorted(evidence, key=lambda row: row["jenis_objek"] == "halte")

    pair = {"old": old, "new": new}
    with conn.transaction():
        conn.execute(
            "DELETE FROM events WHERE from_version = %(old)s AND to_version = %(new)s", pair
        )
        for row in rows:
            event_id = conn.execute(
                """INSERT INTO events (from_version, to_version, title, verdict,
                                       effective_date, impact, evidence_url)
                   VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING event_id""",
                [
                    old, new, row["judul"], row["verdict"], row["berlaku_sejak"] or None,
                    Jsonb({
                        "pengganti": row["pengganti"] or None,
                        "rute_pengganti": row["rute_pengganti"].split(),
                    }),
                    row["sumber_url"] or None,
                ],
            ).fetchone()[0]

            target = "place_id" if row["jenis_objek"] == "halte" else "route_id"
            linked = conn.execute(
                f"""UPDATE changes SET event_id = %(event)s
                    WHERE from_version = %(old)s AND to_version = %(new)s
                      AND {target} = %(object)s AND kind = ANY(%(kinds)s)
                      AND (%(only)s::text[] = '{{}}' OR place_id = ANY(%(only)s))""",
                pair | {
                    "event": event_id,
                    "object": row["objek_id"],
                    "kinds": KINDS[row["tentang"]],
                    "only": row["hanya_halte"].split(),
                },
            ).rowcount
            if linked == 0:
                print(f"Peringatan: bukti \"{row['judul']}\" tidak cocok dengan perubahan apa pun.")
