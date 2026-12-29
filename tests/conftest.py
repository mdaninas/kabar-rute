"""Tes memakai database dan salinan bukti.csv sendiri, jadi data aplikasi tidak tersentuh."""

import io
import json
import os
import shutil
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.conninfo import make_conninfo

from app import telegram as telegram_api
from app.db import connect, database_url
from app.feeds import FEEDS, Feed
from app.prepare import prepare

os.environ.pop("OPENAI_API_KEY", None)  # tes tidak boleh memakai saldo OpenAI
os.environ.pop("TELEGRAM_TOKEN", None)  # atau mengirim pesan sungguhan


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


@pytest.fixture
def telegram(monkeypatch):
    """Pengganti Telegram. Semua yang diterimanya dicatat di sent."""
    telegram = SimpleNamespace(sent=[], failing={})  # nomor chat yang gagal, dan kode atau error-nya

    def urlopen(request, timeout):
        method, params = request.full_url.rpartition("/")[2], json.loads(request.data)
        trouble = telegram.failing.get(params.get("chat_id"))
        if isinstance(trouble, Exception):
            raise trouble
        if trouble:
            answer = {"ok": False, "error_code": trouble, "description": "Ditolak"}
            raise HTTPError(request.full_url, trouble, "", {}, io.BytesIO(json.dumps(answer).encode()))
        telegram.sent.append((method, params))
        result = {"username": "KabarRuteBot"} if method == "getMe" else True
        return io.BytesIO(json.dumps({"ok": True, "result": result}).encode())

    monkeypatch.setenv("TELEGRAM_TOKEN", "123:tes")
    monkeypatch.setenv("VERCEL_PROJECT_PRODUCTION_URL", "kabar.test")
    monkeypatch.setattr(telegram_api, "urlopen", urlopen)
    return telegram
