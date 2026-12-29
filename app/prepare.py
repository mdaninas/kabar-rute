"""Menjalankan tahap 1 sampai 3: muat data, cari bedanya, tempelkan bukti.

Aman dijalankan berkali-kali. Jalankan dengan: python -m app.prepare
"""

import hashlib
import sys
from collections.abc import Sequence
from contextlib import contextmanager
from itertools import pairwise
from pathlib import Path

import psycopg
from psycopg.rows import namedtuple_row

from app.compare import compare
from app.db import connect
from app.evidence import EvidenceError, link_evidence, read_evidence
from app.feeds import FEEDS, Feed, find_new
from app.load import load_feed
from app.network import Network
from app.places import load_places
from app.telegram import set_up
from app.text import say_list

ROOT = Path(__file__).resolve().parent.parent


def prepare(conn: psycopg.Connection, feeds: Sequence[Feed] = ()) -> None:
    """Samakan isi database dengan daftar versi data dan bukti.csv."""
    evidence = read_evidence()  # paling dulu, supaya salah ketiknya langsung ketahuan
    with changing(conn):
        create_tables(conn)
        feeds = feeds or known_feeds(conn)
        # Versi yang tidak ada di daftar ikut dibuang dari database
        conn.execute("DELETE FROM feed_versions WHERE code <> ALL(%s)", [[feed.code for feed in feeds]])
        for feed in feeds:
            load_feed(conn, feed)
        find_changes(conn, evidence)


def update(conn: psycopg.Connection) -> bool:
    """Tambahkan versi yang lebih baru, kalau ada. Kalau bermasalah, data yang lama tetap dipakai."""
    try:
        feed = find_new(known_feeds(conn))
        if feed is None:
            return False
        with changing(conn):
            load_feed(conn, feed)
            refuse_if_incomplete(conn)
            conn.execute("INSERT INTO known_feeds VALUES (%s) ON CONFLICT DO NOTHING", [feed.code])
            find_changes(conn, read_evidence())
            refuse_if_unusable(conn)
        return True
    except Exception as error:  # noqa: BLE001 (apa pun masalahnya, aplikasinya harus tetap bisa dibuka)
        print(f"Peringatan: data yang lebih baru belum bisa dipakai. {error!r}")
        return False


@contextmanager
def changing(conn: psycopg.Connection):
    """Semua isinya berubah sekaligus. Kalau gagal di tengah jalan, tidak ada yang berubah."""
    with conn.transaction():
        # Pemasangan versi baru dan pengecekan harian bisa kebetulan jalan bersamaan, jadi bergantian
        conn.execute("SELECT pg_advisory_xact_lock(1)")
        yield


def known_feeds(conn: psycopg.Connection) -> list[Feed]:
    found = conn.execute("SELECT code FROM known_feeds").fetchall()
    return sorted({*FEEDS, *(Feed(code) for (code,) in found)})


def refuse_if_incomplete(conn: psycopg.Connection) -> None:
    """Jaring pengaman, karena data baru langsung dipakai tanpa dilihat orang dulu."""
    new, old = conn.execute(
        """SELECT (SELECT count(*) FROM routes r WHERE r.version_id = v.version_id),
                  (SELECT count(*) FROM stop_times s WHERE s.version_id = v.version_id)
           FROM feed_versions v ORDER BY feed_date DESC LIMIT 2"""
    ).fetchall()
    if new[0] < 0.8 * old[0] or new[1] < 0.8 * old[1]:
        raise ValueError("Isinya berkurang lebih dari seperlima, jadi mungkin tidak lengkap.")


def refuse_if_unusable(conn: psycopg.Connection) -> None:
    """Coba susun data barunya seperti di halaman web. Kalau ada yang janggal, lebih baik gagal di sini."""
    reader = conn.cursor(row_factory=namedtuple_row)
    [version_id] = reader.execute(
        "SELECT version_id FROM feed_versions ORDER BY feed_date DESC LIMIT 1").fetchone()
    known = load_places(reader, [version_id]).names
    passed = {place_id for trip in Network(reader, version_id).trips for place_id, _ in trip.stops}
    if missing := sorted(passed - known.keys()):
        raise ValueError(f"Halte {say_list(missing[:3])} dilewati bus, tetapi tidak ada di daftar halte.")


def find_changes(conn: psycopg.Connection, evidence: list[dict[str, str]]) -> None:
    """Bandingkan tiap dua versi yang berurutan, lalu tempelkan buktinya."""
    versions = [version_id for (version_id,) in conn.execute(
        "SELECT version_id FROM feed_versions ORDER BY feed_date")]
    conn.execute("DELETE FROM changes")
    for old, new in pairwise(versions):
        compare(conn, old, new)
    link_evidence(conn, evidence)
    # Dicatat kapan pertama kali tampil, supaya app/alerts.py tahu mana yang baru
    conn.execute(
        """INSERT INTO known_news (place_id, kind, route_id, seen_by)
           SELECT DISTINCT place_id, kind, coalesce(route_id, ''), seen_by
           FROM place_news WHERE is_latest
           ON CONFLICT DO NOTHING""")
    conn.execute("ANALYZE")  # supaya PostgreSQL tahu cara tercepat membaca isi yang baru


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
        try:
            prepare(connection)
        except EvidenceError as error:  # salah ketik, jadi cukup pesannya saja
            sys.exit(f"Berhenti: {error}")
        update(connection)
        set_up(connection)
        report(connection)
