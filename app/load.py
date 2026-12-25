"""Tahap 1: memuat satu ZIP data rute (format GTFS) ke PostgreSQL."""

import csv
import hashlib
import io
import zipfile
from collections.abc import Iterable, Iterator
from datetime import date
from pathlib import Path

import psycopg


def load_feed(conn: psycopg.Connection, path: Path) -> int:
    """Muat satu ZIP dan kembalikan version_id. ZIP yang sudah pernah dimuat dilewati."""
    loaded = conn.execute(
        "SELECT version_id FROM feed_versions WHERE sha256 = %s", [sha256(path)]
    ).fetchone()
    if loaded:
        return loaded[0]

    # Satu transaksi: kalau ada file yang gagal, tidak ada data setengah jadi.
    with conn.transaction(), zipfile.ZipFile(path) as feed:
        version_id = conn.execute(
            """INSERT INTO feed_versions (feed_date, file_name, sha256)
               VALUES (%s, %s, %s) RETURNING version_id""",
            [date.fromisoformat(path.stem), path.name, sha256(path)],
        ).fetchone()[0]

        _copy(conn, "routes (version_id, route_id, long_name, category, color, text_color)", (
            (version_id, r["route_id"], r["route_long_name"], r["route_desc"],
             r["route_color"].upper(), r["route_text_color"].upper())
            for r in _rows(feed, "routes.txt")
        ))
        _copy(conn, "stops (version_id, stop_id, stop_name, lat, lon, location_type, parent_station)", (
            (version_id, s["stop_id"], s["stop_name"], s["stop_lat"], s["stop_lon"],
             s["location_type"] or 0, s["parent_station"] or None)
            for s in _rows(feed, "stops.txt")
        ))
        _copy(conn, "trips (version_id, trip_id, route_id, service_id, direction_id, label)", (
            (version_id, t["trip_id"], t["route_id"], t["service_id"],
             t["direction_id"] or None, t["trip_short_name"] or None)
            for t in _rows(feed, "trips.txt")
        ))
        _copy(conn, "stop_times (version_id, trip_id, stop_sequence, stop_id, arrival_sec)", (
            (version_id, st["trip_id"], st["stop_sequence"], st["stop_id"],
             to_seconds(st["arrival_time"]))
            for st in _rows(feed, "stop_times.txt")
        ))
        _copy(conn, "frequencies (version_id, trip_id, start_sec, end_sec, headway_sec)", (
            (version_id, f["trip_id"], to_seconds(f["start_time"]),
             to_seconds(f["end_time"]), f["headway_secs"])
            for f in _rows(feed, "frequencies.txt")
        ))
        prices = {f["fare_id"]: int(float(f["price"])) for f in _rows(feed, "fare_attributes.txt")}
        _copy(conn, "route_fares (version_id, route_id, fare_id, price)", (
            (version_id, f["route_id"], f["fare_id"], prices[f["fare_id"]])
            for f in _rows(feed, "fare_rules.txt")
        ))
    return version_id


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def to_seconds(clock: str) -> int:
    """'05:02:10' menjadi 18130. GTFS boleh menulis jam lewat 24:00, jadi bukan tipe time."""
    hours, minutes, seconds = map(int, clock.split(":"))
    return hours * 3600 + minutes * 60 + seconds


def _rows(feed: zipfile.ZipFile, name: str) -> Iterator[dict[str, str]]:
    # utf-8-sig membuang BOM yang ada di sebagian file
    with feed.open(name) as raw:
        yield from csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig", newline=""))


def _copy(conn: psycopg.Connection, target: str, rows: Iterable[tuple]) -> None:
    with conn.cursor() as cur, cur.copy(f"COPY {target} FROM STDIN") as copy:
        for row in rows:
            copy.write_row(row)
