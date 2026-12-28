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
from app.feeds import FEEDS, Feed
from app.prepare import prepare

os.environ.pop("OPENAI_API_KEY", None)  # tes tidak boleh memakai saldo OpenAI


@pytest.fixture(scope="session")
def evidence(tmp_path_factory):
    # tests/bukti.csv tetap 35 baris, sedangkan data/bukti.csv terus bertambah
    path = tmp_path_factory.mktemp("data") / "bukti.csv"
    shutil.copy(Path(__file__).parent / "bukti.csv", path)
    os.environ["EVIDENCE_PATH"] = str(path)


@contextmanager
def new_database(name: str, *steps: list[Feed]):
    """Database kosong yang disiapkan dari versi data ini. Kalau daftarnya beberapa, berurutan."""
    main = database_url()
    with psycopg.connect(main, autocommit=True) as admin:
        admin.execute(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
        admin.execute(f"CREATE DATABASE {name}")
    os.environ["DATABASE_URL"] = make_conninfo(main, dbname=name)
    try:
        with connect() as conn:
            for feeds in steps:
                prepare(conn, feeds)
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
    from app.laptop import app

    with TestClient(app) as client:
        yield client
