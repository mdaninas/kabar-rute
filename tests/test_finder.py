"""Tahap 8: mencari berita sendiri. Internet dan OpenAI diganti jawaban yang sudah disiapkan."""

import re
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import pytest
from test_editor import a_note, ai, note_ids, send  # noqa: F401

from app import finder, inbox
from app.article import Article, NotAllowed, Unreachable
from app.db import set_setting
from app.finder import targets
from app.reader import AIError

FAIR = ("Mulai 11 Juni 2026 ada rute PRJ2 Kampung Melayu - JIEXPO Kemayoran dan rute PRJ3 "
        "Pulo Gadung - JIEXPO Kemayoran. Keduanya hanya ada selama Jakarta Fair.")


def fair_note(route: str):
    return a_note(objek=route, judul=f"Rute {route} khusus Jakarta Fair", musiman=True,
                  perubahan="dibuka", berlaku_sejak="2026-06-11", halte_disebut=[],
                  kutipan="Keduanya hanya ada selama Jakarta Fair")


@pytest.fixture
def news(web, ai):  # noqa: F811
    """Hasil pencarian tiap rute, dan isi beritanya. Yang tidak ada di sini tidak bisa dibuka."""
    links, articles = {}, {}

    def search(question: str) -> list[str]:
        asked.append(question.split()[1])
        return links.get(asked[-1], [])

    def fetch(url: str) -> Article:
        if "terlarang" in url:
            raise NotAllowed
        if url not in articles:
            raise Unreachable("Situs beritanya menolak dibuka (kode 403).")
        opened.append(url)
        return Article(articles[url], published=date(2026, 6, 10))

    asked, opened = [], []
    ai.setattr(finder, "search_news", search)
    ai.setattr(finder, "fetch_article", fetch)
    ai.setattr(inbox, "ask_ai", lambda article: [fair_note(route) for route in ("PRJ2", "PRJ3")])
    ai.setattr(finder, "PER_RUN", 1)
    yield SimpleNamespace(links=links, articles=articles, asked=asked, opened=opened,
                          setattr=ai.setattr)
    web.app.state.finder.problem = None


def run(web) -> None:
    """Satu kali jalan, tanpa thread supaya tesnya bisa menunggu."""
    web.app.state.finder.busy.acquire()
    web.app.state.finder.run()


def left(web) -> list:
    with web.app.state.pool.connection() as conn:
        return targets(conn)


def test_rute_yang_perlu_dicari(web, ai):  # noqa: F811
    found = left(web)
    assert len(found) == 130  # dihitung terpisah, langsung dari ZIP dan bukti.csv
    # Yang haltenya paling banyak berubah lebih dulu, bus antar-jemput paling belakang
    assert found[0].route_id == "9H"
    assert {target.route_id for target in found[-9:]} == {
        "ASG1", "ASG2", "ASG3", "ASG4", "ASG5", "ASG6", "SAB", "SAT", "SOE"}


def test_pertanyaan_ke_ai(web, ai):  # noqa: F811
    questions = {target.route_id: target.question for target in left(web)}
    assert questions["PRJ3"] == (
        "Rute PRJ3 (Pulo Gadung - JIEXPO Kemayoran). Yang berubah di data rutenya:\n"
        "- antara 30 Juni dan 28 Juli 2026: rutenya tidak ada lagi\n"
        "- antara 30 Mei dan 30 Juni 2026: rutenya baru ada")
    assert re.search(r"31 Oktober 2026: tidak lewat lagi di .+, dan mulai lewat di .+, .+, .+, "
                     r"dan \d+ halte lain", questions["JAK.87"])


def test_dari_pencarian_sampai_antrean(web, news):
    routes = [target.route_id for target in left(web)]
    turn = routes.index("PRJ3") + 1
    news.setattr(finder, "PER_RUN", turn)
    news.links["PRJ3"] = ["https://a.id/fair", "https://a.id/rusak", "https://terlarang.id/1"]
    news.articles["https://a.id/fair"] = FAIR
    run(web)

    page = web.get("/berita").text
    assert len(note_ids(page)) == 2  # satu berita menjelaskan PRJ2 dan PRJ3
    assert "kode 403" in page and "melarang isinya dibaca AI" in page
    assert re.findall(r'"/berita\?url=(.+)#url">Tempel isinya', page) == ["https%3A//a.id/rusak"]
    # PRJ2 sudah ada di antrean, jadi tidak perlu dicari lagi. Rute lain dicari sekali saja.
    assert news.asked == routes[:turn]
    assert not {"PRJ2", *news.asked} & {target.route_id for target in left(web)}


