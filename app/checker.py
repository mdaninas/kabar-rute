"""Tahap 5, bagian 2: memeriksa catatan AI sebelum boleh disimpan.

AI bisa salah baca atau mengarang. Karena itu tiap catatan dicocokkan dengan dua hal yang tidak bisa
dikarang AI: isi beritanya, dan perubahan yang memang ada di data rute.
"""

import re
from dataclasses import dataclass, field
from datetime import date
from difflib import SequenceMatcher

from app.evidence import KINDS, link_evidence
from app.news import summaries
from app.reader import Note
from app.text import MONTHS, normalize, say_date, say_list, say_rupiah

# Kode rute, tanggal, dan harga, seperti "JAK.06", "1N", atau "Rp15 ribu"
CODES = re.compile(r"(?:Rp\s?|[A-Za-z]{1,4}[.\-]?)?\d(?:[\w.]*\w)?(?:\s+ribu\b)?")


@dataclass
class Check:
    ok: bool
    text: str


@dataclass
class Result:
    note: Note
    checks: list[Check] = field(default_factory=list)
    row: dict[str, str] | None = None  # baris bukti.csv, hanya diisi kalau semua cocok
    known: bool = False  # sudah ada di bukti.csv
    stops: list[dict] = field(default_factory=list)  # halte yang akan menampilkan kabar ini

    @property
    def passed(self) -> bool:
        return all(check.ok for check in self.checks)

    def check(self, ok, good: str, bad: str) -> None:
        self.checks.append(Check(bool(ok), good if ok else bad))


def check_note(conn, state, article: str, url: str, note: Note, evidence: list[dict]) -> Result:
    result = Result(note)
    written = normalize(article)
    quote = normalize(note.kutipan)
    result.check(len(quote.split()) >= 4 and quote in written,
                 "Kutipannya ada di berita.", "Kutipannya tidak ada di berita.")

    if note.jenis_objek == "rute":
        object_id, only = check_route(conn, state, result, article)
    else:
        object_id, only = check_place(conn, state, result), []

    check_date(state, result, article)
    check_replacement(conn, state, result, article)
    # Semua angka dan kode rute yang akan dibaca penumpang harus berasal dari beritanya
    invented = [code for code in CODES.findall(f"{note.judul} {note.pengganti or ''}")
                if not is_written(code, article)]
    if invented:
        result.check(False, "", f"{say_list(invented)} di judul atau pengganti tidak ada di berita.")

    if object_id and result.passed:
        result.row = {
            "jenis_objek": note.jenis_objek,
            "objek_id": object_id,
            "tentang": note.tentang,
            "hanya_halte": " ".join(only),
            "judul": note.judul.strip().rstrip("."),
            "verdict": "seasonal" if note.musiman else "real",
            "berlaku_sejak": note.berlaku_sejak or "",
            "pengganti": (note.pengganti or "").strip().rstrip("."),
            "rute_pengganti": " ".join(find_route(conn, state, c) for c in note.rute_pengganti),
            "sumber_url": url,
        }
        result.known = any(covers(row, result.row) for row in evidence)
        result.stops = preview(conn, state, evidence, result.row)
    return result


def check_route(conn, state, result: Result, article: str) -> tuple[str | None, list[str]]:
    """Kode rute yang cocok di data, dan halte yang disebut di berita kalau tidak seluruh rute."""
    note = result.note
    route_id = find_route(conn, state, note.objek)
    result.check(route_id, f"Rute {route_id} ada di data.", f"Rute {note.objek} tidak ada di data.")
    if not route_id:
        return None, []

    changes = find_changes(conn, state, "route_id", route_id, note.tentang)
    result.check(changes, f"Di data, {note.tentang} rute {route_id} memang berubah.",
                 f"Di data, {note.tentang} rute {route_id} tidak berubah.")
    if note.tentang == "tarif" and changes:
        price = say_rupiah(changes[0].after)
        result.check(is_written(price, article), f"Tarif barunya di data, {price}, tertulis di berita.",
                     f"Tarif barunya di data, {price}, tidak tertulis di berita.")
    kinds = {change.kind for change in changes}
    if note.tentang != "jalur" or not changes or kinds & {"route_removed", "route_added"}:
        return route_id, []

    # Rutenya masih ada dan hanya sebagian haltenya berubah, jadi beritanya harus menyebut yang mana.
    # Tanpa ini, satu berita bisa dianggap membuktikan perubahan lain yang tidak ada hubungannya.
    changed = {change.place_id: state.names[change.place_id] for change in changes}
    only, missing = set(), []
    for name in note.halte_disebut:
        found = [place_id for place_id, known in changed.items() if same_stop(name, known)]
        only.update(found)
        if not found:
            missing.append(name)
    result.check(only, f"{len(only)} dari {len(changed)} halte yang berubah di data disebut di berita.",
                 "Beritanya tidak menyebut halte mana yang berubah, "
                 "atau haltenya tidak cocok dengan data.")
    if only and missing:
        few = len(missing) <= len(note.halte_disebut) / 2
        result.check(few, f"Tidak dipakai karena tidak berubah di data: {say_list(missing)}.",
                     "Sebagian besar halte yang dicatat AI tidak berubah di data. "
                     "Mungkin AI mencatat semua halte di rute ini.")
    return route_id, sorted(only)


