"""Mengolah dan menulis teks: nama halte, kode rute, tanggal, tautan, dan daftar."""

import re
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlsplit

WIB = timezone(timedelta(hours=7))  # Jakarta tidak mengenal pergantian jam musiman

MONTHS = ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus", "September",
          "Oktober", "November", "Desember"]

# Nama halte di data banyak disingkat, sedangkan orang bisa mengetik "jalan" atau "stasiun".
ABBREVIATIONS = {
    "jl": "jalan", "jln": "jalan", "sbr": "seberang", "gg": "gang", "ps": "pasar",
    "st": "stasiun", "term": "terminal", "kel": "kelurahan", "kec": "kecamatan",
    "kb": "kebon", "kp": "kampung", "klp": "kelapa", "tj": "tanjung", "univ": "universitas",
    "monas": "monumen nasional", "gbk": "gelora bung karno",
}


def normalize(text: str) -> str:
    """'Jln. Cendrawasih 2' menjadi 'jalan cendrawasih 2'."""
    words = re.findall(r"\w+", text.lower())
    return " ".join(ABBREVIATIONS.get(word, word) for word in words)


def is_link(text: str) -> bool:
    """Apakah ini alamat halaman web? Yang lain, seperti javascript:, tidak boleh dijadikan tautan."""
    try:
        parts = urlsplit(text)
    except ValueError:  # misalnya https://[contoh.id
        return False
    return parts.scheme in ("http", "https") and bool(parts.hostname)


def route_order(code: str) -> list:
    """Urutan yang wajar: 1, 1A, 9D, 10, lalu JAK.06, JAK.48A."""
    return [(0, int(part), "") if part.isdigit() else (1, 0, part)
            for part in re.findall(r"\d+|\D+", code)]


def say_list(words: list[str], joiner: str = "dan") -> str:
    """['1', '1A', '3H'] menjadi '1, 1A, dan 3H'."""
    if len(words) < 3:
        return f" {joiner} ".join(words)
    return f"{', '.join(words[:-1])}, {joiner} {words[-1]}"


def say_date(day: date) -> str:
    # Spasi yang tidak bisa dipatahkan, supaya "26 September 2026" selalu utuh di satu baris
    return f"{day.day}\u00a0{MONTHS[day.month - 1]}\u00a0{day.year}"


def say_time(moment: datetime) -> str:
    """'25 Desember 2026 pukul 15.04', menurut jam Jakarta."""
    moment = moment.astimezone(WIB)
    return f"{say_date(moment.date())} pukul\u00a0{moment:%H.%M}"


def say_between(start: date, end: date) -> str:
    """'antara 28 Juli dan 31 Oktober 2026'."""
    first = say_date(start)
    if start.year == end.year:
        first = first.removesuffix(f"\u00a0{end.year}")
    return f"antara {first} dan {say_date(end)}"


def say_rupiah(amount: int) -> str:
    return f"Rp{amount:,}".replace(",", ".")
