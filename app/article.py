"""Tahap 5 dan 8: membuka halaman berita, lalu mengambil teks dan tanggalnya."""

import re
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import parse_qsl, quote, urlencode, urljoin, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from urllib.robotparser import RobotFileParser

from bs4 import BeautifulSoup

from app.text import is_link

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


class NotALink(ReadError):
    def __init__(self):
        super().__init__("Tautannya salah ketik. Alamat lengkapnya harus diawali http:// atau https://.")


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


class CheckedRedirects(HTTPRedirectHandler):
    """Kalau beritanya dialihkan, alamat barunya juga harus boleh dibaca, karena bisa di situs lain."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not may_read(newurl):
            fp.close()
            raise NotAllowed
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch_article(url: str) -> Article:
    if not is_link(url):
        raise NotALink
    if not may_read(url):
        raise NotAllowed
    address, first = open_page(url)
    if FORBIDDEN.search(first.get_text(" ")):
        raise NotAllowed
    pages = [first, *(open_page(link)[1] for link in other_pages(first, address))]
    dates = find_date(first, "publish"), find_date(first, "modif")
    return Article("\n".join(map(page_text, pages)), *dates)


def open_page(url: str) -> tuple[str, BeautifulSoup]:
    """Alamat akhirnya, dan isi halamannya."""
    try:
        address, content = download(url, CheckedRedirects)
        return address, BeautifulSoup(content, "html.parser")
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


def download(url: str, *handlers) -> tuple[str, bytes]:
    with build_opener(*handlers).open(Request(url, headers={"User-Agent": AGENT}), timeout=20) as page:
        return page.url, page.read(5_000_000)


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
        _, content = download(url)
    except (OSError, HTTPException, ValueError) as error:
        if not isinstance(error, HTTPError) or error.code >= 500:  # belum tentu boleh dibaca
            raise Unreachable(
                "Situsnya tidak bisa dibuka, jadi izin membacanya belum bisa diperiksa.") from error
        rules.disallow_all = error.code in (401, 403)
        rules.allow_all = not rules.disallow_all
    else:
        text = content.decode("utf-8", "ignore")
        rules.parse(text.splitlines())
        rules.disallow_all = bool(FORBIDDEN.search(text))
    return rules


def clean_url(url: str) -> str:
    """Tautan tanpa penanda pelacak, supaya satu berita tidak dianggap dua."""
    if not is_link(url):
        raise NotALink
    parts = urlsplit(url.strip())
    path = quote(parts.path, safe="/%:@!$&'()*+,;=~")
    query = [(key, value) for key, value in parse_qsl(parts.query) if not key.startswith("utm_")]
    return urlunsplit(parts._replace(path=path, query=urlencode(query), fragment=""))
