"""Jaringan bus di satu versi data, disimpan di memori supaya jalurnya cepat dicari."""

from dataclasses import dataclass, field
from math import inf

from app.text import say_rupiah

# Arti kode hari di calendar.txt. Senin di bit pertama, Minggu di bit ketujuh.
DAYS = {"SH": 0b1111111, "HK": 0b0011111, "HR": 0b0111111, "HL": 0b1100000,
        "HM": 0b1000000, "HJ": 0b0010000}
DAY_NAMES = {0b0011111: "Senin sampai Jumat", 0b0111111: "Senin sampai Sabtu",
             0b1100000: "Sabtu dan Minggu", 0b1000000: "hari Minggu", 0b0010000: "hari Jumat"}
ALL_DAY = 12 * 3600  # rute yang jalan lebih singkat dari ini diberi keterangan jam
UNKNOWN_HOURS = [(0, 24 * 3600)]  # kalau di data tidak ada jamnya, jangan ditulis hanya jalan jam tertentu
CHANGING = 600  # detik. Pindah bus dihitung sama repotnya dengan naik bus 10 menit lebih lama.
MAX_RIDES = 4
NORMAL_FARE = 3500  # rupiah

# Harus pesan dulu atau khusus wisata, jadi tidak disarankan untuk pindah bus
SPECIAL = {"Royaltrans", "Bus Wisata"}


@dataclass(frozen=True, slots=True)
class BusTrip:
    route_id: str
    days: int
    hours: tuple[tuple[int, int], ...]  # detik mulai dan selesai
    stops: tuple[tuple[str, int], ...]  # place_id, lalu detik sejak bus berangkat


@dataclass
class Ride:
    """Naik satu rute tanpa pindah."""

    route: tuple  # kode, warna, dan tarif rutenya
    board: str
    alight: str
    cost: float  # detik, termasuk jalan kaki ke halte. Hanya untuk membandingkan pilihan.
    trips: list[BusTrip] = field(default_factory=list)

    @property
    def route_id(self) -> str:
        return self.route.route_id

    @property
    def limits(self) -> str | None:
        """Hari dan jamnya, kalau rutenya tidak jalan tiap hari sepanjang hari."""
        return schedule(self.trips)

    @property
    def note(self) -> str:
        """Yang perlu diketahui sebelum naik, kalau hari, jam, atau tarifnya tidak biasa."""
        notes = []
        if self.limits:
            notes.append(f"{self.route_id} hanya jalan {self.limits}.")
        if (self.route.price or 0) > NORMAL_FARE:
            notes.append(f"Tarif {self.route_id} {say_rupiah(self.route.price)}.")
        return " ".join(notes)


class Network:
    def __init__(self, conn, version_id: int):
        self.routes = {row.route_id: row for row in conn.execute(
            """SELECT route_id, category, color, text_color, min(price) AS price
               FROM routes LEFT JOIN route_fares USING (version_id, route_id)
               WHERE version_id = %s GROUP BY version_id, route_id""",
            [version_id],
        )}
        self.trips = [
            BusTrip(row.route_id, DAYS.get(row.service_id, 0),
                    tuple(map(tuple, row.hours or UNKNOWN_HOURS)),
                    tuple(zip(row.places, row.seconds, strict=True)))
            for row in conn.execute(
                """SELECT t.route_id, t.service_id,
                          array_agg(s.place_id ORDER BY st.stop_sequence) AS places,
                          array_agg(st.arrival_sec ORDER BY st.stop_sequence) AS seconds,
                          (SELECT array_agg(ARRAY[f.start_sec, f.end_sec] ORDER BY f.start_sec)
                           FROM frequencies f
                           WHERE f.version_id = t.version_id AND f.trip_id = t.trip_id) AS hours
                   FROM trips t
                   JOIN stop_times st USING (version_id, trip_id)
                   JOIN stops s USING (version_id, stop_id)
                   WHERE t.version_id = %s
                   GROUP BY t.version_id, t.trip_id
                   ORDER BY t.trip_id""",
                [version_id],
            )
        ]
        # Yang boleh disarankan untuk pindah bus, lalu yang di antaranya jalan sepanjang hari
        self.suggested = [trip for trip in self.trips
                          if self.routes[trip.route_id].category not in SPECIAL]
        self.usual = [trip for trip in self.suggested if schedule([trip]) is None]

    def rides(self, start: dict[str, float], end: dict[str, float]) -> dict[str, Ride]:
        """Semua rute yang bisa dinaiki langsung, masing-masing di halte yang paling dekat.

        start dan end berisi detik jalan kaki ke tiap halte.
        """
        found: dict[str, Ride] = {}
        for trip in self.trips:
            best, board, ready = None, None, inf
            for place, second in trip.stops:
                if board and place in end and (not best or ready + second + end[place] < best[0]):
                    best = ready + second + end[place], board, place
                if place in start and start[place] - second < ready:
                    board, ready = place, start[place] - second
            if best is None:
                continue
            cost, board, alight = best
            ride = found.setdefault(
                trip.route_id, Ride(self.routes[trip.route_id], board, alight, cost))
            if cost < ride.cost:
                ride.board, ride.alight, ride.cost = board, alight, cost
            ride.trips.append(trip)
        return found


