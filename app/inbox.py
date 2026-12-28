"""Tahap 8, bagian 2: antrean. Kabar yang lolos pemeriksaan menunggu persetujuan pemilik aplikasi."""

from collections import defaultdict
from dataclasses import dataclass, field

from psycopg.types.json import Jsonb

from app.article import Article, ReadError
from app.checker import Result, check_note
from app.evidence import explained_by, link_evidence, read_evidence
from app.news import summaries
from app.reader import ask_ai


@dataclass
class Candidate:
    """Satu kabar di antrean."""

    note_id: int
    url: str
    result: Result
    others: list[str] = field(default_factory=list)  # berita lain tentang perubahan yang sama
    shown: dict[str, list] = field(default_factory=dict)  # yang akan dibaca penumpang


def read_news(state, url: str, article: Article) -> list[Result]:
    """AI mencatat isi beritanya, program memeriksa, lalu semuanya dicatat di database."""
    notes = ask_ai(article)
    with state.pool.connection() as conn:
        results = [check_note(conn, state, article, url, note) for note in notes]
        remember(conn, url, results,
                 None if results else ReadError("AI tidak menemukan perubahan rute di berita ini."))
    return results


def remember(conn, url: str, results: list[Result] = (), problem: ReadError | None = None) -> None:
    """Catat hasil baca satu berita. Kalau dibaca ulang, hasil yang lama diganti."""
    with conn.transaction():
        conn.execute(
            """INSERT INTO articles (url, problem, can_paste) VALUES (%s, %s, %s)
               ON CONFLICT (url) DO UPDATE SET problem = excluded.problem,
                   can_paste = excluded.can_paste, read_at = now()""",
            [url, problem and str(problem), bool(problem and problem.can_paste)],
        )
        conn.execute("DELETE FROM notes WHERE url = %s AND status IN ('waiting', 'rejected')", [url])
        for result in results:
            conn.execute("INSERT INTO notes (url, result, status) VALUES (%s, %s, %s)",
                         [url, Jsonb(result.model_dump()), "waiting" if result.passed else "rejected"])


def already_read(conn, url: str) -> bool:
    return conn.execute("SELECT url FROM articles WHERE url = %s", [url]).fetchone() is not None


def waiting(conn, state) -> list[Candidate]:
    """Kabar yang menunggu disetujui, mulai dari yang paling baru dibaca."""
    found = {}
    for note in conn.execute(
        "SELECT note_id, url, result FROM notes WHERE status = 'waiting' ORDER BY note_id DESC"
    ).fetchall():
        candidate = Candidate(note.note_id, note.url, Result.model_validate(note.result))
        # Yang sudah dijelaskan kabar lain tidak perlu disetujui lagi
        changes = frozenset(change.change_id for change in explained_by(conn, candidate.result.row)
                            if not change.event_id)
        if changes in found:
            found[changes].others.append(note.url)
        elif changes:
            found[changes] = candidate

    candidates = list(found.values())
    with conn.transaction(force_rollback=True):  # dicoba dulu, lalu dibatalkan lagi
        link_evidence(conn, read_evidence() + [candidate.result.row for candidate in candidates])
        for candidate in candidates:
            candidate.shown = shown_to_riders(conn, state, candidate.result.row)
    state.waiting = len(candidates)
    return candidates


def shown_to_riders(conn, state, row: dict[str, str]) -> dict[str, list[tuple[str, str]]]:
    """Tulisan yang muncul karena baris bukti ini, dan ID serta nama halte yang menampilkannya."""
    title, url = row["judul"], row["sumber_url"]
    places = conn.execute(
        "SELECT DISTINCT place_id FROM place_news WHERE title = %s AND evidence_url = %s",
        [title, url],
    ).fetchall()
    shown = defaultdict(list)
    for stop in sorted(summaries(conn, state, [place.place_id for place in places]),
                       key=lambda stop: stop["name"]):
        for item in stop["news"]:
            if item.source_url == url and (item.reason or item.headline).startswith(title):
                shown[item.headline].append((stop["place_id"], stop["name"]))
    return shown


def failed(conn, limit: int = 20) -> list[tuple[str, str, str, bool]]:
    """Berita terakhir yang tidak jadi kabar: tautan, judul, alasan, dan bisa ditempel atau tidak."""
    rows = conn.execute(
        """SELECT url, problem, can_paste, NULL::jsonb AS result, read_at FROM articles
           WHERE problem IS NOT NULL
           UNION ALL
           SELECT url, NULL, false, result, read_at FROM notes JOIN articles USING (url)
           WHERE status = 'rejected'
           ORDER BY read_at DESC LIMIT %s""",
        [limit],
    ).fetchall()
    return [
        (row.url, "", row.problem, row.can_paste) if row.problem else
        (row.url, row.result["note"]["judul"],
         " ".join(check["text"] for check in row.result["checks"] if not check["ok"]), False)
        for row in rows
    ]


def close(conn, note_id: int, status: str) -> Result | None:
    """Keluarkan satu kabar dari antrean. None kalau sudah tidak ada di antrean."""
    note = conn.execute(
        "UPDATE notes SET status = %s WHERE note_id = %s AND status = 'waiting' RETURNING result",
        [status, note_id],
    ).fetchone()
    return note and Result.model_validate(note.result)
