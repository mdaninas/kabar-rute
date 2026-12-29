"""Tahap 9: versi online, dan data baru yang diunduh sendiri. Internet diganti jawaban yang disiapkan."""

import csv
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError, URLError
from zipfile import BadZipFile, ZipFile

import pytest
from conftest import new_database
from fastapi.testclient import TestClient
from psycopg.conninfo import make_conninfo
from test_history import a_row
from test_web import read

from app import db, feeds, prepare
from app.db import get_setting
from app.evidence import add_evidence, evidence_path
from app.feeds import FEEDS, HOME, Feed, find_new
from app.telegram import set_up

ROOT = Path(__file__).parent.parent
NEW = Feed("202612280107")
TOSARI = "H00251P"  # halte yang peronnya ditulis terpisah di data


def without(gone: set[str]) -> bytes:
    """Data terakhir tanpa rute atau halte ini."""
    result, trips = io.BytesIO(), set()
    with FEEDS[-1].open() as old, ZipFile(result, "w") as new:
        for name in ("routes", "stops", "trips", "stop_times", "frequencies", "fare_attributes",
                     "fare_rules"):
            rows = csv.DictReader(io.TextIOWrapper(old.open(f"{name}.txt"), "utf-8-sig", newline=""))
            text = io.StringIO()
            writer = csv.DictWriter(text, rows.fieldnames)
            writer.writeheader()
            for row in rows:
                if (row.get("route_id") in gone or row.get("trip_id") in trips
                        or name == "stops" and row["stop_id"] in gone):
                    trips |= {row["trip_id"]} if "trip_id" in row else set()
                else:
                    writer.writerow(row)
            new.writestr(f"{name}.txt", text.getvalue())
    return result.getvalue()


def all_routes() -> list[str]:
    with FEEDS[-1].open() as feed:
        rows = csv.DictReader(io.TextIOWrapper(feed.open("routes.txt"), "utf-8-sig"))
        return [row["route_id"] for row in rows]


@pytest.fixture
def server(monkeypatch, tmp_path):
    """Pengganti Mobility Database, dengan satu versi yang lebih baru dari yang sudah dikenal."""
    server = SimpleNamespace(files={NEW.url: without({"9D"})}, asked=[])
    for feed in FEEDS[-2:]:
        feed.open().close()  # diunduh dulu kalau belum ada
        server.files[feed.url] = feed.path.read_bytes()

    def urlopen(request, timeout):
        url = getattr(request, "full_url", request)
        server.asked.append(url)
        if url not in server.files and url != f"{HOME}/latest.zip":
            raise HTTPError(url, 403, "Forbidden", {}, None)
        answer = io.BytesIO(server.files.get(url, b""))
        answer.headers = {"Last-Modified": "Mon, 28 Dec 2026 01:08:12 GMT"}
        return answer

    monkeypatch.setattr(feeds, "urlopen", urlopen)
    monkeypatch.setattr(feeds, "FOLDER", tmp_path)
    monkeypatch.setattr(prepare, "FEEDS", FEEDS[-2:])
    return server


@pytest.fixture
def recent(server, evidence):
    """Database dengan dua versi terakhir saja, supaya cepat."""
    with new_database("kabar_rute_tes_baru", FEEDS[-2:]) as conn:
        server.asked.clear()
        yield conn


def online_app():
    """Yang dijalankan Vercel. Dibuat terpisah, karena tes lain memakai versi laptop."""
    spec = importlib.util.find_spec("app.web")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.app


@pytest.fixture
def online(recent):
    with TestClient(online_app()) as client:
        yield client


def contents(conn) -> dict[str, int]:
    """Tiap versi di database, dan berapa perubahannya dari versi sebelumnya."""
    return dict(conn.execute(
        """SELECT code, (SELECT count(*) FROM changes WHERE to_version = version_id)
           FROM feed_versions ORDER BY code"""
    ).fetchall())


