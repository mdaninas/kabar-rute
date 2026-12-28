"""Mengambil kabar dari database dan menyusunnya menjadi kalimat untuk penumpang."""

from dataclasses import dataclass, field
from datetime import date
from itertools import groupby
from urllib.parse import urlsplit

from app.text import route_order, say_date, say_list, say_rupiah

GONE, ADDED = "stop_removed_from_route", "stop_added_to_route"


@dataclass
class News:
    """Satu kabar, siap ditampilkan."""

    headline: str
    reason: str | None
    routes: list  # rute yang berubah, untuk bulatan di sebelah kiri
    gone: bool
    replacement: str | None
    replacement_stops_here: bool
    source_url: str
    stops: list = field(default_factory=list)  # halte yang kena, hanya di riwayat semua halte
    added: bool = False  # rutenya baru lewat, jadi warnanya hijau

    @property
    def source_name(self) -> str:
        return urlsplit(self.source_url).netloc.removeprefix("www.")


def summaries(conn, state, place_ids: list[str]) -> list[dict]:
    """Nama, rute, dan kabar tiap halte, untuk daftar halte."""
    names = state.places.names
    place_ids = [place_id for place_id in place_ids if place_id in names]
    routes = routes_at(conn, state, place_ids)
    news = news_at(conn, routes)
    return [
        {"place_id": place_id, "name": names[place_id],
         "routes": routes[place_id], "news": news[place_id]}
        for place_id in place_ids
    ]


def routes_at(conn, state, place_ids: list[str]) -> dict[str, list]:
    """Rute yang lewat di tiap halte menurut data terbaru."""
    rows = conn.execute(
        """SELECT place_id, route_id, long_name, color, text_color
           FROM route_places JOIN routes USING (version_id, route_id)
           WHERE version_id = %s AND place_id = ANY(%s)""",
        [state.new.version_id, place_ids],
    ).fetchall()
    rows.sort(key=lambda row: route_order(row.route_id))
    return {place_id: [row for row in rows if row.place_id == place_id] for place_id in place_ids}


def news_at(conn, routes: dict[str, list]) -> dict[str, list[News]]:
    """Kabar di tiap halte. Yang hilang lebih dulu, lalu yang paling baru."""
    rows = news_rows(conn, list(routes))
    return {
        place_id: news_from([row for row in rows if row.place_id == place_id], routes[place_id])
        for place_id in routes
    }


def news_from(rows: list, routes: list, **style) -> list[News]:
    """Perubahan di satu halte, digabung kalau kejadiannya sama."""
    here = {route.route_id for route in routes}
    # Tarif rute yang sudah tidak lewat sini tidak perlu disebut
    rows = [row for row in rows if row.kind != "fare_changed" or row.route_id in here]
    return [to_news(list(group), here, **style)
            for _, group in groupby(rows, key=lambda row: (row.event_id, row.kind))]


def news_rows(conn, place_ids: list[str] | None = None, history: bool = False) -> list:
    """Perubahan yang ada buktinya, satu baris untuk tiap rute di tiap halte.

    Biasanya hanya yang masih berlaku. Untuk riwayat, yang sudah berubah lagi juga diambil.
    """
    rows = conn.execute(
        """SELECT n.*, r.color, r.text_color, k.found_at,
                  EXISTS (SELECT FROM changes c
                          WHERE c.kind = 'route_added' AND c.event_id = n.event_id
                            AND c.route_id = n.route_id AND c.to_version = n.to_version
                         ) AS is_new_route
           FROM place_news n
           LEFT JOIN routes r ON r.route_id = n.route_id
            AND r.version_id = CASE n.kind WHEN 'stop_removed_from_route'
                                           THEN n.from_version ELSE n.to_version END
           LEFT JOIN known_news k ON k.place_id = n.place_id AND k.kind = n.kind
            AND k.route_id = coalesce(n.route_id, '') AND k.seen_by = n.seen_by
           WHERE (%(history)s OR n.is_latest)
             AND (%(places)s::text[] IS NULL OR n.place_id = ANY(%(places)s))""",
        {"history": history, "places": place_ids},
    ).fetchall()
    rows.sort(key=lambda row: (
        not is_gone(row),
        -(row.effective_date or date.min).toordinal(),
        row.event_id,
        route_order(row.route_id or ""),
        row.place_id,
    ))
    return rows


def to_news(rows: list, routes_here: set[str], history: bool = False, dated: bool = True) -> News:
    """Susun kalimatnya. history berarti yang diceritakan kejadiannya, bukan keadaannya sekarang."""
    first = rows[0]
    codes = say_list([row.route_id for row in rows if row.route_id])
    here = first.route_id in routes_here
    reason = first.title
    if first.effective_date and dated:
        reason += f" sejak {say_date(first.effective_date)}"

    if (first.is_new_route and here) or (first.verdict == "seasonal" and not history):
        # Judul buktinya sudah lengkap, misalnya "Rute 10C hanya jalan saat musim liburan"
        headline, reason = reason, None
    elif first.kind == GONE and first.verdict == "seasonal":
        headline = f"{codes} berhenti jalan sementara"
    elif first.kind == GONE:
        headline = f"{codes} sempat tidak lewat sini" if here else f"{codes} tidak lewat sini lagi"
    elif first.kind == ADDED:
        headline = f"{codes} mulai lewat sini" if here else f"{codes} sempat lewat sini"
    elif first.kind == "stop_renamed":
        headline = f"Dulu bernama {first.before}"
    else:
        headline = f"Tarif {codes} jadi {say_rupiah(first.after)}"

    return News(
        headline=headline,
        reason=reason,
        routes=[row for row in rows if row.route_id],
        gone=is_gone(first),
        added=is_added(first),
        replacement=first.impact["pengganti"],
        replacement_stops_here=(
            not first.impact["rute_pengganti"]
            or bool(routes_here & set(first.impact["rute_pengganti"]))
        ),
        source_url=first.evidence_url,
    )


def is_gone(row) -> bool:
    """Rute musiman tidak dihitung hilang walaupun sedang tidak ada di data."""
    return row.kind == GONE and row.verdict == "real"


def is_added(row) -> bool:
    """Rute musiman juga tidak dihitung baru waktu datanya muncul."""
    return row.kind == ADDED and row.verdict == "real"
