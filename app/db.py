"""Koneksi ke PostgreSQL, dan pengaturan yang disimpan di dalamnya."""

import os
from datetime import UTC, datetime, timedelta

import psycopg
from psycopg.rows import namedtuple_row
from psycopg_pool import ConnectionPool

MAX_WAIT = 10  # detik. Database online yang sedang tidur biasanya bangun jauh lebih cepat dari ini.
# Database online lewat PgBouncer, yang bisa menolak kueri yang disimpan di sisi server
OPTIONS = {"prepare_threshold": None, "connect_timeout": MAX_WAIT}


def database_url() -> str:
    return os.environ.get(
        "DATABASE_URL", "postgresql://kabar:kabar@localhost:5432/kabar_rute"
    )


def connect() -> psycopg.Connection:
    # autocommit: tiap blok "with conn.transaction()" langsung tersimpan begitu selesai
    return psycopg.connect(database_url(), autocommit=True, **OPTIONS)


def open_pool() -> ConnectionPool:
    """Koneksi yang dipakai bergantian oleh halaman web."""
    return ConnectionPool(
        database_url(), min_size=1, max_size=4, kwargs=OPTIONS | {"row_factory": namedtuple_row},
        timeout=MAX_WAIT,
        # Kalau databasenya mati, percobaan yang baru dimulai waktu ada pengunjung berikutnya. Tanpa ini,
        # jeda antarpercobaannya makin panjang, jadi situsnya bisa telat pulih beberapa menit.
        reconnect_timeout=MAX_WAIT,
        # Database online tidur kalau lama tidak dipakai, dan semua koneksinya putus
        check=ConnectionPool.check_connection,
    )


def get_setting(conn: psycopg.Connection, name: str) -> str | None:
    found = conn.execute("SELECT value FROM settings WHERE name = %s", [name]).fetchone()
    return found and found[0]


def set_setting(conn: psycopg.Connection, name: str, value: str | None) -> None:
    """Simpan satu pengaturan. None berarti dihapus."""
    if value is None:
        conn.execute("DELETE FROM settings WHERE name = %s", [name])
    else:
        conn.execute("""INSERT INTO settings (name, value) VALUES (%s, %s)
                        ON CONFLICT (name) DO UPDATE SET value = excluded.value""", [name, value])


def is_due(conn: psycopg.Connection, name: str, every: timedelta) -> bool:
    """Apakah pekerjaan yang berkala sudah waktunya diulang, dilihat dari waktu terakhirnya."""
    last = get_setting(conn, name)
    return not last or datetime.now(UTC) - datetime.fromisoformat(last) >= every


def set_done(conn: psycopg.Connection, name: str) -> None:
    set_setting(conn, name, datetime.now(UTC).isoformat())


def claim(conn: psycopg.Connection, name: str, every: timedelta) -> bool:
    """Seperti is_due, lalu langsung dicatat. Dari dua yang datang bersamaan, hanya satu yang dapat."""
    now = datetime.now(UTC)
    return conn.execute(
        """INSERT INTO settings (name, value) VALUES (%s, %s)
           ON CONFLICT (name) DO UPDATE SET value = excluded.value
           WHERE settings.value::timestamptz <= %s RETURNING name""",
        [name, now.isoformat(), now - every],
    ).fetchone() is not None
