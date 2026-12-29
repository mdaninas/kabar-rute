"""Tahap 5: AI membaca berita, program memeriksa, pemilik aplikasi menyimpan.

OpenAI tidak benar-benar dipanggil di sini. Beritanya dikarang untuk tes, halte dan rutenya dari data.
"""

import re
from datetime import date
from pathlib import Path

import pytest

from app import editor, inbox
from app.article import Article, NotAllowed, Unreachable
from app.checker import check_note, is_written, same_stop
from app.evidence import EvidenceError, add_evidence, evidence_path, link_evidence, read_evidence
from app.inbox import shown_to_riders
from app.reader import Note

URL = "https://contoh.id/jak-06"
ARTICLE = """Transjakarta menambah empat titik berhenti di rute JAK.06 Kampung Rambutan - Pondok Gede.
Titik baru itu ada di Masjid Jami Al-Iltisham, RSUD Cipayung, Kantor Kelurahan Bambu Apus,
dan Jalan Panti Sosial TKI. Layanan ini gratis dan beroperasi pukul 05.00 sampai 22.00."""
STOPS = ["Masjid Jami Al-Iltisham", "RSUD Cipayung", "Kantor Kelurahan Bambu Apus",
         "Jalan Panti Sosial TKI"]
OWN_PAGE = {"sec-fetch-site": "same-origin"}


def a_note(**changes) -> Note:
    return Note(**({
        "jenis_objek": "rute", "objek": "JAK 06", "tentang": "jalur", "perubahan": "berubah",
        "judul": "Titik henti JAK.06 ditambah", "musiman": False, "berlaku_sejak": None,
        "pengganti": None, "rute_pengganti": [], "halte_disebut": STOPS,
        "kutipan": "Transjakarta menambah empat titik berhenti di rute JAK.06",
    } | changes))


def check(web, note: Note, text: str = ARTICLE, evidence: list | None = None, **dates):
    """Periksa satu catatan. Bukti yang sudah ada bisa diganti dulu."""
    state = web.app.state
    with state.pool.connection() as conn, conn.transaction(force_rollback=True):
        if evidence is not None:
            link_evidence(conn, evidence)
        return check_note(conn, state, Article(text, **dates), URL, note)


def problems(result) -> str:
    return " ".join(item.text for item in result.checks if not item.ok)


def shown(web, result) -> dict[str, int]:
    """Yang dibaca penumpang kalau kabar ini disimpan, dan di berapa halte."""
    state = web.app.state
    with state.pool.connection() as conn, conn.transaction(force_rollback=True):
        link_evidence(conn, [result.row])
        found = shown_to_riders(conn, state, result.row)
    return {headline.replace("\u00a0", " "): len(stops) for headline, stops in found.items()}


def test_catatan_yang_benar_lolos(web):
    result = check(web, a_note())
    assert result.passed
    assert result.row["objek_id"] == "JAK.06"
    assert result.row["versi_data"] == "2026-05-07"  # tanggalnya tidak ada di berita
    # 16 halte JAK.06 berubah di data. Beritanya hanya menyebut 4 nama, di dua sisi jalan.
    assert len(result.row["hanya_halte"].split()) == 8
    assert shown(web, result) == {"JAK.06 mulai lewat sini": 8}


@pytest.mark.parametrize("changes, reason", [
    ({"kutipan": "Rute JAK.06 resmi dihentikan mulai pekan depan"}, "Kutipannya tidak ada"),
    ({"objek": "JAK.999"}, "JAK.999 tidak ada di data"),
    ({"tentang": "tarif"}, "tarif rute JAK.06 tidak berubah"),
    ({"berlaku_sejak": "2026-05-02"}, "tidak tertulis di berita"),
    ({"judul": "Titik henti JAK.07 ditambah"}, "JAK.07 di judul"),
    ({"pengganti": "7F", "rute_pengganti": ["7F"]}, "Rute pengganti 7F tidak ada di berita"),
    ({"halte_disebut": []}, "tidak menyebut halte mana yang berubah"),
    ({"halte_disebut": ["RSUD Cipayung", "Halim", "Cililitan", "Cawang"]}, "Sebagian besar halte"),
    ({"perubahan": "ditutup"}, "padahal di data tidak ada yang hilang"),
])
def test_karangan_ai_ditolak(web, changes, reason):
    result = check(web, a_note(**changes))
    assert not result.passed and result.row is None
    assert reason in problems(result)


