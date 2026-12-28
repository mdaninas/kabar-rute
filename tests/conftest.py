"""Tes memakai database dan salinan bukti.csv sendiri, jadi data aplikasi tidak tersentuh."""

import os
import shutil
from contextlib import contextmanager
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.conninfo import make_conninfo

from app.db import connect, database_url
from app.prepare import prepare

os.environ.pop("OPENAI_API_KEY", None)  # tes tidak boleh memakai saldo OpenAI

DATA = Path(__file__).parent.parent / "data"
# Data yang lebih baru boleh ditambah ke folder data tanpa mengubah hasil tes
FEEDS = [DATA / f"2026-{day}.zip" for day in (
    "03-14", "03-29", "05-07", "05-30", "06-30", "07-28", "10-31", "11-07", "11-14", "11-21")]


@pytest.fixture(scope="session")
def evidence(tmp_path_factory):
    # tests/bukti.csv tetap 35 baris, sedangkan data/bukti.csv terus bertambah
    path = tmp_path_factory.mktemp("data") / "bukti.csv"
    shutil.copy(Path(__file__).parent / "bukti.csv", path)
    os.environ["EVIDENCE_PATH"] = str(path)


@contextmanager
def new_database(name: str, *feeds: list[Path]):
    """Database kosong yang disiapkan dari ZIP ini. Kalau daftarnya beberapa, disiapkan berurutan."""
    main = database_url()
    with psycopg.connect(main, autocommit=True) as admin:
        admin.execute(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
        admin.execute(f"CREATE DATABASE {name}")
    os.environ["DATABASE_URL"] = make_conninfo(main, dbname=name)
    try:
        with connect() as conn:
            for step in feeds:
                prepare(conn, step)
            yield conn
    finally:
        os.environ["DATABASE_URL"] = main
        with psycopg.connect(main, autocommit=True) as admin:
            admin.execute(f"DROP DATABASE {name} WITH (FORCE)")


@pytest.fixture(scope="module")
def two_feeds(evidence):
    """Hanya data paling lama dan paling baru."""
    with new_database("kabar_rute_tes_dua", [FEEDS[0], FEEDS[-1]]) as conn:
        yield conn


@pytest.fixture(scope="session")
def database(evidence):
    """Sepuluh versi data. Sengaja disiapkan dua kali: hasilnya harus tetap sama."""
    with new_database("kabar_rute_tes", FEEDS, FEEDS) as conn:
        yield conn


@pytest.fixture(scope="session")
def web(database):
    from app.web import app

    with TestClient(app) as client:
        yield client
