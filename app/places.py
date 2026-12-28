"""Mencari tempat yang dimaksud penumpang: dari nama yang diketik menjadi halte di data."""

from collections import defaultdict
from dataclasses import dataclass
from difflib import get_close_matches
from math import cos, hypot, radians

from app.text import normalize

NEAR = 300  # meter. Halte lain sedekat ini masih wajar dicapai dengan jalan kaki.
STATIONS = 500  # meter. Sama, tetapi untuk dua halte busway, karena jaraknya lebih jarang.
SAME = 500  # meter. Halte dengan nama mirip sedekat ini dianggap satu tempat.
WALKING = 1.2  # meter per detik
OTHER_NAME = 600  # detik. Halte yang namanya tidak cocok hanya dipakai kalau memang jauh lebih dekat.

# Seberapa cocok nama haltenya dengan yang diketik: dipilih sendiri, sama persis, diawali kata yang
# sama, memuat kata yang sama, atau cuma memuat sebagian hurufnya
CHOSEN, EXACT, STARTS, CONTAINS, LOOSE = range(5)

# Kata yang sering ditambahkan orang, padahal di nama haltenya belum tentu ada
GENERIC = {"halte", "stasiun", "terminal"}

DEGREE = 111_320  # meter per derajat lintang
JAKARTA = cos(radians(6.2))  # derajat bujur sedikit lebih pendek, dan di Jakarta hampir sama semua


@dataclass
class Area:
    """Satu tempat menurut penumpang: halte yang namanya cocok, ditambah halte di sekitarnya."""

    place_id: str
    name: str
    match: int  # salah satu dari CHOSEN sampai LOOSE
    is_station: bool
    walks: dict[str, float]  # detik jalan kaki ke tiap halte di tempat ini

    @property
    def certain(self) -> bool:
        """Halte bus kecil kadang bernama sama dengan daerahnya, jadi nama yang sama belum pasti."""
        return self.match == CHOSEN or self.match == EXACT and self.is_station

    def meters(self, place_id: str) -> int:
        """Jarak ke halte sekitar yang namanya beda. 0 kalau namanya cocok atau dekat sekali."""
        return rounded((self.walks[place_id] - OTHER_NAME) * WALKING)