def test_versi_baru_dikenali_dari_waktunya(server):
    assert find_new(FEEDS) == NEW and NEW.day == date(2026, 12, 28)

    server.asked.clear()
    assert find_new([*FEEDS, NEW]) is None
    assert server.asked == [f"{HOME}/latest.zip"]  # tidak perlu bertanya lagi

    server.files.clear()
    with pytest.raises(LookupError):
        find_new(FEEDS)


def test_versi_baru_ditambahkan_lalu_diingat(server, recent):
    before = contents(recent)
    assert prepare.update(recent)
    # 9D yang hilang dicatat sekali untuk rutenya, dan sekali untuk tiap haltenya
    assert contents(recent) == before | {NEW.code: 1 + 91}
    assert not prepare.update(recent)

    # Tabelnya dibuat ulang kalau schema.sql berubah, dan versi itu harus ikut dimuat lagi
    recent.execute("COMMENT ON TABLE feed_versions IS 'skema lama'")
    server.asked.clear()
    prepare.prepare(recent)
    assert contents(recent) == before | {NEW.code: 1 + 91}
    assert NEW.url not in server.asked  # ZIP-nya masih ada, jadi tidak diunduh lagi


@pytest.mark.parametrize("content", [
    pytest.param(lambda: b"<html>Sedang diperbaiki</html>", id="bukan ZIP"),
    pytest.param(lambda: without(set(all_routes()[:60])), id="rutenya hilang seperempat"),
    pytest.param(lambda: without({TOSARI}), id="peronnya ada, haltenya tidak"),
])
def test_data_yang_rusak_tidak_dipakai(server, recent, content):
    before = contents(recent)
    server.files[NEW.url] = content()
    assert not prepare.update(recent)
    assert contents(recent) == before


def test_unduhan_yang_bukan_zip_tidak_disimpan(server):
    server.files[NEW.url] = b"<html>Sedang diperbaiki</html>"
    with pytest.raises(BadZipFile):
        NEW.open()
    assert not NEW.path.exists()  # supaya nanti diunduh lagi


def test_tanpa_internet_tetap_jalan(recent, monkeypatch):
    def urlopen(request, timeout):
        raise URLError("tidak ada internet")

    monkeypatch.setattr(feeds, "urlopen", urlopen)
    assert not prepare.update(recent)


def test_zip_terbaca_juga_kalau_foldernya_tidak_bisa_diisi(server, monkeypatch, tmp_path):
    monkeypatch.setattr(feeds, "FOLDER", tmp_path / "tidak-ada")
    with NEW.open() as files:
        assert "routes.txt" in files.namelist()


def test_halaman_memakai_data_yang_baru(server, online):
    [job] = json.loads((ROOT / "vercel.json").read_text())["crons"]
    assert "sampai 21 November 2026" in read(online, "/")

    answer = online.get(job["path"])
    assert answer.json() == {"data_baru": True}
    assert answer.headers["cache-control"] == "no-store"
    assert "sampai 28 Desember 2026" in read(online, "/")

    server.asked.clear()
    assert online.get(job["path"]).json() == {"data_baru": False}
    assert not server.asked  # paling sering sekali sejam


def test_halaman_tetap_memakai_data_lama_kalau_yang_baru_rusak(server, online):
    server.files[NEW.url] = without({TOSARI})
    assert online.get("/cek-data").json() == {"data_baru": False}
    assert "sampai 21 November 2026" in read(online, "/")
    assert "Tosari" in read(online, f"/halte/{TOSARI}")


def test_database_yang_mati_dijelaskan_lalu_pulih_sendiri(recent, monkeypatch):
    address = os.environ["DATABASE_URL"]
    with monkeypatch.context() as outage:
        outage.setattr(db, "MAX_WAIT", 0.2)
        outage.setenv("DATABASE_URL", make_conninfo(address, port=1))  # tidak ada apa-apa di situ
        with TestClient(online_app(), raise_server_exceptions=False) as client:
            page = client.get("/")
            assert page.status_code == 503 and page.headers["cache-control"] == "no-store"
            assert "Situsnya sedang bermasalah" in page.text and "versi data rute" not in page.text

            pool = client.app.state.pool
            pool.conninfo, pool.timeout = address, 10  # databasenya hidup lagi
            assert "sampai 21 November 2026" in read(client, "/")


