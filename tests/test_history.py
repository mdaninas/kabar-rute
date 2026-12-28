"""Tahap 7: riwayat, dengan sepuluh versi data.

Angka acuannya dihitung terpisah, langsung dari ZIP dan bukti.csv, tanpa kode di folder app.
"""

import re

import pytest
from conftest import new_database
from test_web import read

from app.evidence import explained_by, link_evidence
from app.feeds import FEEDS
from app.history import stop_history
from app.news import routes_at


def test_jumlah_perubahan_di_semua_versi(database):
    counts = database.execute("SELECT kind, count(*) FROM changes GROUP BY kind").fetchall()
    assert dict(counts) == {
        "route_removed": 36,
        "route_added": 24,
        "route_renamed": 10,
        "stop_removed_from_route": 899,
        "stop_added_to_route": 713,
        "stop_renamed": 28,
        "fare_changed": 1,
    }


def test_yang_boleh_tampil_di_semua_versi(database):
    counts = database.execute(
        "SELECT verdict, kind, count(*) FROM place_news GROUP BY verdict, kind"
    ).fetchall()
    assert {(verdict, kind): count for verdict, kind, count in counts} == {
        ("real", "stop_removed_from_route"): 205,
        ("real", "stop_added_to_route"): 106,
        ("real", "stop_renamed"): 1,
        ("real", "fare_changed"): 24,
        ("seasonal", "stop_removed_from_route"): 10,
    }
    places = database.execute("SELECT count(DISTINCT place_id) FROM place_news").fetchone()[0]
    assert places == 302


def test_tanggal_berita_cocok_dengan_waktunya_di_data(database):
    """Tanggalnya dari berita, waktunya dari ZIP. Keduanya tidak saling tahu, tetapi harus cocok."""
    outside = database.execute(
        """SELECT DISTINCT title, seen_by::text FROM place_news
           WHERE effective_date <= seen_after OR effective_date > seen_by"""
    ).fetchall()
    # Tiga halte 9H sudah ada di data 7 Mei, sebelum perpanjangannya diresmikan
    assert outside == [("Rute 9H diperpanjang ke Tanah Baru", "2026-05-07")]


def test_berita_penutupan_tidak_menjelaskan_perubahan_yang_lebih_lama(database):
    # 1N mulai berhenti di Jln. Jembatan Tinggi di data 30 Mei, lalu rutenya ditutup 1 Juli
    rows = database.execute(
        """SELECT kind, feed_date::text, event_id IS NOT NULL
           FROM changes JOIN feed_versions ON version_id = to_version
           WHERE route_id = '1N' AND place_id = 'B06921P' ORDER BY feed_date"""
    ).fetchall()
    assert rows == [("stop_added_to_route", "2026-05-30", False),
                    ("stop_removed_from_route", "2026-07-28", True)]


def a_row(route: str, **changes) -> dict[str, str]:
    return {"jenis_objek": "rute", "objek_id": route, "tentang": "jalur", "hanya_halte": "",
            "judul": f"Berita tentang {route}", "verdict": "real", "berlaku_sejak": "",
            "versi_data": "", "pengganti": "", "rute_pengganti": "",
            "sumber_url": "https://contoh.id"} | changes


@pytest.mark.parametrize("changes, seen_by", [
    # Di Rukan Permata Senayan, 5M hilang di data 28 Juli lalu ada lagi di data 31 Oktober
    ({}, "2026-10-31"),
    ({"versi_data": "2026-07-28"}, "2026-07-28"),
    ({"berlaku_sejak": "2026-07-01"}, "2026-07-28"),
    ({"berlaku_sejak": "2026-09-01"}, "2026-10-31"),
    ({"berlaku_sejak": "2026-09-01", "versi_data": "2026-07-28"}, "2026-07-28"),
])
def test_satu_berita_hanya_menjelaskan_satu_waktu(database, changes, seen_by):
    rows = explained_by(database, a_row("5M", hanya_halte="B01766P", **changes))
    assert [row.seen_by.isoformat() for row in rows] == [seen_by]


def history(web, place_id: str, *evidence: dict) -> list[tuple[str, list[str]]]:
    """Riwayat satu halte kalau bukti.csv hanya berisi baris ini."""
    state = web.app.state
    with state.pool.connection() as conn, conn.transaction(force_rollback=True):
        link_evidence(conn, evidence)
        moments = stop_history(conn, place_id, routes_at(conn, state, [place_id])[place_id])
    return [(moment.when.replace("\u00a0", " "), [news.headline for news in moment.news])
            for moment in moments]


