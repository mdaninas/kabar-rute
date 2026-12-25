"""Koneksi ke PostgreSQL."""

import os

import psycopg


def database_url() -> str:
    return os.environ.get(
        "DATABASE_URL", "postgresql://kabar:kabar@localhost:5432/kabar_rute"
    )


def connect() -> psycopg.Connection:
    # autocommit: tiap blok "with conn.transaction()" langsung tersimpan begitu selesai
    return psycopg.connect(database_url(), autocommit=True)