def find_path(trips: list[BusTrip], start: dict[str, float], end: dict[str, float],
              nearby: dict[str, dict[str, float]],
              easy: set[str] = frozenset()) -> tuple[float, list[tuple[str, str]]] | None:
    """Jalur terpendek dengan pindah bus: biayanya, lalu pasangan halte naik dan turun.

    nearby berisi halte lain yang bisa dicapai dengan jalan kaki waktu pindah bus. Pindah di halte
    yang ada di easy tidak dihitung repot, dipakai kalau beritanya menyebut tempat pindah.
    """
    ready, rounds, best, limit = start, [], None, inf
    for _ in range(MAX_RIDES):
        reached = {}  # halte turun: (biaya, halte naik)
        for trip in trips:
            board, base = None, inf
            for place, second in trip.stops:
                if board and base + second < reached.get(place, (limit,))[0]:
                    reached[place] = base + second, board
                if place in ready and ready[place] - second < base:
                    board, base = place, ready[place] - second
        finish = min(((reached[place][0] + walk, place) for place, walk in end.items()
                      if place in reached), default=None)
        if finish and finish[0] < limit:
            best = finish[0], _trace(rounds, reached, finish[1])
            limit = 0.7 * finish[0]  # pindah lebih banyak hanya kalau jauh lebih pendek
        changes = {}  # halte naik berikutnya: (biaya, halte turun)
        for place, (cost, _) in reached.items():
            for other, walk in nearby[place].items():
                total = cost + walk + (0 if place in easy or other in easy else CHANGING)
                if total < changes.get(other, (limit,))[0]:
                    changes[other] = total, place
        rounds.append((reached, changes))
        ready = {place: cost for place, (cost, _) in changes.items()}
    return best


def _trace(rounds: list, reached: dict, alight: str) -> list[tuple[str, str]]:
    """Telusuri balik dari halte tujuan ke halte pertama."""
    legs = [(reached[alight][1], alight)]
    for earlier, changes in reversed(rounds):
        alight = changes[legs[0][0]][1]
        legs.insert(0, (earlier[alight][1], alight))
    return legs


def schedule(trips: list[BusTrip]) -> str | None:
    """Keterangan hari dan jam untuk rute yang tidak jalan tiap hari sepanjang hari."""
    whole = 0
    for day in range(7):
        hours = merge(hours for trip in trips if trip.days >> day & 1 for hours in trip.hours)
        if sum(end - start for start, end in hours) >= ALL_DAY:
            whole |= 1 << day
    if whole == DAYS["SH"]:
        return None
    if whole:
        return say_days(whole)
    days = 0
    for trip in trips:
        days |= trip.days
    hours = " dan ".join(f"{clock(start)} sampai {clock(end)}"
                         for start, end in merge(hours for trip in trips for hours in trip.hours))
    return f"pukul {hours}" if days == DAYS["SH"] else f"{say_days(days)} pukul {hours}"


def say_days(days: int) -> str:
    return DAY_NAMES.get(days, "hari tertentu")


def merge(hours) -> list[tuple[int, int]]:
    """Gabungkan jam yang bersambung. Jeda sampai setengah jam dianggap bersambung."""
    merged = []
    for start, end in sorted(hours):
        if merged and start <= merged[-1][1] + 1800:
            merged[-1] = merged[-1][0], max(end, merged[-1][1])
        else:
            merged.append((start, end))
    return merged


def clock(second: int) -> str:
    return f"{second // 3600:02}.{second % 3600 // 60:02}"