def check_place(conn, state, result: Result) -> str | None:
    note = result.note
    changes = conn.execute(
        """SELECT DISTINCT place_id, before, after FROM changes
           WHERE from_version = %s AND to_version = %s AND place_id IS NOT NULL
             AND kind = ANY(%s)""",
        [state.old.version_id, state.new.version_id, KINDS[note.tentang]],
    ).fetchall()
    found = {
        change.place_id for change in changes
        if normalize(note.objek).removeprefix("halte ") in {
            normalize(name).removeprefix("halte ")
            for name in (state.names.get(change.place_id), change.before, change.after) if name
        }
    }
    result.check(len(found) == 1, f"Di data, {note.objek} memang berubah.",
                 f"{note.objek} cocok dengan {len(found)} halte yang berubah, jadi belum pasti yang mana."
                 if found else f"Di data, tidak ada perubahan di halte {note.objek}.")
    return found.pop() if len(found) == 1 else None


def check_date(state, result: Result, article: str) -> None:
    text = result.note.berlaku_sejak
    if not text:
        return
    try:
        day = date.fromisoformat(text)
    except ValueError:
        result.check(False, "", f"Tanggal {text} tidak terbaca.")
        return
    month = MONTHS[day.month - 1]
    pattern = rf"\b0?{day.day}(\s+({month}|{month[:3]})\b|/0?{day.month}\b)"
    result.check(re.search(pattern, article, re.IGNORECASE),
                 f"Tanggal {say_date(day)} tertulis di berita.",
                 f"Tanggal {say_date(day)} tidak tertulis di berita.")
    if not state.old.feed_date < day <= state.new.feed_date:
        result.check(False, "", f"Tanggal {say_date(day)} di luar rentang data "
                                f"({say_date(state.old.feed_date)} sampai {say_date(state.new.feed_date)}).")


def check_replacement(conn, state, result: Result, article: str) -> None:
    codes = result.note.rute_pengganti
    if not codes:
        return
    wrong = [code for code in codes
             if not find_route(conn, state, code, active=True) or not is_written(code, article)]
    result.check(not wrong, f"Rute pengganti {say_list(codes)} ada di berita dan di data.",
                 f"Rute pengganti {say_list(wrong)} tidak ada di berita atau di data.")


def find_route(conn, state, code: str, active: bool = False) -> str | None:
    """Kode rute seperti tertulis di data. 'jak 6' menjadi 'JAK.06'."""
    versions = [state.new.version_id] if active else [state.old.version_id, state.new.version_id]
    rows = conn.execute("SELECT DISTINCT route_id FROM routes WHERE version_id = ANY(%s)", [versions])
    return next((row.route_id for row in rows if code_parts(row.route_id) == code_parts(code)), None)


def code_parts(code: str) -> list[str]:
    return [part.lstrip("0") or "0" for part in re.findall(r"[A-Z]+|\d+", code.upper())]


def is_written(code: str, article: str) -> bool:
    """Apakah kode atau angka ini tertulis di berita? 'JAK.06' juga cocok dengan 'JAK 6'."""
    pattern = r"[\s.\-]*".join(f"0*{part}" for part in code_parts(whole_numbers(code)))
    return bool(re.search(rf"(?<![a-z0-9]){pattern}(?![a-z0-9])", whole_numbers(article),
                          re.IGNORECASE))


def whole_numbers(text: str) -> str:
    """'15.000' dan '15 ribu' menjadi '15000', supaya tidak dianggap sama dengan '15.500'."""
    text = re.sub(r"(?<=\d)\s+ribu\b", ".000", text, flags=re.IGNORECASE)
    return re.sub(r"(?<=\d)\.(?=\d{3}\b)", "", text)


def find_changes(conn, state, column: str, object_id: str, about: str) -> list:
    return conn.execute(
        f"""SELECT kind, place_id, after FROM changes
            WHERE from_version = %s AND to_version = %s AND {column} = %s AND kind = ANY(%s)""",
        [state.old.version_id, state.new.version_id, object_id, KINDS[about]],
    ).fetchall()


def same_stop(a: str, b: str) -> bool:
    """Nama halte di berita sering beda ejaan sedikit, atau tidak menyebut sisi seberangnya."""
    a, b = (re.sub(r"^(halte |bus stop |seberang )+", "", normalize(name)) for name in (a, b))
    numbers = [re.findall(r"\b(?:\d+|[ivx]+)\b", name) for name in (a, b)]
    # "Jln. Mini II" dan "Jln. Mini III" mirip sekali, padahal beda halte
    return numbers[0] == numbers[1] and SequenceMatcher(None, a, b).ratio() >= 0.88


def covers(known: dict, row: dict) -> bool:
    """Apakah bukti yang sudah ada sudah mencakup baris ini?"""
    if any(known[key] != row[key] for key in ("jenis_objek", "objek_id", "tentang")):
        return False
    return not known["hanya_halte"] or (
        bool(row["hanya_halte"])
        and set(row["hanya_halte"].split()) <= set(known["hanya_halte"].split())
    )


def preview(conn, state, evidence: list[dict], row: dict) -> list[dict]:
    """Halte yang akan menampilkan kabar ini. Dicoba di database, lalu dibatalkan lagi."""
    pair = [state.old.version_id, state.new.version_id]
    with conn.transaction(force_rollback=True):
        link_evidence(conn, [*evidence, row], *pair)
        places = conn.execute(
            """SELECT DISTINCT place_id FROM place_news
               WHERE from_version = %s AND to_version = %s AND title = %s AND evidence_url = %s""",
            [*pair, row["judul"], row["sumber_url"]],
        ).fetchall()
        stops = summaries(conn, state, [place.place_id for place in places])
    return sorted(stops, key=lambda stop: stop["name"])
