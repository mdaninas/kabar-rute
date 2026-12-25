"""Tahap 5: AI membaca berita, program memeriksa, pemilik aplikasi menyimpan.

OpenAI tidak benar-benar dipanggil di sini. Beritanya dikarang untuk tes, halte dan rutenya dari data.
"""

import json
import re
from functools import partial

import httpx2
import openai
import pytest

from app import editor
from app.checker import check_note, is_written, same_stop
from app.evidence import evidence_path, link_evidence, read_evidence
from app.reader import Note, ReadError, ask_ai

URL = "https://contoh.id/jak-06"
ARTICLE = """Transjakarta menambah empat titik berhenti di rute JAK.06 Kampung Rambutan - Pondok Gede.
Titik baru itu ada di Masjid Jami Al-Iltisham, RSUD Cipayung, Kantor Kelurahan Bambu Apus,
dan Jalan Panti Sosial TKI. Layanan ini gratis dan beroperasi pukul 05.00 sampai 22.00."""
STOPS = ["Masjid Jami Al-Iltisham", "RSUD Cipayung", "Kantor Kelurahan Bambu Apus",
         "Jalan Panti Sosial TKI"]
OWN_PAGE = {"sec-fetch-site": "same-origin"}


def a_note(**changes) -> Note:
    return Note(**({
        "jenis_objek": "rute", "objek": "JAK 06", "tentang": "jalur",
        "judul": "Titik henti JAK.06 ditambah", "musiman": False, "berlaku_sejak": None,
        "pengganti": None, "rute_pengganti": [], "halte_disebut": STOPS,
        "kutipan": "Transjakarta menambah empat titik berhenti di rute JAK.06",
    } | changes))


def check(web, note: Note, article: str = ARTICLE, evidence: list | None = None):
    state = web.app.state
    with state.pool.connection() as conn:
        return check_note(conn, state, article, URL, note,
                          read_evidence() if evidence is None else evidence)


def test_catatan_yang_benar_lolos(web):
    result = check(web, a_note())
    assert result.passed and not result.known
    assert result.row["objek_id"] == "JAK.06"
    assert result.row["versi_data"] == "2026-05-07"  # tanggalnya tidak ada di berita
    # 16 halte JAK.06 berubah di data. Beritanya hanya menyebut 4 nama, di dua sisi jalan.
    assert len(result.row["hanya_halte"].split()) == len(result.stops) == 8


@pytest.mark.parametrize("changes, reason", [
    ({"kutipan": "Rute JAK.06 resmi dihentikan mulai pekan depan"}, "Kutipannya tidak ada"),
    ({"objek": "JAK.999"}, "JAK.999 tidak ada di data"),
    ({"tentang": "tarif"}, "tarif rute JAK.06 tidak berubah"),
    ({"berlaku_sejak": "2026-05-02"}, "tidak tertulis di berita"),
    ({"judul": "Titik henti JAK.07 ditambah"}, "JAK.07 di judul"),
    ({"pengganti": "7F", "rute_pengganti": ["7F"]}, "Rute pengganti 7F tidak ada di berita"),
    ({"halte_disebut": []}, "tidak menyebut halte mana yang berubah"),
    ({"halte_disebut": ["RSUD Cipayung", "Halim", "Cililitan", "Cawang"]}, "Sebagian besar halte"),
])
def test_karangan_ai_ditolak(web, changes, reason):
    result = check(web, a_note(**changes))
    assert not result.passed and result.row is None
    assert any(reason in item.text for item in result.checks if not item.ok)


def test_rute_yang_ditutup_berlaku_untuk_semua_halte(web):
    article = "Mulai 1 Juli 2026 rute 1N dihapus. Pelanggan bisa naik 9D lalu 1P di Plaza Sentral."
    note = a_note(objek="1N", judul="Rute 1N ditutup", berlaku_sejak="2026-07-01",
                  pengganti="9D lalu 1P, pindah di Plaza Sentral", rute_pengganti=["9D", "1P"],
                  halte_disebut=[], kutipan="Mulai 1 Juli 2026 rute 1N dihapus")
    assert len(check(web, note, article, evidence=[]).stops) == 52
    assert check(web, note, article).known  # sudah ada di bukti.csv


def test_perubahan_sebelum_data_lama_ditolak(web):
    article = "Mulai 12 Agustus 2025 rute 7Q hanya sampai Halte Cawang Cililitan."
    note = a_note(objek="7Q", tentang="nama", judul="Rute 7Q sampai Cawang Cililitan",
                  berlaku_sejak="2025-08-12", kutipan=article)
    assert any("di luar rentang data" in item.text for item in check(web, note, article).checks)


def test_rute_yang_hanya_ada_di_versi_tengah(web):
    article = ("Mulai 11 Juni 2026 Transjakarta membuka rute PRJ2 Kampung Melayu - JIEXPO Kemayoran. "
               "Rute ini hanya ada selama Jakarta Fair.")
    note = a_note(objek="PRJ2", judul="Rute PRJ2 khusus Jakarta Fair", musiman=True,
                  berlaku_sejak="2026-06-11", halte_disebut=[],
                  kutipan="Rute ini hanya ada selama Jakarta Fair")
    result = check(web, note, article)
    assert result.passed and result.row["versi_data"] == "2026-06-30"
    assert len(result.stops) == 15


