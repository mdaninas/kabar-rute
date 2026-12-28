"""Menjalankan tahap 1 sampai 3: muat data, cari bedanya, tempelkan bukti.

Aman dijalankan berkali-kali. Jalankan dengan: python -m app.prepare
"""

import hashlib
from collections.abc import Sequence
from itertools import pairwise
from pathlib import Path

import psycopg

from app.compare import compare
from app.db import connect
from app.evidence import link_evidence, read_evidence
from app.load import load_feed, sha256

ROOT = Path(__file__).resolve().parent.parent


def prepare(conn: psycopg.Connection, feeds: Sequence[Path] = ()) -> None:
    """Samakan isi database dengan semua ZIP di folder data dan bukti.csv."""
    feeds = sorted(feeds or (ROOT / "data").glob("*.zip"))
    if len(feeds) < 2:
        raise SystemExit("Butuh paling sedikit dua ZIP data rute di folder data, "
                         "misalnya 2026-03-14.zip dan 2026-11-21.zip.")
    create_tables(conn)
    # ZIP yang sudah dihapus atau diganti di folder data ikut dibuang dari database
    conn.execute("DELETE FROM feed_versions WHERE sha256 <> ALL(%s)", [[*map(sha256, feeds)]])
    versions = [load_feed(conn, feed) for feed in feeds]
    conn.execute("ANALYZE")  # tanpa ini, membandingkan data yang baru dimuat 40 detik lebih lama
    with conn.transaction():
        conn.execute("DELETE FROM changes")
        for old, new in pairwise(versions):
            compare(conn, old, new)
        link_evidence(conn, read_evidence())


def create_tables(conn: psycopg.Connection) -> None:
    """Jalankan schema.sql kalau tabelnya belum ada, atau kalau isi filenya sudah berubah.

    Tabel di inbox.sql hanya dibuat kalau belum ada, karena isinya tidak bisa dimuat ulang.
    """
    schema = (ROOT / "db" / "schema.sql").read_text(encoding="utf-8")
    fingerprint = hashlib.sha256(schema.encode()).hexdigest()
    applied = conn.execute(
        "SELECT obj_description(to_regclass('feed_versions'), 'pg_class')"
    ).fetchone()[0]
    if applied != fingerprint:
        conn.execute(schema)
        conn.execute(f"COMMENT ON TABLE feed_versions IS '{fingerprint}'")
    conn.execute((ROOT / "db" / "inbox.sql").read_text(encoding="utf-8"))


def report(conn: psycopg.Connection) -> None:
    for day, routes, stops in conn.execute(
        """SELECT to_char(feed_date, 'DD-MM-YYYY'),
                  (SELECT count(*) FROM routes r WHERE r.version_id = v.version_id),
                  (SELECT count(*) FROM stops s WHERE s.version_id = v.version_id)
           FROM feed_versions v ORDER BY feed_date"""
    ):
        print(f"Data {day}: {routes} rute, {stops} titik henti")
    changes, places = conn.execute(
        """SELECT (SELECT count(*) FROM changes),
                  (SELECT count(DISTINCT place_id) FROM place_news)"""
    ).fetchone()
    print(f"Perubahan yang ditemukan: {changes}")
    print(f"Halte yang punya kabar dan ada buktinya: {places}")


if __name__ == "__main__":
    with connect() as connection:
        prepare(connection)
        report(connection)
