"""Tahap 5, bagian 1: AI membaca satu berita dan mencatat perubahan yang disebut di dalamnya.

Catatan AI belum boleh dipercaya. Pemeriksaannya ada di app/checker.py.
"""

import os
from typing import Literal
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

import openai
from bs4 import BeautifulSoup
from pydantic import BaseModel, Field

MODEL = "gpt-6-luna"  # bisa diganti lewat OPENAI_MODEL di file .env
MAX_CHARS = 30_000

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


class ReadError(Exception):
    """Pesannya ditulis untuk ditampilkan di halaman web."""


def fetch_article(url: str) -> str:
    """Isi halaman berita sebagai teks biasa."""
    if urlsplit(url).scheme not in ("http", "https"):
        raise ReadError("Tautannya harus diawali http:// atau https://.")
    try:
        with urlopen(Request(url, headers={"User-Agent": "KabarRute/1.0"}), timeout=20) as page:
            soup = BeautifulSoup(page.read(5_000_000), "html.parser")
    except HTTPError as error:
        raise ReadError(f"Situs beritanya menolak dibuka (kode {error.code}). "
                        "Tempel isi beritanya di kotak di bawah.") from error
    except (URLError, TimeoutError, ValueError) as error:
        raise ReadError("Tautannya tidak bisa dibuka. Periksa alamatnya, "
                        "atau tempel isi beritanya di kotak di bawah.") from error
    for tag in soup(["script", "style", "noscript", "nav", "footer", "form"]):
        tag.decompose()
    return soup.get_text("\n", strip=True)


def ask_ai(article: str) -> list[Note]:
    """Minta AI mencatat perubahan di berita. Bentuk jawabannya dijamin sesuai kelas Notes."""
    try:
        response = openai.OpenAI(timeout=90).responses.parse(
            model=os.environ.get("OPENAI_MODEL") or MODEL,
            instructions=INSTRUCTIONS,
            input=article[:MAX_CHARS],
            text_format=Notes,
            reasoning={"effort": "low"},
            store=False,
        )
    except openai.AuthenticationError as error:
        raise ReadError("OpenAI menolak API key-nya. Periksa lagi isinya di file .env.") from error
    except openai.RateLimitError as error:
        raise ReadError("Saldo atau batas pemakaian OpenAI-mu habis. "
                        "Cek di platform.openai.com, bagian Billing.") from error
    except openai.APIConnectionError as error:
        raise ReadError("OpenAI tidak bisa dihubungi. Cek koneksi internetmu.") from error
    except openai.APIStatusError as error:
        raise ReadError(f"OpenAI menolak permintaannya: {error.message}") from error
    if response.output_parsed is None:
        raise ReadError("AI tidak memberi jawaban yang bisa dipakai. Coba sekali lagi.")
    return response.output_parsed.catatan
