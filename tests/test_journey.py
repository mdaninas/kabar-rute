"""Tahap 6: cek perjalanan.

Rute yang langsung di data lama dan baru dihitung terpisah dari kedua ZIP, tanpa kode di folder app.
Jalur yang disarankan juga dicocokkan dengan isi ZIP yang dibaca langsung di sini.
"""

import csv
import io
import re
from collections import defaultdict

import pytest
from test_web import read

from app.feeds import FEEDS
from app.network import BusTrip, Network, find_path, schedule


def check(web, dari: str, ke: str, **ids) -> str:
    page = web.get("/perjalanan", params={"dari": dari, "ke": ke} | ids)
    assert page.status_code == 200
    return page.text


def plain(web, dari: str, ke: str) -> str:
    return read(web, f"/perjalanan?dari={dari}&ke={ke}")


@pytest.mark.parametrize("dari, ke, expected", [
    # Langsung dulu: 1N. Langsung sekarang: tidak ada.
    ("blok m", "tanah abang", [
        "Blok M ke Tanah Abang", "1N tidak melayani perjalanan ini lagi",
        "Rute 1N ditutup sejak 1 Juli 2026.", "tidak ada bus yang langsung",
        "Pindah di Benhil 3 Ini pengganti yang disebut di beritanya.",
        "Rute 1P. Naik di Blok M Jalur 2 Turun di Benhil 3", "Rute 9D. Naik di Benhil 3"]),
    # Beritanya menyebut tempat pindah yang lain untuk arah pulang
    ("tanah abang", "blok m", ["1N tidak melayani perjalanan ini lagi", "Pindah di Plaza Sentral"]),
    # Langsung dulu: 1N dan 9D. Langsung sekarang: 9D.
    ("tosari 2", "tanah abang", ["1N tidak melayani perjalanan ini lagi",
                                 "bisa langsung tanpa pindah bus", "Rute 9D."]),
    # Langsung dulu: 9F. Langsung sekarang: 3C.
    ("rusun tambora", "penjaringan", ["9F tidak melayani perjalanan ini lagi",
                                      "3C sekarang melayani perjalanan ini",
                                      "Rute 3C. Naik di Rusun Tambora Turun di Penjaringan"]),
    # Rutenya tetap, haltenya pindah
    ("manggarai", "dukuh atas", ["4 dan B25 tidak berhenti di Manggarai lagi",
                                 "Halte Manggarai tutup sementara sejak 6 Mei 2026.",
                                 "Naik di Halte Manggarai Temporer 2"]),
    # Langsung dulu: 10D. Jam 7F ada di frequencies.txt.
    ("tanjung priok", "kampung rambutan", [
        "10D tidak melayani perjalanan ini lagi",
        "7F hanya jalan pukul 05.00 sampai 09.30 dan 14.00 sampai 20.30."]),
    ("blok m", "bandara", ["Tarif SH2 naik dari Rp3.500 menjadi Rp15.000 sejak 1 September 2026",
                           "Tarif SH2 Rp15.000."]),
    ("setiabudi", "blok m", [
        "Halte Setiabudi ganti nama jadi Setiabudi Integritas sejak 21 Juni 2026"]),
    ("blok m", "kota", ["Turun di Kali Besar (sekitar 400 m dari Kota)"]),
])
def test_perjalanan(web, dari, ke, expected):
    page = plain(web, dari, ke)
    for sentence in expected:
        assert sentence in page
    assert "Pengganti:" not in page  # sudah ditunjukkan sebagai jalur


def test_beda_tanpa_bukti_tidak_disebut(web):
    page = plain(web, "kota", "blok m")  # 1W hilang di data baru, tetapi belum ada buktinya
    assert "Belum ada kabar untuk perjalanan ini" in page
    assert "1W" not in page


def test_rute_yang_jamnya_terbatas_tidak_mengganggu(web):
    page = plain(web, "gbk", "monas")  # 51ST cuma jalan hari Minggu pagi, padahal ada 1 dan 1P
    assert "Rute 1P." in page and "51ST" not in page


@pytest.fixture(scope="module")
def trips() -> dict[str, list[list[str]]]:
    """Urutan halte di tiap perjalanan bus menurut data terbaru, per rute."""
    with FEEDS[-1].open() as feed:
        def rows(name):
            return csv.DictReader(io.TextIOWrapper(feed.open(name), "utf-8-sig"))
        place = {stop["stop_id"]: stop["parent_station"] or stop["stop_id"]
                 for stop in rows("stops.txt")}
        route = {trip["trip_id"]: trip["route_id"] for trip in rows("trips.txt")}
        order = defaultdict(list)
        for row in rows("stop_times.txt"):
            order[row["trip_id"]].append((int(row["stop_sequence"]), place[row["stop_id"]]))
    result = defaultdict(list)
    for trip_id, stops in order.items():
        result[route[trip_id]].append([place_id for _, place_id in sorted(stops)])
    return result


