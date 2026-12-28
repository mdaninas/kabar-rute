"""Koneksi ke PostgreSQL, dan pengaturan yang disimpan di dalamnya."""

import os

import psycopg


def database_url() -> str:
    return os.environ.get(
        "DATABASE_URL", "postgresql://kabar:kabar@localhost:5432/kabar_rute"
    )


def connect() -> psycopg.Connection:
    # autocommit: tiap blok "with conn.transaction()" langsung tersimpan begitu selesai
    return psycopg.connect(database_url(), autocommit=True)


def get_setting(conn: psycopg.Connection, name: str) -> str | None:
    found = conn.execute("SELECT value FROM settings WHERE name = %s", [name]).fetchone()
    return found and found[0]


def set_setting(conn: psycopg.Connection, name: str, value: str | None) -> None:
    """Simpan satu pengaturan. None berarti dihapus."""
    conn.execute("DELETE FROM settings WHERE name = %s", [name])
    if value is not None:
        conn.execute("INSERT INTO settings (name, value) VALUES (%s, %s)", [name, value])
