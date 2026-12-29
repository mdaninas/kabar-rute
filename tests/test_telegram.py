"""Tahap 10: memilih halte di Telegram, lalu dikabari. Telegram diganti jawaban yang disiapkan."""

import re
from datetime import timedelta
from http.client import IncompleteRead
from urllib.error import URLError

import pytest

from app import alerts
from app.alerts import send_news
from app.bot import FULL, HELP, MAX_STOPS
from app.db import claim
from app.telegram import secret

TOSARI = "B05774P"  # 1N ditutup 1 Juli 2026


@pytest.fixture
def chat(web, database, telegram):
    """Satu orang yang memakai botnya. Hasilnya adalah yang dikirim balik ke orang itu."""

    def send(update: dict, status: int = 204) -> list[tuple[str, dict]]:
        telegram.sent.clear()
        answer = web.post("/telegram", json={"update_id": 1} | update,
                          headers={"X-Telegram-Bot-Api-Secret-Token": secret()})
        assert answer.status_code == status
        return telegram.sent

    yield send
    database.execute("DELETE FROM follows")


def said(text: str, chat_id: int = 7, kind: str = "private") -> dict:
    return {"message": {"message_id": 1, "chat": {"id": chat_id, "type": kind}, "text": text}}


def pressed(data: str, buttons: list | None, chat_id: int = 7) -> dict:
    """Tombol ditekan. Telegram ikut mengirim pesan tempat tombolnya berada, kecuali sudah lama."""
    message = {"message_id": 5, "chat": {"id": chat_id, "type": "private"}}
    if buttons:
        message["reply_markup"] = {"inline_keyboard": buttons}
    return {"callback_query": {"id": "99", "from": {"id": chat_id}, "data": data, "message": message}}


def buttons_in(sent: list[tuple[str, dict]]) -> dict[str, str]:
    """Isi tiap tombol, dan yang terjadi kalau ditekan."""
    rows = sent[-1][1]["reply_markup"]["inline_keyboard"]
    return {button["callback_data"]: button["text"] for row in rows for button in row}


def follows(database) -> list[tuple[int, str]]:
    return database.execute("SELECT chat_id, place_id FROM follows ORDER BY 1, 2").fetchall()


def test_memilih_halte_dari_tautan_di_halaman_web(chat, database):
    [(method, answer)] = chat(said(f"/start {TOSARI}"))
    assert method == "sendMessage" and answer["chat_id"] == 7
    assert "rute di <b>Tosari 2</b> berubah, kamu dikabari di sini" in answer["text"]
    assert follows(database) == [(7, TOSARI)]


def test_memilih_dan_menghapus_halte_lewat_tombol(chat, database):
    buttons = buttons_in(chat(said("tosari")))
    assert buttons[f"+{TOSARI}"] == "Tosari 2" and len(buttons) > 1

    rows = [[{"text": text, "callback_data": data}] for data, text in buttons.items()]
    note, edit = chat(pressed(f"+{TOSARI}", rows))
    assert note == ("answerCallbackQuery", {
        "callback_query_id": "99", "text": "Kalau rute di Tosari 2 berubah, kamu dikabari di sini."})
    assert edit[0] == "editMessageReplyMarkup" and edit[1]["message_id"] == 5
    assert buttons_in([edit]) == {
        (f"-{TOSARI}" if data == f"+{TOSARI}" else data):
        ("✅ Tosari 2" if data == f"+{TOSARI}" else text) for data, text in buttons.items()}
    assert follows(database) == [(7, TOSARI)]

    # Tandanya juga ada kalau dicari lagi, dan di daftar pilihannya
    assert buttons_in(chat(said("tosari")))[f"-{TOSARI}"] == "✅ Tosari 2"
    assert buttons_in(chat(said("/halte"))) == {f"-{TOSARI}": "✅ Tosari 2"}

    note, edit = chat(pressed(f"-{TOSARI}", edit[1]["reply_markup"]["inline_keyboard"]))
    assert note[1]["text"] == "Tosari 2 sudah dihapus dari pilihanmu."
    assert buttons_in([edit]) == buttons
    assert follows(database) == []


