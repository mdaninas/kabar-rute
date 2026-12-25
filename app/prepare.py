"""Menjalankan tahap 1 sampai 3: muat data, cari bedanya, tempelkan bukti.

Aman dijalankan berkali-kali. Jalankan dengan: python -m app.prepare
"""

from pathlib import Path

import psycopg

from app.compare import compare
from app.db import connect
from app.evidence import link_evidence, read_evidence
from app.load import load_feed

ROOT = Path(__file__).resolve().parent.parent


def prepare(conn: psycopg.Connection) -> tuple[int, int]:
    """Kembalikan version_id versi lama dan versi baru yang dibandingkan."""
    if not conn.execute("SELECT to_regclass('feed_versions')").fetchone()[0]:
        conn.execute((ROOT / "db" / "schema.sql").read_text(encoding="utf-8"))

    feeds = sorted((ROOT / "data").glob("*.zip"))
    if len(feeds) < 2:
        raise SystemExit("Butuh dua ZIP data rute di folder data, misalnya 2026-03-14.zip.")
    versions = [load_feed(conn, feed) for feed in feeds]

    old, new = versions[0], versions[-1]
    compare(conn, old, new)
    link_evidence(conn, read_evidence(), old, new)
    return old, new


def report(conn: psycopg.Connection, old: int, new: int) -> None:
    pair = {"old": old, "new": new}
    for day, routes, stops in conn.execute(
        """SELECT to_char(feed_date, 'DD-MM-YYYY'),
                  (SELECT count(*) FROM routes r WHERE r.version_id = v.version_id),
                  (SELECT count(*) FROM stops s WHERE s.version_id = v.version_id)
           FROM feed_versions v WHERE version_id IN (%(old)s, %(new)s) ORDER BY feed_date""",
        pair,
    ):
        print(f"Data {day}: {routes} rute, {stops} titik henti")
    changes, places = conn.execute(
        """SELECT (SELECT count(*) FROM changes
                   WHERE from_version = %(old)s AND to_version = %(new)s),
                  (SELECT count(DISTINCT place_id) FROM place_news
                   WHERE from_version = %(old)s AND to_version = %(new)s)""",
        pair,
    ).fetchone()
    print(f"Perubahan yang ditemukan: {changes}")
    print(f"Halte yang punya kabar dan ada buktinya: {places}")


if __name__ == "__main__":
    with connect() as connection:
        report(connection, *prepare(connection))
