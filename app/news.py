"""Mengambil kabar dari database dan menyusunnya menjadi kalimat untuk penumpang."""

from dataclasses import dataclass
from datetime import date
from itertools import groupby
from urllib.parse import urlsplit

from app.text import route_order, say_date, say_list, say_rupiah


@dataclass
class News:
    """Satu kabar di satu halte, siap ditampilkan."""

    headline: str
    reason: str | None
    routes: list  # rute yang berubah, untuk bulatan di sebelah kiri
    gone: bool
    replacement: str | None
    replacement_stops_here: bool
    source_url: str

    @property
    def source_name(self) -> str:
        return urlsplit(self.source_url).netloc.removeprefix("www.")


def summaries(conn, state, place_ids: list[str]) -> list[dict]:
    """Nama, rute, dan kabar tiap halte, untuk daftar halte."""
    place_ids = [place_id for place_id in place_ids if place_id in state.names]
    routes = routes_at(conn, state, place_ids)
    news = news_at(conn, state, routes)
    return [
        {"place_id": place_id, "name": state.names[place_id],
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


def news_at(conn, state, routes: dict[str, list]) -> dict[str, list[News]]:
    """Kabar di tiap halte. Yang hilang lebih dulu, lalu yang paling baru."""
    rows = news_rows(conn, state, list(routes))
    return {
        place_id: [
            to_news(list(group), {route.route_id for route in routes[place_id]})
            for _, group in groupby(
                (row for row in rows if row.place_id == place_id),
                key=lambda row: (row.event_id, row.kind),
            )
        ]
        for place_id in routes
    }


def news_rows(conn, state, place_ids: list[str]) -> list:
    """Perubahan yang ada buktinya di halte-halte ini, satu baris untuk tiap rute."""
    rows = conn.execute(
        """SELECT n.*, r.color, r.text_color,
                  EXISTS (SELECT FROM changes c
                          WHERE c.event_id = n.event_id AND c.kind = 'route_added') AS is_new_route
           FROM place_news n
           LEFT JOIN routes r ON r.route_id = n.route_id
            AND r.version_id = CASE n.kind WHEN 'stop_removed_from_route'
                                           THEN n.from_version ELSE n.to_version END
           WHERE n.from_version = %s AND n.to_version = %s AND n.place_id = ANY(%s)""",
        [state.old.version_id, state.new.version_id, place_ids],
    ).fetchall()
    rows.sort(key=lambda row: (
        not is_gone(row),
        -(row.effective_date or date.min).toordinal(),
        row.event_id,
        route_order(row.route_id or ""),
    ))
    return rows


def to_news(rows: list, routes_here: set[str]) -> News:
    first = rows[0]
    codes = say_list([row.route_id for row in rows if row.route_id])
    title = first.title
    if first.effective_date:
        title += f" sejak {say_date(first.effective_date)}"

    if first.verdict == "seasonal" or first.is_new_route:
        # Judul buktinya sudah lengkap, misalnya "Rute 10C hanya jalan saat musim liburan"
        headline, reason = title, None
    elif is_gone(first):
        headline, reason = f"{codes} tidak lewat sini lagi", title
    elif first.kind == "stop_added_to_route":
        headline, reason = f"{codes} sekarang lewat sini", title
    elif first.kind == "stop_renamed":
        headline, reason = f"Dulu bernama {first.before}", title
    else:
        headline, reason = f"Tarif {codes} jadi {say_rupiah(first.after)}", title

    return News(
        headline=headline,
        reason=reason,
        routes=[row for row in rows if row.route_id],
        gone=is_gone(first),
        replacement=first.impact["pengganti"],
        replacement_stops_here=(
            not first.impact["rute_pengganti"]
            or bool(routes_here & set(first.impact["rute_pengganti"]))
        ),
        source_url=first.evidence_url,
    )


def is_gone(row) -> bool:
    """Rute musiman tidak dihitung hilang walaupun sedang tidak ada di data."""
    return row.kind == "stop_removed_from_route" and row.verdict == "real"