def test_tombol_di_pesan_yang_sudah_lama_tetap_bisa_ditekan(chat, database):
    [(method, _)] = chat(pressed(f"+{TOSARI}", None))
    assert method == "answerCallbackQuery" and follows(database) == [(7, TOSARI)]


@pytest.mark.parametrize("text, expected", [
    ("zzz", "Tidak ada halte bernama “zzz”. Coba ketik sebagian namanya saja"),
    ("mangarai", "Tidak ada halte bernama “mangarai”. Mungkin maksudmu"),
    ("a", "ini 10 yang pertama"),
    ("<i>zzz</i>", "“&lt;i&gt;zzz&lt;/i&gt;”"),
    ("/halte", "Kamu belum memilih halte"),
    ("/start", HELP),
    ("/start tidak-ada", HELP),
    ("/help", HELP),
    ("", HELP),  # misalnya stiker
])
def test_jawaban_pesan(chat, text, expected):
    [(_, answer)] = chat(said(text))
    assert expected in answer["text"]


def test_nama_kembar_bisa_dibedakan_dari_rutenya(chat):
    buttons = buttons_in(chat(said("keselamatan")))
    twins = [text for text in buttons.values() if text.startswith("Keselamatan (")]
    assert len(twins) == len(set(twins)) == 2


def test_berhenti_dikabari(chat, database):
    blocked = {"my_chat_member": {"chat": {"id": 7, "type": "private"},
                                  "new_chat_member": {"status": "kicked"}}}
    for stop in (said("/berhenti"), blocked):
        chat(said(f"/start {TOSARI}"))
        chat(said(f"/start {TOSARI}", chat_id=8))
        chat(stop)
        assert follows(database) == [(8, TOSARI)]


def test_jumlah_halte_dibatasi(web, chat, database):
    places = sorted(web.app.state.places.names)
    for place_id in places[:MAX_STOPS]:
        chat(said(f"/start {place_id}"))
    [(_, answer)] = chat(said(f"/start {places[MAX_STOPS]}"))
    assert answer["text"] == FULL
    [(_, note)] = chat(pressed(f"+{places[MAX_STOPS]}", None))
    assert note["text"] == FULL and note["show_alert"]
    assert len(follows(database)) == MAX_STOPS
    [(_, answer)] = chat(said(f"/start {places[0]}"))  # yang sudah dipilih tetap boleh dipilih lagi
    assert answer["text"] != FULL


def test_grup_tidak_dilayani(chat, database):
    assert not chat(said(f"/start {TOSARI}", chat_id=-5, kind="group"))
    assert not follows(database)


@pytest.mark.parametrize("header, token", [("salah", "123:tes"), ("", "123:tes"), (None, None)])
def test_kiriman_yang_bukan_dari_telegram_ditolak(web, telegram, database, monkeypatch, header, token):
    if token is None:  # versi yang tidak punya bot
        monkeypatch.delenv("TELEGRAM_TOKEN")
        header = secret()
    answer = web.post("/telegram", json=said(f"/start {TOSARI}"),
                      headers={"X-Telegram-Bot-Api-Secret-Token": header})
    assert answer.status_code == 404
    assert not telegram.sent and not follows(database)


def test_jawaban_yang_gagal_terkirim(chat, database, telegram, capsys):
    telegram.failing = {7: 400}
    assert not chat(said("/help"))  # ditolak, jadi percuma dicoba lagi

    # Kalau jawabannya bukan 2xx, Telegram mengirim pesan orangnya sekali lagi
    telegram.failing = {7: URLError("tidak ada internet")}
    assert not chat(said(f"/start {TOSARI}"), status=503)
    telegram.failing = {}
    assert chat(said(f"/start {TOSARI}")) and follows(database) == [(7, TOSARI)]
    assert "123:tes" not in capsys.readouterr().out


