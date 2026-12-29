"""Tahap 5 dan 8: membuka halaman berita dan bertanya ke OpenAI. Internet diganti jawaban tetap."""

import json
from datetime import date
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.error import HTTPError

import httpx2
import openai
import pytest
from test_editor import ARTICLE, a_note

from app import article
from app.article import Article, NotAllowed, ReadError, Unreachable, clean_url, fetch_article, may_read
from app.reader import AIError, ask_ai, search_news


@pytest.fixture
def internet(monkeypatch):
    """Isi internet: alamat dan halamannya, atau kode kesalahannya. Alamat lain tidak ada."""
    pages = {}

    def download(url: str, *handlers) -> tuple[str, bytes]:
        page = pages.get(url, 404)
        if isinstance(page, int):
            raise HTTPError(url, page, "", {}, None)
        return url, page.encode()

    monkeypatch.setattr(article, "download", download)
    article.robots.cache_clear()
    yield pages
    article.robots.cache_clear()


def test_isi_dan_tanggal_berita(internet):
    internet["https://contoh.id/1"] = """
        <meta property="article:published_time" content="2026-06-25T16:19:40+07:00">
        <meta property="article:modified_time" content="2026-06-26T08:00:00+07:00">
        <nav>Menu</nav><p>Rute 1N dihapus.</p><script>iklan()</script>"""
    assert fetch_article("https://contoh.id/1") == Article(
        "Rute 1N dihapus.", date(2026, 6, 25), date(2026, 6, 26))


@pytest.mark.parametrize("page, published", [
    ('<meta name="publishdate" content="2026/07/01 10:00:00">', date(2026, 7, 1)),
    ('<meta itemprop="datePublished" content="2026-07-01">', date(2026, 7, 1)),
    ('<script type="application/ld+json">{"datePublished": "2026-07-01T10:00:00Z"}</script>',
     date(2026, 7, 1)),
    ('<meta name="publishdate" content="0000-00-00">', None),
    ("<p>Tanpa keterangan</p>", None),
])
def test_tanggal_terbit_ditulis_dengan_banyak_cara(internet, page, published):
    internet["https://contoh.id/1"] = page
    assert fetch_article("https://contoh.id/1").published == published


@pytest.mark.parametrize("links, text", [
    (["/rute/1n", "/rute/1n/2", "/rute/1n/2"], "Satu\nDua"),
    (["?page=2"], "Satu\nDua"),
    (["?page=2", "?page=all"], "Satu\nSemuanya"),
    (["/rute/10d", "/rute/1n/foto", "/rute/1n2"], "Satu"),
])
def test_berita_yang_dibagi_beberapa_halaman(internet, links, text):
    internet["https://contoh.id/rute/1n"] = "Satu" + "".join(f'<a href="{link}"></a>' for link in links)
    internet["https://contoh.id/rute/1n/2"] = internet["https://contoh.id/rute/1n?page=2"] = "Dua"
    internet["https://contoh.id/rute/1n?page=all"] = "Semuanya"
    assert fetch_article("https://contoh.id/rute/1n").text == text


def test_halaman_yang_tidak_bisa_dibuka(internet):
    internet["https://contoh.id/1"] = 403
    with pytest.raises(Unreachable, match="kode 403"):
        fetch_article("https://contoh.id/1")


@pytest.mark.parametrize("url", [
    "javascript:alert(1)", "file:///etc/passwd", "contoh.id/1", "https://", "https://[contoh.id/1"])
def test_yang_bukan_tautan_ditolak(url):
    for step in (clean_url, fetch_article):
        with pytest.raises(ReadError, match="salah ketik"):
            step(url)


@pytest.mark.parametrize("rules, allowed", [
    ("User-agent: *\nDisallow: /cari", True),
    ("User-agent: *\nDisallow: /berita", False),
    ("User-agent: ChatGPT-User\nDisallow: /", False),
    (("# Use of any tool designed to data mine or scrape the content\n"
      "# using automated means is prohibited without permission"), False),
    ("User-agent: *\nContent-Signal: search=yes, ai-input=no\nAllow: /", False),
    ("User-agent: *\nContent-Signal: search=yes, ai-train=no\nAllow: /", True),
    (403, False),
    (404, True),
])
def test_aturan_robots_txt_dipatuhi(internet, rules, allowed):
    internet["https://a.id/robots.txt"] = rules
    internet["https://a.id/berita/1"] = "Rute 1N dihapus"
    assert may_read("https://a.id/berita/1") is allowed
    if not allowed:
        with pytest.raises(NotAllowed):
            fetch_article("https://a.id/berita/1")


def test_kalau_izinnya_tidak_bisa_diperiksa_beritanya_tidak_dibuka(internet):
    internet["https://a.id/robots.txt"] = 503
    internet["https://a.id/berita/1"] = "Rute 1N dihapus"
    with pytest.raises(Unreachable, match="izin membacanya belum bisa diperiksa"):
        fetch_article("https://a.id/berita/1")
    internet["https://a.id/robots.txt"] = 404  # situsnya sudah pulih
    assert fetch_article("https://a.id/berita/1").text == "Rute 1N dihapus"


