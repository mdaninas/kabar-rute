"""Tahap 5 dan 8: semua yang ditanyakan ke AI, yaitu membaca berita dan mencari berita.

Catatan AI belum boleh dipercaya. Pemeriksaannya ada di app/checker.py.
"""

import os
from typing import Literal

import openai
from pydantic import BaseModel, Field, ValidationError

from app.article import Article, ReadError, clean_url
from app.text import is_link

MODEL = "gpt-6-luna"  # bisa diganti lewat OPENAI_MODEL di file .env
MAX_CHARS = 30_000
MAX_LINKS = 5  # berita yang dibaca dari satu pencarian
MAX_SEARCHES = 2  # pencarian untuk satu pertanyaan, karena OpenAI menghitung biayanya per pencarian

INSTRUCTIONS = """\
Kamu membaca berita tentang bus Transjakarta dan mencatat perubahan rute, halte, atau tarif.

- Catat hanya yang tertulis di berita. Kalau tidak tertulis, kosongkan. Jangan menebak.
- Satu catatan untuk satu rute atau satu halte. Rute yang jadi pengganti tidak perlu dicatat sendiri,
  kecuali rute itu juga berubah.
- Jangan catat usulan, rencana tanpa kepastian, atau pengalihan beberapa hari karena acara.
- Berita kadang memuat daftar lengkap halte di suatu rute. Itu bukan daftar halte yang berubah."""


class Note(BaseModel):
    """Satu perubahan menurut AI. Penjelasan tiap kolom ikut dikirim ke AI."""

    jenis_objek: Literal["rute", "halte"]
    objek: str = Field(description="Kode rute saja, seperti 1N atau JAK.06, atau nama haltenya")
    tentang: Literal["jalur", "nama", "tarif"] = Field(
        description="jalur kalau rute atau halte dibuka, ditutup, atau halte yang dilewati berubah"
    )
    perubahan: Literal["dibuka", "ditutup", "berubah"] = Field(
        description="dibuka juga kalau beroperasi lagi, ditutup juga kalau hanya sementara"
    )
    judul: str = Field(description="Paling banyak 10 kata, seperti: Rute 1N ditutup")
    musiman: bool = Field(description="true kalau rute memang hanya jalan pada musim tertentu")
    berlaku_sejak: str | None = Field(description="Tanggal mulai berlaku, seperti 2026-07-01")
    pengganti: str | None = Field(
        description="Rute atau halte pengganti menurut berita, seperti: 1P dan 9D, pindah di Benhil 3"
    )
    rute_pengganti: list[str] = Field(description="Kode rute penggantinya saja")
    halte_disebut: list[str] = Field(
        description="Nama halte yang menurut berita ditambah atau tidak dilewati lagi. "
                    "Kosongkan kalau seluruh rute dibuka atau ditutup"
    )
    kutipan: str = Field(description="Satu kalimat dari berita yang jadi dasar, disalin persis")


class Notes(BaseModel):
    catatan: list[Note]


class Links(BaseModel):
    tautan: list[str] = Field(
        description=f"Alamat lengkap halamannya, yang paling cocok lebih dulu, paling banyak {MAX_LINKS}"
    )


SEARCH_INSTRUCTIONS = """\
Kamu mencari berita atau pengumuman resmi tentang perubahan rute bus Transjakarta.

- Cari dengan kode rutenya. Kalau tidak ketemu, cari dengan nama tempat di ujung rutenya.
- Pilih halaman yang menjelaskan perubahan itu dan terbit di sekitar waktunya.
- Dahulukan situs resmi Transjakarta dan Pemprov Jakarta, lalu pilih dari situs yang berbeda-beda.
- Jangan pilih berita pengalihan sementara karena acara, demo, atau banjir.
- Kalau tidak ada yang cocok, kosongkan. Jangan mengarang tautan."""


class AIError(ReadError):
    """Masalahnya di OpenAI, jadi berita lain juga tidak akan bisa dibaca."""


def ask_ai(article: Article) -> list[Note]:
    """Minta AI mencatat perubahan di berita."""
    published = f"Beritanya terbit {article.published}.\n\n" if article.published else ""
    return ask(Notes, instructions=INSTRUCTIONS, input=(published + article.text)[:MAX_CHARS]).catatan


def search_news(question: str) -> list[str]:
    """Minta AI mencari berita di internet. Tautannya belum tentu benar, jadi harus dibuka dulu."""
    found = ask(
        Links,
        instructions=SEARCH_INSTRUCTIONS,
        input=question,
        tools=[{"type": "web_search", "user_location": {
            "type": "approximate", "country": "ID", "city": "Jakarta", "timezone": "Asia/Jakarta"}}],
        tool_choice="required",
        max_tool_calls=MAX_SEARCHES,
    )
    links = [clean_url(link) for link in found.tautan if link.startswith("https://") and is_link(link)]
    return list(dict.fromkeys(links))[:MAX_LINKS]


def ask[T: BaseModel](answer: type[T], **request) -> T:
    """Kirim satu permintaan ke OpenAI. Bentuk jawabannya dijamin sesuai kelas yang diminta."""
    try:
        response = openai.OpenAI(timeout=180).responses.parse(
            model=os.environ.get("OPENAI_MODEL") or MODEL,
            text_format=answer,
            reasoning={"effort": "low"},
            store=False,
            **request,
        )
    except openai.AuthenticationError as error:
        raise AIError("OpenAI menolak API key-nya. Periksa lagi isinya di file .env.") from error
    except openai.RateLimitError as error:
        raise AIError("Saldo atau batas pemakaian OpenAI-mu habis. "
                      "Cek di platform.openai.com, bagian Billing.") from error
    except openai.APIConnectionError as error:
        raise AIError("OpenAI tidak bisa dihubungi. Cek koneksi internetmu.") from error
    except openai.APIStatusError as error:
        raise AIError(f"OpenAI menolak permintaannya: {error.message}") from error
    except ValidationError as error:  # jawabannya terpotong
        raise ReadError("AI tidak memberi jawaban yang bisa dipakai. Coba sekali lagi.") from error
    if response.output_parsed is None:
        raise ReadError("AI tidak memberi jawaban yang bisa dipakai. Coba sekali lagi.")
    return response.output_parsed
