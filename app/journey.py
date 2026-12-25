"""Tahap 6: cek perjalanan. Masih bisakah naik bus yang sama dari satu tempat ke tempat lain?

Perjalanannya dicari di data lama dan di data baru. Rute yang dulu dipakai lalu dicocokkan dengan
kabar yang ada buktinya. Kalau bedanya tidak punya bukti, bedanya tidak disebut.
"""

from collections import defaultdict
from dataclasses import dataclass, field, replace
from itertools import pairwise, product
from math import inf

from app.network import CHANGING, Network, Ride, find_path
from app.news import News, news_rows, to_news
from app.places import NEAR, Area, Places, rounded
from app.text import normalize, route_order, say_list

GONE, ADDED = "stop_removed_from_route", "stop_added_to_route"


@dataclass
class Leg:
    """Naik bus satu kali. Kalau ada beberapa rute, semuanya bisa dipakai."""

    board: str
    alight: str
    rides: list[Ride]
    walk: int = 0  # meter jalan kaki dari tempat turun sebelumnya


@dataclass
class Option:
    """Satu cara ke tujuan dengan pindah bus."""

    legs: list[Leg]
    changes: list[str]  # nama tempat pindahnya
    advised: bool  # pengganti yang disebut di beritanya


@dataclass
class Plan:
    direct: list[Leg] = field(default_factory=list)  # pilihan tanpa pindah
    changing: list[Option] = field(default_factory=list)  # pilihan dengan pindah

    def __bool__(self) -> bool:
        return bool(self.direct or self.changing)


@dataclass
class Journey:
    start: Area
    end: Area
    news: list[News] = field(default_factory=list)
    plan: Plan = field(default_factory=Plan)
    close: bool = False  # sedekat ini tidak perlu naik bus


def pick_areas(state, starts: list[Area], ends: list[Area]) -> tuple[Area, Area]:
    """Kalau namanya cocok dengan beberapa tempat, pilih pasangan yang dihubungkan satu rute."""
    starts, ends = (areas[:1] if areas[0].certain else areas[:4] for areas in (starts, ends))
    pairs = sorted(product(range(len(starts)), range(len(ends))), key=sum)
    for i, j in pairs if len(pairs) > 1 else ():
        walks = starts[i].walks, ends[j].walks
        if state.now.rides(*walks) or state.before.rides(*walks):
            return starts[i], ends[j]
    return starts[0], ends[0]


def check_journey(conn, state, start: Area, end: Area) -> Journey:
    places = state.places
    if places.distance(start.place_id, end.place_id) <= NEAR:
        return Journey(start, end, close=True)
    start, end = split(places, start, end), split(places, end, start)

    before = make_plan(state.before, places, start, end)
    lost = [(row, linked) for row, linked in used_rows(conn, state, before, start, end, state.now)
            if row.kind == GONE]
    # Pengganti yang disebut di berita hanya perlu untuk rute yang benar-benar tidak bisa dipakai
    advice = [row.impact for row, linked in lost if not linked]
    plan = make_plan(state.now, places, start, end, advice)
    plan.direct = best_choices(plan.direct)
    found = [(row, linked) for row, linked in used_rows(conn, state, plan, start, end, state.before)
             if row.kind != GONE]
    return Journey(start, end, journey_news(places, plan, lost, found), plan)


def split(places: Places, area: Area, other: Area) -> Area:
    """Kalau dua tempat berdekatan, tiap halte hanya ikut tempat yang lebih dekat."""
    return replace(area, walks={
        place: walk for place, walk in area.walks.items()
        if places.distance(place, area.place_id) < places.distance(place, other.place_id)
    })


def make_plan(network: Network, places: Places, start: Area, end: Area, advice=()) -> Plan:
    rides = sorted(network.rides(start.walks, end.walks).values(), key=lambda ride: ride.cost)
    # Rute yang memutar terlalu jauh tidak akan dipakai orang
    rides = [ride for ride in rides if ride.cost <= 3 * rides[0].cost + CHANGING]
    stops = defaultdict(list)
    for ride in rides:
        stops[ride.board, ride.alight].append(ride)
    plan = Plan([Leg(board, alight, by_code(rides)) for (board, alight), rides in stops.items()])
    if any(ride.limits is None for ride in rides):
        return plan

    # Tidak ada yang bisa langsung setiap saat, jadi cari yang pindah bus
    walks = start.walks, end.walks, places.nearby
    best = find_path(network.usual, *walks) or find_path(network.suggested, *walks)
    if advised := advised_path(network, places, walks, advice, best):
        plan.changing.append(make_option(network, places, *advised))
    if best:
        option = make_option(network, places, best[1])
        if not any(same_routes(option, other) for other in plan.changing):
            plan.changing.append(option)
    return plan


def advised_path(network: Network, places: Places, walks: tuple, advice, best) -> tuple | None:
    """Jalur memakai pengganti yang disebut di berita, asal masuk akal untuk perjalanan ini."""
    for impact in advice:
        codes, text = set(impact["rute_pengganti"]), normalize(impact["pengganti"] or "")
        easy = {place_id for name, place_id in places.index if f" {name} " in f" {text} "}
        path = find_path([trip for trip in network.trips if trip.route_id in codes], *walks, easy)
        if path and (not best or path[0] <= 1.5 * best[0]):
            return path[1], codes
    return None