def test_rute_yang_ditutup_berlaku_untuk_semua_halte(web):
    article = "Mulai 1 Juli 2026 rute 1N dihapus. Pelanggan bisa naik 9D lalu 1P di Plaza Sentral."
    note = a_note(objek="1N", perubahan="ditutup", judul="Rute 1N ditutup", berlaku_sejak="2026-07-01",
                  pengganti="9D lalu 1P, pindah di Plaza Sentral", rute_pengganti=["9D", "1P"],
                  halte_disebut=[], kutipan="Mulai 1 Juli 2026 rute 1N dihapus")
    assert shown(web, check(web, note, article, evidence=[])) == {"1N tidak lewat sini lagi": 52}
    assert "sudah tercatat" in problems(check(web, note, article))  # sudah ada di bukti.csv


def test_kabar_tentang_halte(web):
    article = ("Mulai 6 Mei 2026 Halte Manggarai ditutup sementara karena ada pembangunan. "
               "Halte Setiabudi berganti nama menjadi Setiabudi Integritas mulai 21 Juni 2026.")
    closed = a_note(jenis_objek="halte", objek="Manggarai", perubahan="ditutup", halte_disebut=[],
                    judul="Halte Manggarai tutup sementara", berlaku_sejak="2026-05-06",
                    kutipan="Halte Manggarai ditutup sementara karena ada pembangunan")
    renamed = a_note(jenis_objek="halte", objek="Halte Setiabudi", tentang="nama", halte_disebut=[],
                     judul="Halte Setiabudi berganti nama", berlaku_sejak="2026-06-21",
                     kutipan="Halte Setiabudi berganti nama menjadi Setiabudi Integritas")
    for note, place_id, headline in ((closed, "H00126P", "4, 4D, 6M, dan B25 tidak lewat sini lagi"),
                                     (renamed, "H00215P", "Dulu bernama Setiabudi")):
        result = check(web, note, article, evidence=[])
        assert result.row["objek_id"] == place_id and shown(web, result) == {headline: 1}

    # Haltenya tidak ada, yang berubah bukan tarifnya, dan ada dua halte yang namanya sama
    for changes, reason in (({"objek": "Halte Bulan"}, "tidak ada perubahan di Halte Bulan"),
                            ({"tentang": "tarif"}, "tidak ada perubahan di Manggarai"),
                            ({"objek": "Keselamatan"}, "Keselamatan cocok dengan 2 halte")):
        result = check(web, closed.model_copy(update=changes), article, evidence=[])
        assert not result.passed and reason in problems(result)


def test_perubahan_sebelum_data_lama_ditolak(web):
    article = "Mulai 12 Agustus 2025 rute 7Q hanya sampai Halte Cawang Cililitan."
    note = a_note(objek="7Q", tentang="nama", judul="Rute 7Q sampai Cawang Cililitan",
                  berlaku_sejak="2025-08-12", kutipan=article)
    assert "di luar rentang data" in problems(check(web, note, article))


def test_rute_yang_hanya_ada_di_versi_tengah(web):
    article = ("Mulai 11 Juni 2026 Transjakarta membuka rute PRJ2 Kampung Melayu - JIEXPO Kemayoran. "
               "Rute ini hanya ada selama Jakarta Fair.")
    note = a_note(objek="PRJ2", judul="Rute PRJ2 khusus Jakarta Fair", musiman=True,
                  perubahan="dibuka", berlaku_sejak="2026-06-11", halte_disebut=[],
                  kutipan="Rute ini hanya ada selama Jakarta Fair")
    result = check(web, note, article)
    assert result.passed and result.row["versi_data"] == "2026-06-30"
    assert shown(web, result) == {"Rute PRJ2 khusus Jakarta Fair sejak 11 Juni 2026": 15}


def test_berita_yang_waktunya_tidak_cocok_ditolak(web):
    # Di data, JAK.42A hilang antara 30 Juni dan 28 Juli
    article = "Mulai {} 2026 rute JAK.42A Pondok Kelapa - Kalimalang tidak dilayani lagi."
    note = a_note(objek="JAK.42A", judul="Rute JAK.42A tidak dilayani lagi", halte_disebut=[],
                  perubahan="ditutup",
                  kutipan="rute JAK.42A Pondok Kelapa - Kalimalang tidak dilayani lagi")
    july = note.model_copy(update={"berlaku_sejak": "2026-07-18"})
    april = note.model_copy(update={"berlaku_sejak": "2026-04-18"})
    assert check(web, july, article.format("18 Juli"), evidence=[]).passed
    assert "terlalu jauh dari tanggal" in problems(check(web, april, article.format("18 April")))