def test_rute_yang_sempat_hilang(web):
    gone, back = (a_row("8C", hanya_halte="B02972P", versi_data=day)
                  for day in ("2026-05-30", "2026-06-30"))
    assert history(web, "B02972P", gone, back) == [
        ("Antara 30 Mei dan 30 Juni 2026", ["8C mulai lewat sini"]),
        ("Antara 7 Mei dan 30 Mei 2026", ["8C sempat tidak lewat sini"]),
    ]


def test_rute_musiman_datang_dan_pergi(web):
    # PRJ2 hanya ada di data 30 Juni. Satu baris bukti cukup untuk menjelaskan keduanya.
    assert history(web, "H00018P", a_row("PRJ2", verdict="seasonal")) == [
        ("Antara 30 Juni dan 28 Juli 2026", ["PRJ2 berhenti jalan sementara"]),
        ("Antara 30 Mei dan 30 Juni 2026", ["PRJ2 sempat lewat sini"]),
    ]


def test_riwayat_semua_halte(web):
    page = read(web, "/riwayat")
    # Dari yang paling baru. Yang tidak bertanggal memakai tanggal datanya.
    moments = ["Antara 28 Juli dan 31 Oktober 2026", "17 Oktober 2026", "26 September 2026",
               "Antara 30 Juni dan 28 Juli 2026", "1 Juli 2026", "20 Juni 2026", "6 Mei 2026",
               "18 April 2026", "14 Maret 2026 Riwayatnya mulai dicatat dari sini."]
    places = [page.index(moment) for moment in moments]
    assert places == sorted(places)

    assert "Rute 1N ditutup Pengganti: 1P dan 9D" in page
    assert "Tidak dilewati lagi: 52 halte" in page
    # Dua baris bukti dari satu berita digabung
    assert page.count("Halte sementara pengganti Halte Manggarai") == 1
    assert "Baru dilewati: Halte Manggarai Temporer 1 , Halte Manggarai Temporer 2" in page
    # Rute musiman tidak disebut hilang
    assert re.search(r"Rute 10C hanya jalan saat musim liburan.*?Berlaku di: 10 halte", page)


def test_beda_tanpa_bukti_tidak_ada_di_riwayat(web):
    page = web.get("/riwayat").text
    for route in ("1W", "ASG1", "PRJ2", "JJF1", "S12R", "7Q"):
        assert not re.search(rf"\b{route}\b", page)


def test_tiap_halte_di_riwayat_bisa_dibuka(web):
    links = set(re.findall(r'href="(/halte/\w+)"', web.get("/riwayat").text))
    assert len(links) == 302
    # Jln. Jembatan Tinggi hanya ada di versi tengah, dan sekarang tidak dilewati rute apa pun
    page = read(web, "/halte/B06921P")
    assert "1N tidak lewat sini lagi" in page and "Tidak ada rute yang lewat sini" in page


def test_database_mengikuti_isi_folder_data(evidence):
    """ZIP yang ditambah ikut dibandingkan, yang dihapus ikut dibuang."""
    def steps(conn):
        return conn.execute(
            """SELECT DISTINCT f.feed_date::text, t.feed_date::text FROM changes
               JOIN feed_versions f ON f.version_id = from_version
               JOIN feed_versions t ON t.version_id = to_version ORDER BY 1"""
        ).fetchall()

    first, middle, last = FEEDS[0], FEEDS[4], FEEDS[-1]
    with new_database("kabar_rute_tes_isi", [first, last], [first, middle, last]) as conn:
        assert steps(conn) == [("2026-03-14", "2026-06-30"), ("2026-06-30", "2026-11-21")]
    with new_database("kabar_rute_tes_isi", [first, middle, last], [middle, last]) as conn:
        assert steps(conn) == [("2026-06-30", "2026-11-21")]


def test_tabel_lama_dibuat_ulang(evidence):
    """Database dari versi aplikasi yang lama harus tetap bisa dipakai tanpa dihapus sendiri."""
    from app.prepare import prepare

    with new_database("kabar_rute_tes_lama") as conn:
        conn.execute("CREATE TABLE feed_versions (version_id serial PRIMARY KEY, feed_date date)")
        conn.execute("CREATE TABLE changes (from_version int REFERENCES feed_versions)")
        conn.execute("CREATE VIEW place_news AS SELECT * FROM changes")
        prepare(conn, [FEEDS[0], FEEDS[-1]])
        assert conn.execute("SELECT count(*) FROM changes").fetchone()[0] == 1042
