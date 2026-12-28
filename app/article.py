"""Tahap 5 dan 8: membuka halaman berita, lalu mengambil teks dan tanggalnya."""

import re
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import parse_qsl, quote, urlencode, urljoin, urlsplit, urlunsplit
from urllib.request import Request, urlopen
from urllib.robotparser import RobotFileParser

from bs4 import BeautifulSoup

AGENT = "KabarRute/1.0"
READERS = (AGENT, "ChatGPT-User")  # isinya dikirim ke OpenAI, jadi larangan untuk ChatGPT ikut berlaku
# Larangan selain Disallow: kalimat di bawah berita ANTARA, kalimat di robots.txt Kompas, dan tanda
# ai-input=no yang dipakai Cloudflare
FORBIDDEN = re.compile(
    r"dilarang.{0,80}(crawling|scraping|data mining)|(data mine|scrape).{0,80}prohibited"
    r"|ai-input\s*=\s*no", re.IGNORECASE | re.DOTALL)
DATE = re.compile(r"\d{4}[-/]\d\d[-/]\d\d")
MAX_PAGES = 5  # sambungan berita yang ikut dibuka


class ReadError(Exception):
    """Pesannya ditulis untuk ditampilkan di halaman web."""

    can_paste = False


class NotAllowed(ReadError):
    def __init__(self):
        super().__init__("Situs ini melarang isinya dibaca AI. Cari berita yang sama di situs lain.")


class Unreachable(ReadError):
    """Program tidak bisa membuka halamannya. Kalau orang bisa, isinya masih bisa ditempel sendiri."""

    can_paste = True


@dataclass
class Article:
    """Satu berita. Tanggalnya kosong kalau tidak ketemu, atau kalau isinya ditempel sendiri."""

    text: str
    published: date | None = None
    updated: date | None = None


def fetch_article(url: str) -> Article:
    if urlsplit(url).scheme not in ("http", "https"):
        raise ReadError("Tautannya harus diawali http:// atau https://.")
    if not may_read(url):
        raise NotAllowed
    first = open_page(url)
    if FORBIDDEN.search(first.get_text(" ")):
        raise NotAllowed
    pages = [first, *map(open_page, other_pages(first, url))]
    dates = find_date(first, "publish"), find_date(first, "modif")
    return Article("\n".join(map(page_text, pages)), *dates)


def open_page(url: str) -> BeautifulSoup:
    try:
        return BeautifulSoup(download(url), "html.parser")
    except HTTPError as error:
        raise Unreachable(f"Situs beritanya menolak dibuka (kode {error.code}).") from error
    except (OSError, HTTPException, ValueError) as error:
        raise Unreachable("Tautannya tidak bisa dibuka.") from error


def page_text(soup: BeautifulSoup) -> str:
    for tag in soup(["script", "style", "noscript", "nav", "footer", "form"]):
        tag.decompose()
    return soup.get_text("\n", strip=True)


def other_pages(soup: BeautifulSoup, url: str) -> list[str]:
    """Sambungan berita yang dibagi beberapa halaman, misalnya .../judul/2 atau .../judul?page=all."""
    start = re.escape(url.partition("?")[0].rstrip("/"))
    found = sorted(link for link in {urljoin(url, tag["href"]) for tag in soup("a", href=True)}
                   if re.fullmatch(rf"{start}(/|/?\?(show)?page=)(\d\d?|all)", link))
    whole = [link for link in found if link.endswith("all")]
    return [link for link in (whole or found)[:MAX_PAGES] if may_read(link)]


def download(url: str) -> bytes:
    with urlopen(Request(url, headers={"User-Agent": AGENT}), timeout=20) as page:
        return page.read(5_000_000)


def find_date(soup: BeautifulSoup, word: str) -> date | None:
    """Tanggal di keterangan halaman yang namanya memuat kata ini, misalnya article:published_time."""
    written = [
        tag.get("content", "") for tag in soup("meta")
        if word in (tag.get("property") or tag.get("name") or tag.get("itemprop") or "").lower()
    ]
    for script in soup("script", type="application/ld+json"):
        written += re.findall(rf'"date{word}\w*"\s*:\s*"([^"]+)', script.get_text(), re.IGNORECASE)
    for text in written:
        if found := DATE.match(text.strip()):
            try:
                return date.fromisoformat(found[0].replace("/", "-"))
            except ValueError:  # misalnya 0000-00-00
                continue
    return None


def may_read(url: str) -> bool:
    """Apakah situs ini mengizinkan halamannya dibaca program dan AI? Aturannya ada di robots.txt."""
    parts = urlsplit(url)
    rules = robots(f"{parts.scheme}://{parts.netloc}/robots.txt")
    return all(rules.can_fetch(reader, url) for reader in READERS)


@lru_cache(maxsize=100)
def robots(url: str) -> RobotFileParser:
    rules = RobotFileParser()
    try:
        text = download(url).decode("utf-8", "ignore")
        rules.parse(text.splitlines())
        rules.disallow_all = bool(FORBIDDEN.search(text))
    except HTTPError as error:
        rules.disallow_all = error.code in (401, 403)
        rules.allow_all = not rules.disallow_all
    except (OSError, HTTPException, ValueError):
        rules.allow_all = True  # situsnya sedang bermasalah, nanti ketahuan saat beritanya dibuka
    return rules


def clean_url(url: str) -> str:
    """Tautan tanpa penanda pelacak, supaya satu berita tidak dianggap dua."""
    parts = urlsplit(url.strip())
    path = quote(parts.path, safe="/%:@!$&'()*+,;=~")
    query = [(key, value) for key, value in parse_qsl(parts.query) if not key.startswith("utm_")]
    return urlunsplit(parts._replace(path=path, query=urlencode(query), fragment=""))