def test_izin_juga_diperiksa_kalau_beritanya_dialihkan():
    """Memakai server sungguhan dengan dua nama: localhost boleh dibaca, sedangkan 127.0.0.1 tidak."""
    opened = []

    class Site(BaseHTTPRequestHandler):
        def do_GET(self):
            opened.append(self.headers["Host"].partition(":")[0] + self.path)
            page = pages.get(opened[-1], "")
            self.send_response(302 if page.startswith("http") else 200 if page else 404)
            self.send_header("Location", page if page.startswith("http") else "")
            self.end_headers()
            self.wfile.write(page.encode())

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Site) as server:
        allowed, forbidden = (f"http://{name}:{server.server_port}" for name in ("localhost", "127.0.0.1"))
        pages = {
            "localhost/pendek": f"{allowed}/berita",
            "localhost/berita": 'Satu<a href="/berita/2"></a>',
            "localhost/berita/2": "Dua",
            "localhost/keluar": f"{forbidden}/berita",
            "127.0.0.1/robots.txt": "User-agent: *\nDisallow: /berita",
            "127.0.0.1/berita": "Rahasia",
        }
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            assert fetch_article(f"{allowed}/pendek").text == "Satu\nDua"
            with pytest.raises(NotAllowed):
                fetch_article(f"{allowed}/keluar")
        finally:
            server.shutdown()
    assert "127.0.0.1/robots.txt" in opened and "127.0.0.1/berita" not in opened


def test_larangan_di_halaman_beritanya_dipatuhi(internet):
    internet["https://a.id/1"] = """<p>Rute 1N dihapus.</p>
        <footer>Dilarang keras mengambil konten atau melakukan crawling untuk AI tanpa izin.</footer>"""
    internet["https://a.id/2"] = "Pelanggan dilarang merokok di halte. Pemprov memakai AI untuk memantau."
    with pytest.raises(NotAllowed):
        fetch_article("https://a.id/1")
    assert "dilarang merokok" in fetch_article("https://a.id/2").text


def test_tautan_yang_sama_tidak_dianggap_dua():
    assert clean_url(" https://a.id/x?id=1&utm_source=openai#atas ") == "https://a.id/x?id=1"
    assert clean_url("https://a.id/rute’s") == clean_url("https://a.id/rute%E2%80%99s")


def fake_openai(monkeypatch, status: int, body: dict) -> list:
    """Ganti server OpenAI dengan jawaban tetap, dan catat permintaan yang dikirim."""
    sent = []

    def answer(request):
        sent.append(json.loads(request.content))
        return httpx2.Response(status, json=body)

    client = httpx2.Client(transport=httpx2.MockTransport(answer))
    monkeypatch.setattr(openai, "OpenAI", partial(openai.OpenAI, api_key="kunci-tes",
                                                  http_client=client, max_retries=0))
    return sent


def openai_says(text: str, *steps: dict) -> dict:
    """Bentuk jawaban OpenAI: langkah mencarinya, lalu teksnya."""
    return {
        "id": "resp_1", "object": "response", "created_at": 0, "status": "completed",
        "model": "gpt-6-luna", "parallel_tool_calls": True, "tool_choice": "auto", "tools": [],
        "output": [*steps, {
            "id": "msg_1", "type": "message", "role": "assistant", "status": "completed",
            "content": [{"type": "output_text", "annotations": [], "text": text}]}],
    }


def test_permintaan_membaca_berita(monkeypatch):
    answer = json.dumps({"catatan": [a_note().model_dump()]})
    sent = fake_openai(monkeypatch, 200, openai_says(answer))
    assert ask_ai(Article(ARTICLE, published=date(2026, 5, 4))) == [a_note()]
    assert sent[0]["input"] == f"Beritanya terbit 2026-05-04.\n\n{ARTICLE}"
    assert sent[0]["store"] is False and "tools" not in sent[0]
    assert sent[0]["text"]["format"]["strict"] is True


def test_permintaan_mencari_berita(monkeypatch):
    links = ["https://a.id/1?utm_source=openai", "https://a.id/1", "tidak ada", "http://localhost/",
             "https://[rusak",
             *(f"https://b.id/{number}" for number in range(9))]
    search = {"id": "ws_1", "type": "web_search_call", "status": "completed",
              "action": {"type": "search", "queries": ["transjakarta 11B"]}}
    sent = fake_openai(monkeypatch, 200, openai_says(json.dumps({"tautan": links}), search))
    assert search_news("Rute 11B berubah") == [
        "https://a.id/1", "https://b.id/0", "https://b.id/1", "https://b.id/2", "https://b.id/3"]
    assert sent[0]["tools"][0]["type"] == "web_search"
    assert sent[0]["tool_choice"] == "required" and sent[0]["max_tool_calls"] == 2


@pytest.mark.parametrize("status, message", [(401, "menolak API key"), (429, "Saldo"), (400, "x")])
def test_penolakan_openai_dijelaskan(monkeypatch, status, message):
    fake_openai(monkeypatch, status, {"error": {"message": "x", "type": "x", "code": "x"}})
    with pytest.raises(AIError, match=message):
        ask_ai(Article(ARTICLE))


def test_jawaban_yang_terpotong(monkeypatch):
    fake_openai(monkeypatch, 200, openai_says('{"catatan": [{"jenis_ob'))
    with pytest.raises(ReadError, match="tidak memberi jawaban"):
        ask_ai(Article(ARTICLE))
