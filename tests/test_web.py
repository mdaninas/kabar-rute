"""Tahap 4: yang dibaca penumpang di halaman web."""

import html
import json
import re
from pathlib import Path

import pytest


def read(web, path: str) -> str:
    """Isi halaman sebagai teks biasa, tanpa tag dan dengan spasi yang seragam."""
    page = web.get(path)
    assert page.status_code == 200
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", page.text)).split())


@pytest.mark.parametrize("place_id, expected", [
    ("B05774P", ["Tosari 2", "1 Juli 2026", "1N tidak lewat sini lagi", "Rute 1N ditutup.",
                 "Pengganti: 1P dan 9D, pindah di Benhil 3 atau Plaza Sentral.",
                 "Sumber: cnnindonesia.com"]),
    ("H00126P", ["6 Mei 2026", "4, 4D, 6M, dan B25 tidak lewat sini lagi",
                 "Halte Manggarai tutup sementara.",
                 "Pengganti: Halte Manggarai Temporer 1 atau 2."]),
    ("B03295P", ["26 September 2026", "9F tidak lewat sini lagi", "3C mulai lewat sini",
                 "Rute 3C dialihkan ke Rusun Tambora."]),
    ("H00215P", ["Setiabudi Integritas", "21 Juni 2026", "Dulu bernama Setiabudi"]),
    ("B08291P", ["18 April 2026", "1Q mulai lewat sini", "8E mulai lewat sini"]),
    # Sumbernya tidak menyebut tanggal, jadi dikira-kira dari tanggal datanya
    ("H00092P", ["Antara 28 Juli dan 31 Oktober 2026", "8A tidak lewat sini lagi"]),
])
def test_kabar_di_halte(web, place_id, expected):
    page = read(web, f"/halte/{place_id}")
    for sentence in expected:
        assert sentence in page


def test_pengganti_yang_tidak_lewat_disebut_apa_adanya(web):
    warning = "Penggantinya tidak lewat halte ini."
    assert warning in read(web, "/halte/B01773P")  # Jembatan Tiga 2, bekas 12H
    assert warning not in read(web, "/halte/B05774P")


def test_rute_musiman_tidak_disebut_hilang(web):
    page = read(web, "/halte/H00159P")  # Pelabuhan Tanjung Priok
    assert "Rute 10C hanya jalan saat musim liburan" in page
    assert "tidak lewat sini lagi" not in page
    # Bulatan rutenya juga tidak boleh dicoret
    assert "is-gone" not in web.get("/halte/H00159P").text
    assert "is-gone" in web.get("/halte/B05774P").text


def test_kenaikan_tarif_bukan_perubahan_jalur(web):
    assert "Tarif SH2 jadi Rp15.000" in read(web, "/?q=blok m jalur 6")
    assert "Belum ada kabar di halte ini" in read(web, "/halte/B00322P")  # DPR MPR 2


@pytest.mark.parametrize("query, first", [
    ("tosari 2", "B05774P"),
    ("MANGGARAI", "H00126P"),
    ("stasiun tebet 1", "B05510P"),  # di data tertulis "St. Tebet 1"
    ("jalan cendrawasih 2", "B08291P"),  # di data tertulis "Jln. Cendrawasih 2"
])
def test_pencarian(web, query, first):
    assert re.findall(r'href="/halte/(\w+)"', web.get("/", params={"q": query}).text)[0] == first


def test_nama_kembar_bisa_dibedakan(web):
    page = web.get("/", params={"q": "keselamatan"}).text
    assert "/halte/B01976P" in page and "/halte/P00275" in page
    assert len(set(re.findall(r"Dilewati ([^<]+)", page))) > 1


def test_halte_yang_tidak_ada(web):
    assert web.get("/halte/tidak-ada").status_code == 404
    assert "Tidak ada halte bernama “zzz”" in read(web, "/?q=zzz")


def test_isian_pengguna_tidak_dijalankan_sebagai_html(web):
    assert "<script>" not in web.get("/", params={"q": "<script>alert(1)</script>"}).text


@pytest.mark.parametrize("address", [
    "/", "/?q=tosari", "/halte/B05774P", "/riwayat", "/perjalanan?dari=blok m&ke=tanah abang", "/tidak-ada"])
def test_halaman_penumpang_cocok_dengan_header_keamanannya(web, address):
    """Skrip dan isi dari situs lain dilarang di vercel.json, jadi kalau ada, browser akan membuangnya."""
    rules = json.loads((Path(__file__).parent.parent / "vercel.json").read_text(encoding="utf-8"))
    [everywhere] = [rule["headers"] for rule in rules["headers"] if rule["source"] == "/(.*)"]
    [policy] = [header["value"] for header in everywhere if header["key"] == "Content-Security-Policy"]
    assert policy.startswith("default-src 'none'") and "script-src" not in policy

    page = web.get(address).text
    assert not re.search(r"<script|<iframe|\son\w+=|javascript:", page)
    loaded = re.findall(r'<(?:link|img)[^>]* (?:href|src)="([^"]+)"', page)
    assert len(loaded) >= 4 and all(url.startswith("/static/") for url in loaded)