def test_berita_yang_waktunya_tidak_cocok_ditolak(web):
    # Di data, JAK.42A hilang antara 30 Juni dan 28 Juli
    article = "Mulai {} 2026 rute JAK.42A Pondok Kelapa - Kalimalang tidak dilayani lagi."
    note = a_note(objek="JAK.42A", judul="Rute JAK.42A tidak dilayani lagi", halte_disebut=[],
                  kutipan="rute JAK.42A Pondok Kelapa - Kalimalang tidak dilayani lagi")
    july = note.model_copy(update={"berlaku_sejak": "2026-07-18"})
    april = note.model_copy(update={"berlaku_sejak": "2026-04-18"})
    assert check(web, july, article.format("18 Juli")).passed
    result = check(web, april, article.format("18 April"))
    assert any("terlalu jauh dari tanggal" in item.text for item in result.checks if not item.ok)


def test_tarif_baru_harus_tertulis_di_berita(web):
    article = "Mulai 1 September 2026 tarif rute SH2 Blok M - Bandara naik menjadi {} per orang."
    note = a_note(objek="SH2", tentang="tarif", judul="Tarif SH2 naik", halte_disebut=[],
                  berlaku_sejak="2026-09-01", kutipan="Mulai 1 September 2026 tarif rute SH2")
    assert len(check(web, note, article.format("Rp15.000"), evidence=[]).stops) == 24
    assert not check(web, note, article.format("Rp15.500"), evidence=[]).passed


@pytest.mark.parametrize("code, text, expected", [
    ("Rp15.000", "menjadi Rp 15.000", True),
    ("Rp15 ribu", "menjadi Rp15.000", True),
    ("Rp15.000", "menjadi Rp15 ribu", True),
    ("Rp15.000", "menjadi Rp15.500", False),
    ("Rp15.000", "menjadi Rp150.000", False),
    ("05.00", "mulai pukul 05.30", False),
    ("JAK.06", "rute JAK 6", True),
    ("JAK.06", "rute JAK.60", False),
    ("1N", "rute 11N", False),
])
def test_kode_dan_harga_yang_mirip_tidak_tertukar(code, text, expected):
    assert is_written(code, text) is expected


def test_nama_halte_yang_mirip_tidak_tertukar():
    assert same_stop("Masjid Jami Al-Iltisham", "Sbr. Masjid Jami' Al-Itisham")
    assert not same_stop("Jalan Mini II", "Jln. Mini III")
    assert not same_stop("Tosari 2", "Tosari 3")


@pytest.fixture
def ai(monkeypatch):
    """Halaman berita dan OpenAI diganti jawaban yang sudah disiapkan. bukti.csv dikembalikan lagi."""
    monkeypatch.setenv("OPENAI_API_KEY", "kunci-tes")
    monkeypatch.setattr(editor, "fetch_article", lambda url: ARTICLE)
    monkeypatch.setattr(editor, "ask_ai", lambda article: [a_note()])
    before = evidence_path().read_bytes()
    yield monkeypatch
    evidence_path().write_bytes(before)


def test_dari_tautan_sampai_tampil_ke_penumpang(web, database, ai):
    assert "Belum ada kabar" in web.get("/halte/B06788P").text  # RSUD Cipayung

    page = web.post("/berita", data={"url": URL}, headers=OWN_PAGE).text
    assert "Akan tampil di 8 halte" in page
    assert "Belum ada kabar" in web.get("/halte/B06788P").text  # belum disimpan

    token = re.search(r'name="token" value="(\w+)"', page)[1]
    assert "Tersimpan" in web.post("/berita/simpan", data={"token": token}, headers=OWN_PAGE).text
    assert "JAK.06 mulai lewat sini" in web.get("/halte/B06788P").text
    assert read_evidence()[-1]["objek_id"] == "JAK.06"

    # Tombol simpan yang ditekan dua kali tidak membuat baris ganda
    web.post("/berita/simpan", data={"token": token}, headers=OWN_PAGE)
    assert len(read_evidence()) == 36

    evidence_path().write_bytes(evidence_path().read_bytes().rsplit(b"\n", 2)[0] + b"\n")
    link_evidence(database, read_evidence())


def test_masalah_dijelaskan_di_halaman(web, ai):
    def broken(article):
        raise ReadError("Saldo OpenAI-mu habis.")

    ai.setattr(editor, "ask_ai", broken)
    assert "Saldo OpenAI-mu habis." in web.post("/berita", data={"url": URL}, headers=OWN_PAGE).text


def test_situs_lain_tidak_bisa_memakai_api_key(web, ai):
    for site in ({}, {"sec-fetch-site": "cross-site"}):
        assert web.post("/berita", data={"url": URL}, headers=site).status_code == 403


def test_tanpa_api_key_hanya_ada_petunjuk(web, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    page = web.get("/berita").text
    assert "API key OpenAI belum diisi" in page and "<form class=\"reader\"" not in page
    assert "Tambah kabar dari berita" not in web.get("/").text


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


def test_permintaan_ke_openai(monkeypatch):
    answer = {"catatan": [a_note().model_dump()]}
    sent = fake_openai(monkeypatch, 200, {
        "id": "resp_1", "object": "response", "created_at": 0, "status": "completed",
        "model": "gpt-6-luna", "parallel_tool_calls": True, "tool_choice": "auto", "tools": [],
        "output": [{"id": "msg_1", "type": "message", "role": "assistant", "status": "completed",
                    "content": [{"type": "output_text", "annotations": [],
                                 "text": json.dumps(answer)}]}],
    })
    assert ask_ai(ARTICLE) == [a_note()]
    assert sent[0]["input"] == ARTICLE and sent[0]["store"] is False
    assert sent[0]["text"]["format"]["strict"] is True


@pytest.mark.parametrize("status, message", [(401, "menolak API key"), (429, "Saldo")])
def test_penolakan_openai_dijelaskan(monkeypatch, status, message):
    fake_openai(monkeypatch, status, {"error": {"message": "x", "type": "x", "code": "x"}})
    with pytest.raises(ReadError, match=message):
        ask_ai(ARTICLE)