def test_masalah_yang_tidak_terduga_dijelaskan_tanpa_rinciannya(online, monkeypatch):
    monkeypatch.setattr(online.app.state, "places", "rahasia")
    page = TestClient(online.app, raise_server_exceptions=False).get("/", params={"q": "tosari"})
    assert page.status_code == 500 and "Situsnya sedang bermasalah" in page.text
    assert "rahasia" not in page.text and "Error" not in page.text


def test_halaman_pemilik_tidak_ada_di_versi_online(online):
    page = online.get("/berita")
    assert page.status_code == 404 and "Halaman ini tidak ditemukan" in page.text


def test_versi_online_tidak_memakai_paket_khusus_laptop():
    code = "import sys; sys.modules |= {'openai': None, 'bs4': None}; import index"
    subprocess.run([sys.executable, "-c", code], cwd=ROOT, check=True)


def test_perubahan_di_data_baru_dikabarkan_lewat_telegram(server, recent, telegram, request,
                                                          monkeypatch, tmp_path):
    shutil.copy(evidence_path(), tmp_path / "bukti.csv")
    monkeypatch.setenv("EVIDENCE_PATH", str(tmp_path / "bukti.csv"))
    add_evidence(a_row("9D", judul="Rute 9D ditutup", berlaku_sejak="2026-12-20"))

    set_up(recent)  # yang terjadi waktu dipasang
    [hook] = [params for method, params in telegram.sent if method == "setWebhook"]
    online = request.getfixturevalue("online")
    stop = "/halte/B05774P"
    start = re.search(r'https://t\.me/KabarRuteBot\?start=(\w+)"', online.get(stop).text)[1]
    message = {"text": f"/start {start}", "chat": {"id": 7, "type": "private"}}
    answer = online.post(hook["url"].removeprefix("https://kabar.test"), json={"message": message},
                         headers={"X-Telegram-Bot-Api-Secret-Token": hook["secret_token"]})
    assert answer.status_code == 204
    recent.execute("UPDATE follows SET followed_at = '2026-12-01'")  # tanggal tesnya bisa kapan saja

    telegram.sent.clear()
    assert online.get("/cek-data").json() == {"data_baru": True}
    [(method, params)] = telegram.sent
    assert method == "sendMessage" and params["chat_id"] == 7
    assert "9D tidak lewat sini lagi.\nRute 9D ditutup sejak" in params["text"]
    assert "9D tidak lewat sini lagi" in online.get(stop).text


@pytest.mark.parametrize("problem", [
    "tokennya salah bentuk", "ditolak", "tidak bisa dihubungi", "alamatnya tidak ada"])
def test_situs_tetap_bisa_dipasang_kalau_botnya_bermasalah(recent, telegram, monkeypatch, capsys,
                                                           problem):
    set_up(recent)
    assert get_setting(recent, "telegram_bot") == "KabarRuteBot"
    capsys.readouterr()
    if problem == "tokennya salah bentuk":
        monkeypatch.setenv("TELEGRAM_TOKEN", "rahasia sekali")
    elif problem == "ditolak":
        telegram.failing = {None: 401}
    elif problem == "tidak bisa dihubungi":
        telegram.failing = {None: URLError("tidak ada internet")}
    else:
        monkeypatch.delenv("VERCEL_PROJECT_PRODUCTION_URL")
    set_up(recent)
    printed = capsys.readouterr().out
    assert "Peringatan" in printed
    assert "rahasia" not in printed and "123:tes" not in printed

    monkeypatch.delenv("TELEGRAM_TOKEN")
    set_up(recent)
    assert get_setting(recent, "telegram_bot") is None  # tautannya ikut hilang dari halaman
