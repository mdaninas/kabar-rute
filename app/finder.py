"""Tahap 8, bagian 1: mencari sendiri berita untuk perubahan yang belum ada buktinya.

Tiap rute hanya dicari sekali, kecuali kalau berubah lagi di data yang lebih baru.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from itertools import groupby
from threading import Event, Lock, Thread

import psycopg

from app.article import ReadError, fetch_article
from app.checker import Result, is_written
from app.db import get_setting, set_setting
from app.evidence import KINDS, explained_by
from app.inbox import already_read, read_news, remember, waiting
from app.news import ADDED, GONE
from app.reader import AIError, search_news
from app.text import route_order, say_between, say_list

PER_RUN = 10  # rute yang dicari sekali jalan
CENTS = 3  # perkiraan biaya paling banyak untuk satu rute, dalam sen dolar
EVERY = timedelta(days=1)


@dataclass
class Target:
    """Satu rute yang berubah di data, tetapi belum diketahui kenapa."""

    route_id: str
    changes: list

    @property
    def question(self) -> str:
        """Yang ditanyakan ke AI. Waktu dan nama haltenya membantu AI memilih berita yang benar."""
        lines = [f"Rute {self.route_id} ({self.changes[0].long_name}). Yang berubah di data rutenya:"]
        for when, rows in groupby(self.changes, key=lambda row: (row.seen_after, row.seen_by)):
            rows = list(rows)
            kinds = {row.kind for row in rows}
            if "route_added" in kinds:
                what = ["rutenya baru ada"]
            elif "route_removed" in kinds:
                what = ["rutenya tidak ada lagi"]
            else:
                what = [f"{label} {say_some([row.stop_name for row in rows if row.kind == kind])}"
                        for kind, label in ((GONE, "tidak lewat lagi di"), (ADDED, "mulai lewat di"))
                        if kind in kinds]
            lines.append(f"- {say_between(*when)}: {', dan '.join(what)}")
        return "\n".join(lines).replace("\u00a0", " ")


def say_some(names: list[str]) -> str:
    """Tiga nama pertama saja, supaya pertanyaannya tidak kepanjangan."""
    if len(names) > 3:
        names = [*names[:3], f"{len(names) - 3} halte lain"]
    return say_list(names)


def targets(conn) -> list[Target]:
    """Rute yang masih perlu dicari beritanya. Yang paling banyak haltenya berubah lebih dulu.

    Bus antar-jemput paling belakang, karena beritanya jarang menyebut kode rutenya.
    """
    # Yang sudah ada kabarnya di antrean tidak perlu dicari
    notes = conn.execute("SELECT result FROM notes WHERE status = 'waiting'").fetchall()
    covered = [change.change_id for note in notes
               for change in explained_by(conn, Result.model_validate(note.result).row)]
    rows = conn.execute(
        """SELECT c.route_id, c.kind, c.place_id, r.long_name, r.category, s.stop_name,
                  f.feed_date AS seen_after, t.feed_date AS seen_by
           FROM changes c
           JOIN feed_versions f ON f.version_id = c.from_version
           JOIN feed_versions t ON t.version_id = c.to_version
           JOIN routes r ON r.route_id = c.route_id
            AND r.version_id = CASE WHEN c.kind IN ('route_removed', 'stop_removed_from_route')
                                    THEN c.from_version ELSE c.to_version END
           LEFT JOIN stops s ON s.stop_id = c.place_id AND s.version_id = r.version_id
           LEFT JOIN searches ON searches.route_id = c.route_id
           WHERE c.event_id IS NULL AND c.kind = ANY(%s) AND c.change_id <> ALL(%s)
             AND (searches.seen_by IS NULL OR t.feed_date > searches.seen_by)
           ORDER BY t.feed_date DESC, s.stop_name""",
        [KINDS["jalur"], covered],
    ).fetchall()
    routes = defaultdict(list)
    for row in rows:
        routes[row.route_id].append(row)
    return sorted(
        (Target(route_id, changes) for route_id, changes in routes.items()),
        key=lambda target: (target.changes[0].category == "Shuttle",
                            -len({row.place_id for row in target.changes}),
                            route_order(target.route_id)),
    )


class Finder:
    """Mencari di belakang layar, supaya halamannya tidak perlu ditunggu."""

    def __init__(self, state):
        self.state = state
        self.busy = Lock()
        self.stopping = Event()
        self.progress: str | None = None  # yang sedang dikerjakan, untuk ditampilkan
        self.problem: str | None = None  # kenapa pencarian terakhir berhenti

    def start(self) -> None:
        """Mulai mencari sekarang. Kalau sedang mencari, tidak terjadi apa-apa."""
        if self.busy.acquire(blocking=False):
            self.progress = "Menyiapkan pencarian"
            Thread(target=self.run, daemon=True).start()

    def every_day(self) -> None:
        """Mencari sekali sehari selama aplikasinya menyala, kalau pencarian hariannya dinyalakan."""
        while not self.stopping.wait(60):
            try:
                with self.state.pool.connection() as conn:
                    due = get_setting(conn, "search_daily") and is_due(conn)
            except psycopg.Error:  # databasenya sedang tidak bisa dihubungi, coba lagi nanti
                continue
            if due:
                self.start()

    def run(self) -> None:
        """Dijalankan lewat start(), supaya tidak ada dua pencarian sekaligus."""
        self.problem = None
        try:
            with self.state.pool.connection() as conn:
                set_setting(conn, "last_search", datetime.now(UTC).isoformat())
            for number in range(1, PER_RUN + 1):
                with self.state.pool.connection() as conn:
                    left = targets(conn)
                if not left or self.stopping.is_set():
                    break
                self.progress = f"Mencari berita rute {left[0].route_id}, {number} dari {PER_RUN}"
                self.search(left[0])
        except ReadError as error:
            self.problem = str(error)
        finally:
            self.progress = None
            self.busy.release()

    def search(self, target: Target) -> None:
        """Cari dan baca berita untuk satu rute, lalu tandai rutenya sudah dicari."""
        for url in search_news(target.question):
            with self.state.pool.connection() as conn:
                if already_read(conn, url):
                    continue
            try:
                article = fetch_article(url)
                if is_written(target.route_id, article.text):  # kalau tidak, percuma dibaca AI
                    read_news(self.state, url, article)
            except AIError:
                raise
            except ReadError as error:
                with self.state.pool.connection() as conn:
                    remember(conn, url, problem=error)
        with self.state.pool.connection() as conn:
            conn.execute(
                """INSERT INTO searches (route_id, seen_by) VALUES (%s, %s) ON CONFLICT (route_id)
                   DO UPDATE SET seen_by = excluded.seen_by, searched_at = now()""",
                [target.route_id, target.changes[0].seen_by],
            )
            waiting(conn, self.state)


def is_due(conn) -> bool:
    last = get_setting(conn, "last_search")
    return not last or datetime.now(UTC) - datetime.fromisoformat(last) >= EVERY