def test_tanggal_terbit_dipakai_kalau_beritanya_tidak_bertanggal(web):
    # Di data, JAK.07 berubah tiga kali: antara 29 Maret dan 7 Mei, antara 30 Juni dan 28 Juli,
    # lalu antara 28 Juli dan 31 Oktober
    article = "Transjakarta mengubah jalur JAK.07 di sekitar IPAL Grogol supaya lebih dekat ke rumah warga."
    note = a_note(objek="JAK.07", judul="Jalur JAK.07 berubah", halte_disebut=["IPAL Grogol"],
                  kutipan="Transjakarta mengubah jalur JAK.07 di sekitar IPAL Grogol")
    for published, seen_by in ((date(2026, 4, 20), "2026-05-07"), (date(2026, 10, 1), "2026-10-31")):
        assert check(web, note, article, published=published).row["versi_data"] == seen_by
    assert "terlalu jauh dari tanggal" in problems(check(web, note, article, published=date(2025, 4, 20)))


def test_berita_tahun_lalu_tidak_dikira_berita_tahun_ini(web):
    # Beritanya tidak menyebut tahun, lalu AI menebak tahun ini
    article = "Mulai 18 Juli rute JAK.42A Pondok Kelapa - Kalimalang tidak dilayani lagi."
    note = a_note(objek="JAK.42A", perubahan="ditutup", judul="Rute JAK.42A tidak dilayani lagi",
                  berlaku_sejak="2026-07-18", halte_disebut=[], kutipan=article)
    assert check(web, note, article, evidence=[], published=date(2026, 7, 16)).passed
    old = check(web, note, article, published=date(2025, 7, 16))
    assert "terbit 16\u00a0Juli\u00a02025, terlalu lama" in problems(old)
    # Halaman lama yang masih diperbarui, seperti di Wikipedia, boleh dipakai
    assert check(web, note, article, evidence=[],
                 published=date(2009, 1, 1), updated=date(2026, 8, 1)).passed


def test_tarif_baru_harus_tertulis_di_berita(web):
    article = "Mulai 1 September 2026 tarif rute SH2 Blok M - Bandara naik menjadi {} per orang."
    note = a_note(objek="SH2", tentang="tarif", judul="Tarif SH2 naik", halte_disebut=[],
                  berlaku_sejak="2026-09-01", kutipan="Mulai 1 September 2026 tarif rute SH2")
    result = check(web, note, article.format("Rp15.000"), evidence=[])
    assert shown(web, result) == {"Tarif SH2 jadi Rp15.000": 24}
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
def ai(web, monkeypatch):
    """Halaman berita dan OpenAI diganti jawaban yang sudah disiapkan. Setelah tes, semua dikembalikan."""
    monkeypatch.setenv("OPENAI_API_KEY", "kunci-tes")
    monkeypatch.setattr(editor, "fetch_article", lambda url: Article(ARTICLE))
    monkeypatch.setattr(inbox, "ask_ai", lambda article: [a_note()])
    before = evidence_path().read_bytes()
    yield monkeypatch
    evidence_path().write_bytes(before)
    with web.app.state.pool.connection() as conn:
        conn.execute("TRUNCATE searches, articles, notes, settings")
        link_evidence(conn, read_evidence())


def send(web, address: str, **data) -> str:
    """Tekan satu tombol di halaman /berita."""
    return web.post(f"/berita{address}", data=data, headers=OWN_PAGE).text


def note_ids(page: str) -> list[str]:
    return re.findall(r'name="note_id" value="(\d+)">Simpan', page)


def test_dari_tautan_sampai_tampil_ke_penumpang(web, ai):
    assert "Belum ada kabar" in web.get("/halte/B06788P").text  # RSUD Cipayung

    page = send(web, "", url=URL)
    assert "1 kabar menunggu persetujuanmu" in page and "Tampil di: 8 halte" in page
    assert "1 menunggu persetujuanmu" in web.get("/").text  # juga diberi tahu di halaman depan
    assert "Belum ada kabar" in web.get("/halte/B06788P").text  # belum disimpan

    [note_id] = note_ids(page)
    assert "Tersimpan" in send(web, "/simpan", note_id=note_id)
    assert "JAK.06 mulai lewat sini" in web.get("/halte/B06788P").text
    assert read_evidence()[-1]["objek_id"] == "JAK.06"

    # Tombol simpan yang ditekan dua kali tidak membuat baris ganda
    send(web, "/simpan", note_id=note_id)
    assert len(read_evidence()) == 36
    # Berita yang sama kalau dibaca lagi tidak ditawarkan lagi
    page = send(web, "", url=URL)
    assert "Kabar ini sudah tercatat." in page and not note_ids(page)