def follow(database, chat_id: int, *places: str, since: str = "2026-07-15") -> None:
    """Memilih halte pada tanggal ini. Semua kabar di database muncul sesudahnya."""
    for place_id in places:
        database.execute("INSERT INTO follows VALUES (%s, %s, %s, %s)", [chat_id, place_id, since, since])


def texts(telegram) -> list[tuple[int, str]]:
    """Pesan yang terkirim, tanpa tag dan dengan spasi biasa."""
    sent = [(params["chat_id"], re.sub(r"<[^>]+>", "", params["text"]).replace("\u00a0", " "))
            for _, params in telegram.sent]
    telegram.sent.clear()
    return sent


def test_kabar_baru_dikirim_sekali(web, chat, database, telegram):
    follow(database, 7, TOSARI)
    follow(database, 8, "B00322P")  # DPR MPR 2, tidak ada yang berubah di sini
    send_news(web.app.state)
    assert f'<a href="https://kabar.test/halte/{TOSARI}">Tosari 2</a>' in telegram.sent[0][1]["text"]
    assert texts(telegram) == [(7, ("Tosari 2\n"
                                    "1N tidak lewat sini lagi.\n"
                                    "Rute 1N ditutup sejak 1 Juli 2026.\n"
                                    "Pengganti: 1P dan 9D, pindah di Benhil 3 atau Plaza Sentral.\n"
                                    "Sumber: cnnindonesia.com"))]
    send_news(web.app.state)
    assert not telegram.sent


def test_perubahan_yang_sudah_lama_tidak_dikirim(web, chat, database, telegram):
    follow(database, 7, TOSARI, since="2026-08-15")
    send_news(web.app.state)
    assert not telegram.sent


def test_kejadian_yang_sama_di_beberapa_halte_digabung(web, chat, database, telegram):
    follow(database, 7, TOSARI, "B00158P", "B00127P")
    send_news(web.app.state)
    [(_, text)] = texts(telegram)
    first, second = text.split("\n\n")
    assert first.startswith("Benhil 3 dan Tosari 2\n1N tidak lewat sini lagi.")
    assert second.startswith("Blok E\n1N tidak lewat sini lagi.")
    assert "Penggantinya tidak lewat halte ini." in second


def test_pesan_yang_terlalu_panjang_dibagi(web, chat, database, telegram, monkeypatch):
    follow(database, 7, TOSARI, "H00092P")
    monkeypatch.setattr(alerts, "MAX_LENGTH", 400)
    send_news(web.app.state)
    assert len(texts(telegram)) == 2


@pytest.mark.parametrize("trouble", [
    500, URLError("tidak ada internet"), TimeoutError(), IncompleteRead(b"")], ids=repr)
def test_yang_gagal_dikirim_dicoba_lagi(web, chat, database, telegram, trouble):
    follow(database, 7, TOSARI)
    follow(database, 8, TOSARI)
    telegram.failing = {7: trouble}
    send_news(web.app.state)
    assert [chat_id for chat_id, _ in texts(telegram)] == [8]  # orang berikutnya tetap dikabari

    telegram.failing = {}
    send_news(web.app.state)
    assert [chat_id for chat_id, _ in texts(telegram)] == [7]


def test_yang_memblokir_botnya_dilupakan(web, chat, database, telegram):
    follow(database, 7, TOSARI, "H00126P")
    follow(database, 8, TOSARI)
    telegram.failing = {7: 403}
    send_news(web.app.state)
    assert follows(database) == [(8, TOSARI)]


def test_pekerjaan_harian_tidak_jalan_dua_kali(database):
    """Vercel kadang memanggil jadwal yang sama dua kali, dan pesannya tidak boleh ikut dobel."""
    hour = timedelta(hours=1)
    assert [claim(database, "tes", hour), claim(database, "tes", hour)] == [True, False]
    assert claim(database, "tes", timedelta(0))