def make_option(network: Network, places: Places, stops: list[tuple], advised=()) -> Option:
    legs = [make_leg(network, board, alight, advised) for board, alight in stops]
    for earlier, leg in pairwise(legs):
        leg.walk = rounded(places.distance(earlier.alight, leg.board))
    return Option(legs, [places.names[leg.alight] for leg in legs[:-1]], bool(advised))


def make_leg(network: Network, board: str, alight: str, advised: set[str]) -> Leg:
    """Semua rute yang bisa dipakai di antara dua halte ini."""
    rides = list(network.rides({board: 0}, {alight: 0}).values())
    shortest = min(ride.cost for ride in rides)
    rides = [ride for ride in rides if ride.cost <= 1.3 * shortest + 120]
    handy = [ride for ride in rides if ride.limits is None or ride.route_id in advised]
    return Leg(board, alight, by_code(handy or rides))


def best_choices(legs: list[Leg]) -> list[Leg]:
    """Cukup tiga pilihan. Rute yang jamnya terbatas hanya perlu kalau jauh lebih dekat."""
    usual = min((ride.cost for leg in legs for ride in leg.rides if ride.limits is None),
                default=inf)
    for leg in legs:
        leg.rides = [ride for ride in leg.rides if ride.limits is None or ride.cost < 0.7 * usual]
    return [leg for leg in legs if leg.rides][:3]


def summary(places: Places, plan: Plan) -> str:
    """Pilihan pertama dalam satu kalimat: 'naik 1P di Blok M Jalur 2, lalu 9D di Benhil 3'."""
    legs = plan.direct[:1] or plan.changing[0].legs
    return "naik " + ", lalu ".join(
        f"{say_list([ride.route_id for ride in leg.rides], 'atau')} di {places.names[leg.board]}"
        for leg in legs)


def by_code(rides: list[Ride]) -> list[Ride]:
    return sorted(rides, key=lambda ride: route_order(ride.route_id))


def same_routes(option: Option, other: Option) -> bool:
    """Dua pilihan dianggap sama kalau rutenya sama, walaupun tempat pindahnya beda."""
    return len(option.legs) == len(other.legs) and all(
        {ride.route_id for ride in a.rides} & {ride.route_id for ride in b.rides}
        for a, b in zip(option.legs, other.legs)
    )


def used_rows(conn, state, plan: Plan, start: Area, end: Area, other: Network) -> list[tuple]:
    """Kabar tentang rute dan halte yang dipakai di rencana ini.

    Tiap kabar disertai keterangan: apakah di versi data yang lain, rutenya juga menghubungkan
    bagian perjalanan yang sama.
    """
    nearby = state.places.nearby
    steps = [(leg, start.walks, end.walks) for leg in plan.direct]
    for option in plan.changing:
        first, last = option.legs[0], option.legs[-1]
        steps += [(leg, start.walks if leg is first else nearby[leg.board],
                   end.walks if leg is last else nearby[leg.alight]) for leg in option.legs]
    linked = {}
    for leg, origin, goal in steps:
        others = other.rides(origin, goal)
        for place in (leg.board, leg.alight):
            linked[None, place] = True  # kabar tentang haltenya sendiri, seperti ganti nama
            for ride in leg.rides:
                key = ride.route_id, place
                linked[key] = linked.get(key, False) or ride.route_id in others
    rows = news_rows(conn, state, list({place for _, place in linked}))
    return [(row, linked[row.route_id, row.place_id]) for row in rows
            if (row.route_id, row.place_id) in linked]


def journey_news(places: Places, plan: Plan, lost: list[tuple], found: list[tuple]) -> list[News]:
    """Kabar untuk perjalanan ini. Yang hilang lebih dulu, lalu yang paling baru."""
    moved = {row.route_id for row, _ in lost}
    groups = defaultdict(list)
    for row, linked in lost + found:
        # "Sekarang berhenti di halte sementara" tidak perlu kalau sudah ada kabar halte lamanya tutup
        if not (row.kind == ADDED and linked and row.route_id in moved):
            groups[row.event_id, row.kind, linked].append(row)

    result = []
    for (_, kind, linked), rows in groups.items():
        news = to_news(list({row.route_id: row for row in rows}.values()), set())
        news.replacement_stops_here = True  # kalimat itu hanya untuk halaman halte
        codes = say_list([route.route_id for route in news.routes])
        stops = say_list(list(dict.fromkeys(places.names[row.place_id] for row in rows)))
        if kind == "stop_renamed":
            news.headline, news.reason = news.reason, None
        elif news.reason and kind == GONE:
            news.headline = (f"{codes} tidak berhenti di {stops} lagi" if linked
                             else f"{codes} tidak melayani perjalanan ini lagi")
        elif news.reason and kind == ADDED:
            news.headline = (f"{codes} sekarang berhenti di {stops}" if linked
                             else f"{codes} sekarang melayani perjalanan ini")
        if plan:
            news.replacement = None  # jalur penggantinya sudah ditunjukkan
        result.append(news)
    return result