@pytest.mark.parametrize("dari, ke", [
    ("blok m", "tanah abang"), ("tanah abang", "blok m"), ("tanjung priok", "kampung rambutan"),
    ("manggarai", "ragunan"), ("bekasi", "senen"), ("tanjung duren", "grogol"),
    ("cibubur", "kota"), ("pulogadung", "lebak bulus"), ("ciledug", "ancol"),
    ("rusun tambora", "kampung melayu"), ("kalideres", "pulo gebang"), ("ragunan", "pluit"),
])
def test_jalur_yang_disarankan_ada_di_data(web, trips, dari, ke):
    rides = re.findall(r'<li class="ride".*?</li>', check(web, dari, ke), re.DOTALL)
    assert rides
    for ride in rides:
        codes = re.split(r", atau | atau |, ", re.search(r"Rute (.+?)\.</span>", ride)[1])
        board, alight = re.findall(r'href="/halte/([^"]+)"', ride)
        for code in codes:
            assert any(board in stops and alight in stops[stops.index(board) + 1:]
                       for stops in trips[code]), f"{code} tidak lewat {board} lalu {alight}"


@pytest.mark.parametrize("dari, ke, title", [
    ("monas", "stasiun tanah abang", "Monumen Nasional ke Tanah Abang"),
    ("pulogadung", "ps baru", "Pulo Gadung ke Pasar Baru"),
    ("kp melayu", "tj priok", "Kampung Melayu ke Tanjung Priok"),
])
def test_nama_tempat_boleh_disingkat(web, dari, ke, title):
    assert f"<h1 class=\"stop-name\">{title}</h1>" in check(web, dari, ke)


def test_halte_yang_dipilih_dipakai(web):
    page = check(web, "Keselamatan", "Manggarai", dari_id="P00275")
    assert 'value="P00275"' in page
    # Kalau namanya diganti, ID yang lama tidak dipakai lagi
    assert "Blok M ke" in check(web, "Blok M", "Manggarai", dari_id="P00275")


def test_nama_yang_salah_ketik_diberi_saran(web):
    page = check(web, "blok n", "tanah abang")
    assert "Tidak ada halte bernama “blok n”" in page
    assert 'href="/perjalanan?dari=Blok+M&amp;ke=tanah+abang&amp;dari_id=' in page


def test_dua_tempat_yang_berdekatan(web):
    assert "Tidak perlu naik bus" in plain(web, "blok m", "blok m jalur 2")


def test_tujuan_kosong_berarti_mencari_halte(web):
    page = web.get("/perjalanan", params={"dari": "tosari 2", "ke": ""})
    assert page.url.path == "/" and "Hasil untuk “tosari 2”" in page.text


def test_isian_perjalanan_tidak_dijalankan_sebagai_html(web):
    script = "<script>alert(1)</script>"
    for page in (check(web, script, "blok m"), check(web, "blok m", "kota", dari_id=script)):
        assert script not in page


def a_trip(route: str, *stops: str, days: int = 0b1111111, hours=((0, 86_400),)) -> BusTrip:
    return BusTrip(route, days, hours, tuple((stop, i * 600) for i, stop in enumerate(stops)))


def test_pindah_bus_dihitung_sebagai_repot():
    nearby = {stop: {stop: 0} for stop in "ABCDEFGHIJ"}
    slow = a_trip("lama", "A", "D", "E", "F", "B")  # 40 menit tanpa pindah
    quick = [a_trip("satu", "A", "C"), a_trip("dua", "C", "B")]  # 20 menit, tetapi harus pindah
    assert find_path([slow, *quick], {"A": 0}, {"B": 0}, nearby)[1] == [("A", "B")]
    slower = a_trip("lebih lama", "A", "D", "E", "F", "G", "H", "I", "B")  # 70 menit
    assert find_path([slower, *quick], {"A": 0}, {"B": 0}, nearby)[1] == [("A", "C"), ("C", "B")]
    assert find_path([slower], {"B": 0}, {"A": 0}, nearby) is None


@pytest.mark.parametrize("trip, limits", [
    (a_trip("1", hours=((0, 86_399),)), None),
    (a_trip("2", hours=((18_000, 34_200), (50_400, 73_800))),
     "pukul 05.00 sampai 09.30 dan 14.00 sampai 20.30"),
    (a_trip("3", days=0b0011111, hours=((18_000, 79_200),)), "Senin sampai Jumat"),
    (a_trip("4", days=0b1000000, hours=((21_600, 36_000),)),
     "hari Minggu pukul 06.00 sampai 10.00"),
])
def test_hari_dan_jam(trip, limits):
    assert schedule([trip]) == limits


def test_rute_yang_jamnya_tidak_ada_di_data(web):
    """Jangan sampai ditulis hanya jalan jam tertentu, atau tidak disarankan untuk pindah bus."""
    state = web.app.state
    with state.pool.connection() as conn, conn.transaction(force_rollback=True):
        conn.execute("""DELETE FROM frequencies WHERE (version_id, trip_id) IN (
                            SELECT version_id, trip_id FROM trips WHERE route_id = '9D')""")
        network = Network(conn, state.new.version_id)
    trips = [trip for trip in network.trips if trip.route_id == "9D"]
    assert trips and schedule(trips) is None
    assert any(trip in network.usual for trip in trips)