class Places:
    """Semua halte yang bisa dicari."""

    def __init__(self, rows: list):
        self.names = {row.place_id: row.name for row in rows}
        self.route_counts = {row.place_id: row.route_count for row in rows}
        self.stations = {row.place_id for row in rows if row.is_station}  # halte busway
        self.index = [(normalize(row.name), row.place_id) for row in rows]
        self.points = {row.place_id: (row.lon * DEGREE * JAKARTA, row.lat * DEGREE) for row in rows}
        self.nearby = self._measure()

    def search(self, text: str) -> list[str]:
        """Halte yang namanya memuat semua kata yang diketik. Yang paling mirip di urutan pertama."""
        return self._find(text)[1]

    def _find(self, text: str) -> tuple[str, list[str]]:
        """Kata kunci yang dipakai, lalu halte yang cocok."""
        query = normalize(text)
        found = self._matching(query)
        if not found:  # orang bisa mengetik "Stasiun Tanah Abang", di data cuma "Tanah Abang"
            query = " ".join(word for word in query.split() if word not in GENERIC)
            found = self._matching(query)
        return query, found

    def _matching(self, query: str) -> list[str]:
        found = [
            (name != query, not name.startswith(query), query not in name, name, place_id)
            for name, place_id in self.index
            if query and all(contains(name, word) for word in query.split())
        ]
        if not found and len(query) > 3:  # "pulogadung" di data ditulis "Pulo Gadung"
            joined = query.replace(" ", "")
            found = [(name, place_id) for name, place_id in self.index
                     if joined in name.replace(" ", "")]
        return [place_id for *_, place_id in sorted(found)]

    def similar(self, text: str) -> list[tuple[str, str]]:
        """Nama dan ID halte yang ejaannya mirip, untuk nama yang salah ketik."""
        places = {name: place_id for name, place_id in reversed(self.index)}
        found = [places[name] for name in get_close_matches(normalize(text), places, 5, 0.7)]
        return [(self.names[place_id], place_id) for place_id in found]

    def distance(self, a: str, b: str) -> float:
        (ax, ay), (bx, by) = self.points[a], self.points[b]
        return hypot(ax - bx, ay - by)

    def _measure(self) -> dict[str, dict[str, float]]:
        """Detik jalan kaki dari tiap halte ke halte di sekitarnya, termasuk ke halte itu sendiri."""
        # Peta kotak-kotak, supaya tidak perlu mengukur jarak semua halte ke semua halte
        grid = defaultdict(list)
        for place_id, (x, y) in self.points.items():
            grid[x // STATIONS, y // STATIONS].append(place_id)
        return {
            place_id: {
                other: meters / WALKING
                for i in (-1, 0, 1) for j in (-1, 0, 1)
                for other in grid.get((x // STATIONS + i, y // STATIONS + j), ())
                if (meters := self.distance(place_id, other))
                <= (STATIONS if {place_id, other} <= self.stations else NEAR)
            }
            for place_id, (x, y) in self.points.items()
        }

    def areas(self, text: str, chosen: str | None = None) -> list[Area]:
        """Tempat yang cocok dengan nama yang diketik. Yang paling mungkin di urutan pertama."""
        query, found = self._find(text)
        if normalize(self.names.get(chosen, "")) != normalize(text):
            chosen = None  # namanya sudah diganti di kotak isian

        def match(place_id: str) -> int:
            name = normalize(self.names[place_id])
            if name == query:
                return CHOSEN if place_id == chosen else EXACT
            if name.startswith(f"{query} "):
                return STARTS
            return CONTAINS if f" {query} " in f" {name} " else LOOSE

        left = sorted(found, key=lambda place_id: (
            match(place_id), place_id not in self.stations, -self.route_counts[place_id]))
        groups = []
        while left:
            groups.append([other for other in left if self.distance(left[0], other) <= SAME])
            left = [other for other in left if other not in groups[-1]]
        groups.sort(key=lambda group: (
            match(group[0]), self.stations.isdisjoint(group),
            -max(self.route_counts[place_id] for place_id in group)))

        return [
            Area(center, self.names[center], match(center), center in self.stations,
                 {other: walk + OTHER_NAME for other, walk in self.nearby[center].items()}
                 | {other: self.distance(center, other) / WALKING for other in (center, *others)})
            for center, *others in groups
        ]


def load_places(conn, versions: list[int]) -> Places:
    """Halte yang dilayani di versi data ini, ditambah halte lain yang punya riwayat.

    Halte yang sudah tidak dilayani memakai nama terakhirnya.
    """
    return Places(conn.execute(
        """SELECT s.place_id, s.stop_name AS name, s.lat, s.lon, s.location_type = 1 AS is_station,
                  last.route_count
           FROM (SELECT place_id FROM route_places WHERE version_id = ANY(%s)
                 UNION SELECT place_id FROM place_news) AS wanted
           CROSS JOIN LATERAL (
               SELECT version_id, count(*) AS route_count
               FROM route_places r JOIN feed_versions USING (version_id)
               WHERE r.place_id = wanted.place_id
               GROUP BY version_id, feed_date ORDER BY feed_date DESC LIMIT 1
           ) AS last
           JOIN stops s ON s.version_id = last.version_id AND s.stop_id = wanted.place_id
           ORDER BY s.place_id""",
        [versions],
    ).fetchall())


def rounded(meters: float) -> int:
    """Dibulatkan ke 50 meter, karena jaraknya diukur lurus dan jalan aslinya bisa berbelok."""
    return max(0, round(meters / 50) * 50)


def contains(name: str, word: str) -> bool:
    """Kata pendek harus di awal kata, supaya "blok m" tidak menemukan "simpang blok a"."""
    return word in name if len(word) > 2 else f" {word}" in f" {name}"
