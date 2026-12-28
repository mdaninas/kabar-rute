"""Tahap 1: memuat satu versi data rute (format GTFS) ke PostgreSQL."""

import csv
import io
from collections.abc import Iterable, Iterator
from zipfile import ZipFile

import psycopg

from app.feeds import Feed


def load_feed(conn: psycopg.Connection, feed: Feed) -> None:
    """Muat satu versi. Yang sudah pernah dimuat dilewati."""
    if conn.execute("SELECT 1 FROM feed_versions WHERE code = %s", [feed.code]).fetchone():
        return

    with feed.open() as files:
        version_id = conn.execute(
            "INSERT INTO feed_versions (feed_date, code) VALUES (%s, %s) RETURNING version_id",
            [feed.day, feed.code],
        ).fetchone()[0]

        _copy(conn, "routes (version_id, route_id, long_name, category, color, text_color)", (
            (version_id, r["route_id"], r["route_long_name"], r["route_desc"],
             r["route_color"].upper(), r["route_text_color"].upper())
            for r in _rows(files, "routes.txt")
        ))
        _copy(conn, "stops (version_id, stop_id, stop_name, lat, lon, location_type, parent_station)", (
            (version_id, s["stop_id"], s["stop_name"], s["stop_lat"], s["stop_lon"],
             s["location_type"] or 0, s["parent_station"] or None)
            for s in _rows(files, "stops.txt")
        ))
        _copy(conn, "trips (version_id, trip_id, route_id, service_id, direction_id, label)", (
            (version_id, t["trip_id"], t["route_id"], t["service_id"],
             t["direction_id"] or None, t["trip_short_name"] or None)
            for t in _rows(files, "trips.txt")
        ))
        _copy(conn, "stop_times (version_id, trip_id, stop_sequence, stop_id, arrival_sec)", (
            (version_id, st["trip_id"], st["stop_sequence"], st["stop_id"],
             to_seconds(st["arrival_time"]))
            for st in _rows(files, "stop_times.txt")
        ))
        _copy(conn, "frequencies (version_id, trip_id, start_sec, end_sec, headway_sec)", (
            (version_id, f["trip_id"], to_seconds(f["start_time"]),
             to_seconds(f["end_time"]), f["headway_secs"])
            for f in _rows(files, "frequencies.txt")
        ))
        prices = {f["fare_id"]: int(float(f["price"])) for f in _rows(files, "fare_attributes.txt")}
        _copy(conn, "route_fares (version_id, route_id, fare_id, price)", (
            (version_id, f["route_id"], f["fare_id"], prices[f["fare_id"]])
            for f in _rows(files, "fare_rules.txt")
        ))
        # Tanpa ANALYZE, PostgreSQL salah menebak jumlah barisnya dan kueri di bawah butuh 14 detik
        conn.execute("ANALYZE trips, stops, stop_times")
        conn.execute(
            """INSERT INTO route_places
               SELECT DISTINCT version_id, route_id, place_id
               FROM stop_times
               JOIN trips USING (version_id, trip_id)
               JOIN stops USING (version_id, stop_id)
               WHERE version_id = %s""",
            [version_id],
        )


def to_seconds(clock: str) -> int:
    """'05:02:10' menjadi 18130. GTFS boleh menulis jam lewat 24:00, jadi bukan tipe time."""
    hours, minutes, seconds = map(int, clock.split(":"))
    return hours * 3600 + minutes * 60 + seconds


def _rows(files: ZipFile, name: str) -> Iterator[dict[str, str]]:
    # utf-8-sig membuang BOM yang ada di sebagian file
    with files.open(name) as raw:
        yield from csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig", newline=""))


def _copy(conn: psycopg.Connection, target: str, rows: Iterable[tuple]) -> None:
    with conn.cursor() as cur, cur.copy(f"COPY {target} FROM STDIN") as copy:
        for row in rows:
            copy.write_row(row)