def test_kabar_yang_dibuang_tidak_ditawarkan_lagi(web, ai):
    [note_id] = note_ids(send(web, "", url=URL))
    assert not note_ids(send(web, "/buang", note_id=note_id))
    assert not note_ids(send(web, "/simpan", note_id=note_id))
    assert len(read_evidence()) == 35


def test_catatan_yang_tidak_lolos_tidak_bisa_disimpan(web, ai):
    ai.setattr(inbox, "ask_ai", lambda article: [a_note(objek="JAK.999")])
    page = send(web, "", url=URL)
    assert "Rute JAK.999 tidak ada di data." in page and not note_ids(page)
    with web.app.state.pool.connection() as conn:
        note_id = conn.execute("SELECT note_id FROM notes WHERE status = 'rejected'").fetchone()[0]
    send(web, "/simpan", note_id=note_id)
    assert len(read_evidence()) == 35


def test_dua_berita_tentang_perubahan_yang_sama_digabung(web, ai):
    send(web, "", url=URL)
    page = send(web, "", url="https://lain.id/jak-06?utm_source=x#atas")
    assert len(note_ids(page)) == 1
    assert re.search(r"Berita lain yang sama: <a [^>]*>contoh.id</a>", page)


@pytest.mark.parametrize("error, hint", [
    (Unreachable("Tautannya tidak bisa dibuka."), True),
    (NotAllowed(), False),  # situsnya melarang, jadi jangan disuruh menempel
])
def test_masalah_dijelaskan_di_halaman(web, ai, error, hint):
    def broken(url):
        raise error

    ai.setattr(editor, "fetch_article", broken)
    page = send(web, "", url=URL)
    assert str(error) in page and ("bisa menempel isi beritanya" in page) is hint


@pytest.mark.parametrize("url", ["javascript:alert(1)", "https://[contoh.id"])
def test_tautan_yang_salah_ketik_dijelaskan(web, ai, url):
    page = send(web, "", url=url, article=ARTICLE)
    assert "Tautannya salah ketik" in page and not note_ids(page)


def test_kabar_tetap_di_antrean_kalau_bukti_csv_tidak_bisa_diisi(web, ai):
    [note_id] = note_ids(send(web, "", url=URL))
    before, really_open = evidence_path().read_text(encoding="utf-8"), Path.open

    def locked(path, mode="r", *args, **options):  # sedang terbuka di Excel
        if mode == "a":
            raise PermissionError(13, "Permission denied")
        return really_open(path, mode, *args, **options)

    with ai.context() as patch:
        patch.setattr(Path, "open", locked)
        assert "Kalau sedang terbuka di Excel, tutup dulu." in send(web, "/simpan", note_id=note_id)
    evidence_path().write_text(before.replace(",real,", ",rael,", 1), encoding="utf-8")
    assert "Di bukti.csv baris 2" in send(web, "/simpan", note_id=note_id)
    assert "Di bukti.csv baris 2" in web.get("/berita").text
    evidence_path().write_text(before, encoding="utf-8")

    assert "Belum ada kabar" in web.get("/halte/B06788P").text
    assert note_ids(web.get("/berita").text) == [note_id]
    assert "Tersimpan" in send(web, "/simpan", note_id=note_id)
    assert len(read_evidence()) == 36


def test_kabar_yang_tidak_bisa_dibaca_lagi_tidak_ditulis(evidence):
    before = evidence_path().read_bytes()
    with pytest.raises(EvidenceError, match="tidak bisa disimpan, karena judul masih kosong"):
        add_evidence(read_evidence()[0] | {"judul": ""})
    assert evidence_path().read_bytes() == before


def test_situs_lain_tidak_bisa_memakai_api_key(web, ai):
    for address in ("", "/cari", "/harian", "/simpan", "/buang"):
        for site in ({}, {"sec-fetch-site": "cross-site"}):
            data = {"url": URL, "nyala": "true", "note_id": "1"}
            assert web.post(f"/berita{address}", data=data, headers=site).status_code == 403


def test_tanpa_api_key_hanya_ada_petunjuk(web, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    page = web.get("/berita").text
    assert "API key OpenAI belum diisi" in page and "<form class=\"reader\"" not in page
    assert "Kabar dari berita" not in web.get("/").text
