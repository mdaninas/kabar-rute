"""Tahap 7: riwayat. Semua perubahan yang ada buktinya, disusun menurut waktunya."""

from collections import defaultdict
from dataclasses import dataclass

from app.news import ADDED, GONE, News, is_gone, news_rows, to_news
from app.text import route_order, say_between, say_date

LABELS = {GONE: "Tidak dilewati lagi", ADDED: "Baru dilewati"}


@dataclass
class Moment:
    """Satu titik di garis waktu."""

    when: str
    news: list[News]


def stop_history(conn, place_id: str, routes: list) -> list[Moment]:
    """Yang pernah berubah di satu halte."""
    here = {route.route_id for route in routes}
    return timeline(
        news_rows(conn, [place_id], history=True),
        lambda row: (row.event_id, row.kind, row.route_id in here),
        lambda rows: to_news(rows, here, history=True, dated=False),
    )


def full_history(conn, names: dict[str, str]) -> list[Moment]:
    """Yang pernah berubah di semua halte, satu kabar untuk tiap kejadian."""

    def make(rows: list) -> News:
        news = to_news(rows, set(), history=True, dated=False)
        news.headline, news.reason = rows[0].title, None
        news.routes = list({route.route_id: route for route in news.routes}.values())
        news.gone = all(map(is_gone, rows))
        news.replacement_stops_here = True  # kalimat itu hanya untuk halaman halte
        stops = defaultdict(dict)
        for row in rows:
            label = "Berlaku di" if row.verdict == "seasonal" else LABELS.get(row.kind, "Berlaku di")
            stops[label][row.place_id] = names[row.place_id]
        news.stops = [(label, sorted(found.items(), key=lambda stop: stop[1]))
                      for label, found in stops.items()]
        return news

    return timeline(news_rows(conn, history=True), lambda row: (row.title, row.evidence_url), make)


def timeline(rows: list, key, make) -> list[Moment]:
    """Kelompokkan menurut waktunya, dari yang paling baru."""
    moments = defaultdict(lambda: defaultdict(list))
    for row in sorted(rows, key=lambda row: (
        -(row.effective_date or row.seen_by).toordinal(),
        say_when(row),
        not is_gone(row),
        row.event_id,
        route_order(row.route_id or ""),
    )):
        moments[say_when(row)][key(row)].append(row)
    return [Moment(when, [make(group) for group in groups.values()])
            for when, groups in moments.items()]


def say_when(row) -> str:
    """Tanggal di beritanya. Kalau tidak disebut, dikira-kira dari tanggal datanya."""
    if row.effective_date:
        return say_date(row.effective_date)
    when = say_between(row.seen_after, row.seen_by)
    return when[0].upper() + when[1:]
