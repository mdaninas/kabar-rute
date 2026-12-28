"""Tahap 1, bagian pertama: mengunduh data rute.

Transjakarta menimpa file datanya tiap kali ada yang baru. Mobility Database mengambilnya tiap hari dan
menyimpan semua versinya, jadi versi yang lama pun selalu bisa diunduh lagi.
"""

import io
from collections.abc import Collection
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zipfile import ZipFile

HOME = "https://files.mobilitydatabase.org/mdb-1909"
FOLDER = Path(__file__).resolve().parent.parent / "data"


@dataclass(frozen=True, order=True)
class Feed:
    """Satu versi data rute. Kodenya adalah waktu datanya diambil, sampai menitnya."""

    code: str  # contoh: 202611210041

    @property
    def day(self) -> date:
        return datetime.strptime(self.code[:8], "%Y%m%d").date()

    @property
    def url(self) -> str:
        return f"{HOME}/mdb-1909-{self.code}/mdb-1909-{self.code}.zip"

    @property
    def path(self) -> Path:
        return FOLDER / f"{self.day}.zip"

    def open(self) -> ZipFile:
        """Buka ZIP-nya. Yang sudah diunduh disimpan di folder data, supaya tidak diunduh dua kali."""
        if self.path.exists():
            return ZipFile(self.path)
        print(f"Mengunduh data {self.day:%d-%m-%Y}")
        with urlopen(self.url, timeout=60) as page:
            content = page.read()
        files = ZipFile(io.BytesIO(content))  # kalau isinya bukan ZIP, gagalnya di sini
        try:
            unfinished = self.path.with_suffix(".part")
            unfinished.write_bytes(content)
            unfinished.replace(self.path)
        except OSError:  # di Vercel, foldernya tidak bisa diisi
            pass
        return files


# Yang lebih baru dari ini dicari sendiri, lalu dicatat di tabel known_feeds
FEEDS = [Feed(code) for code in (
    "202603140020", "202603290053", "202605070137", "202605300000", "202606300115",
    "202607280154", "202610310101", "202611070112", "202611140049", "202611210041")]


def find_new(known: Collection[Feed]) -> Feed | None:
    """Versi yang lebih baru dari yang sudah dikenal. None kalau belum ada."""
    with urlopen(Request(f"{HOME}/latest.zip", method="HEAD"), timeout=20) as page:
        made = parsedate_to_datetime(page.headers["Last-Modified"])
    # Yang diketahui hanya waktu filenya jadi, sedangkan kodenya waktu datanya mulai diambil
    possible = [Feed(f"{made - timedelta(minutes=minutes):%Y%m%d%H%M}") for minutes in range(-1, 10)]
    if not set(possible).isdisjoint(known):
        return None
    for feed in possible:
        if exists(feed.url):
            return feed
    raise LookupError(f"Alamat versi yang dibuat {made:%d-%m-%Y %H:%M} UTC tidak ditemukan.")


def exists(url: str) -> bool:
    try:
        with urlopen(Request(url, method="HEAD"), timeout=20):
            return True
    except HTTPError as error:
        if error.code in (403, 404):  # 403 dipakai untuk alamat yang tidak ada
            return False
        raise