def test_berita_yang_sama_tidak_dibaca_dua_kali(web, news):
    first, second, *_ = (target.route_id for target in left(web))
    for route in (first, second):
        news.links[route] = ["https://a.id/fair"]
    news.articles["https://a.id/fair"] = f"{FAIR} Rute {first} dan {second} tetap."
    news.setattr(finder, "PER_RUN", 2)
    run(web)
    assert news.asked == [first, second] and news.opened == ["https://a.id/fair"]


def test_berita_yang_tidak_menyebut_rutenya_tidak_dibaca_ai(web, news):
    news.setattr(inbox, "ask_ai", lambda article: pytest.fail("Dibaca AI"))
    news.links[left(web)[0].route_id] = ["https://a.id/lain"]
    news.articles["https://a.id/lain"] = "Transjakarta menambah armada di jam sibuk."
    run(web)
    assert news.opened == ["https://a.id/lain"]


def test_rute_dicari_lagi_kalau_berubah_lagi(web, ai):  # noqa: F811
    with web.app.state.pool.connection() as conn:
        conn.execute("INSERT INTO searches (route_id, seen_by) VALUES ('5M', '2026-07-28')")
    [target] = [target for target in left(web) if target.route_id == "5M"]
    assert {row.seen_by for row in target.changes} == {date(2026, 10, 31)}


def test_masalah_openai_menghentikan_pencarian(web, news):
    def broken(question):
        news.asked.append(question)
        raise AIError("Saldo OpenAI-mu habis.")

    news.setattr(finder, "search_news", broken)
    news.setattr(finder, "PER_RUN", 5)
    before = len(left(web))
    run(web)
    assert len(news.asked) == 1 and len(left(web)) == before  # dicoba lagi lain kali
    assert "Pencarian terakhir berhenti. Saldo OpenAI-mu habis." in web.get("/berita").text


def test_masalah_yang_tidak_terduga_juga_terlihat(web, news):
    news.setattr(finder, "search_news", lambda question: 1 / 0)
    with pytest.raises(ZeroDivisionError):  # supaya rinciannya tercetak di terminal
        run(web)
    page = web.get("/berita").text
    assert "Pencarian terakhir berhenti. Ada masalah yang tidak terduga." in page
    assert "Cari sekarang" in page  # bisa dicoba lagi


def test_pencarian_harian_hanya_kalau_dinyalakan(web, news):
    finder_, started = web.app.state.finder, []
    news.setattr(finder_, "start", lambda: started.append(True))

    def starts(hours_ago: int | None = None) -> bool:
        """Apakah pencariannya mulai sendiri, kalau terakhir mencari sekian jam yang lalu?"""
        with web.app.state.pool.connection() as conn:
            last = hours_ago and (datetime.now(UTC) - timedelta(hours=hours_ago)).isoformat()
            set_setting(conn, "last_search", last)
        started.clear()
        turns = iter([False, True])  # satu putaran, lalu berhenti
        news.setattr(finder_.stopping, "wait", lambda seconds: next(turns))
        finder_.every_day()
        return bool(started)

    assert not starts()  # bawaannya mati, karena memakai saldo OpenAI
    assert "Pencarian harian menyala" in send(web, "/harian", nyala="true")
    assert starts() and starts(hours_ago=25) and not starts(hours_ago=1)
    assert "Pencarian harian menyala" not in send(web, "/harian", nyala="false")
    assert not starts()


def test_tombol_cari_tidak_menunggu_pencariannya_selesai(web, news):
    finder_ = web.app.state.finder
    finder_.busy.acquire()  # anggap sedang mencari
    finder_.progress = "Mencari berita rute 9H, 1 dari 10"
    page = send(web, "/cari")
    assert "Mencari berita rute 9H, 1 dari 10" in page and "Cari sekarang" not in page
    assert not news.asked  # tidak ada pencarian kedua
    finder_.progress = None
    finder_.busy.release()
