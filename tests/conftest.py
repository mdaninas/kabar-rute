"""Tes memakai database dan salinan bukti.csv sendiri, jadi data aplikasi tidak tersentuh."""

import os
import shutil
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.conninfo import make_conninfo

from app.db import connect, database_url
from app.prepare import prepare

NAME = "kabar_rute_tes"


@pytest.fixture(scope="session")
def database(tmp_path_factory):
    # tests/bukti.csv tetap 35 baris, sedangkan data/bukti.csv terus bertambah
    evidence = tmp_path_factory.mktemp("data") / "bukti.csv"
    shutil.copy(Path(__file__).parent / "bukti.csv", evidence)
    os.environ["EVIDENCE_PATH"] = str(evidence)

    main = database_url()
    with psycopg.connect(main, autocommit=True) as admin:
        admin.execute(f"DROP DATABASE IF EXISTS {NAME} WITH (FORCE)")
        admin.execute(f"CREATE DATABASE {NAME}")
    os.environ["DATABASE_URL"] = make_conninfo(main, dbname=NAME)
    with connect() as conn:
        prepare(conn)
        prepare(conn)  # sengaja dua kali: hasilnya harus tetap sama
        yield conn
    os.environ["DATABASE_URL"] = main
    with psycopg.connect(main, autocommit=True) as admin:
        admin.execute(f"DROP DATABASE {NAME} WITH (FORCE)")


@pytest.fixture(scope="session")
def web(database):
    from app.web import app

    with TestClient(app) as client:
        yield client
