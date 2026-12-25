"""Tahap 2: mencari apa saja yang berbeda antara dua versi data."""

import psycopg

# Tiap kueri menghasilkan (route_id, place_id, before, after).
DIFFERENCES = {
    "route_removed": """
        SELECT route_id, NULL, NULL, NULL FROM routes WHERE version_id = %(old)s
        EXCEPT
        SELECT route_id, NULL, NULL, NULL FROM routes WHERE version_id = %(new)s""",
    "route_added": """
        SELECT route_id, NULL, NULL, NULL FROM routes WHERE version_id = %(new)s
        EXCEPT
        SELECT route_id, NULL, NULL, NULL FROM routes WHERE version_id = %(old)s""",
    "route_renamed": """
        SELECT route_id, NULL, to_jsonb(o.long_name), to_jsonb(n.long_name)
        FROM routes o JOIN routes n USING (route_id)
        WHERE o.version_id = %(old)s AND n.version_id = %(new)s
          AND o.long_name <> n.long_name""",
    "stop_removed_from_route": """
        SELECT route_id, place_id, NULL, NULL FROM route_places WHERE version_id = %(old)s
        EXCEPT
        SELECT route_id, place_id, NULL, NULL FROM route_places WHERE version_id = %(new)s""",
    "stop_added_to_route": """
        SELECT route_id, place_id, NULL, NULL FROM route_places WHERE version_id = %(new)s
        EXCEPT
        SELECT route_id, place_id, NULL, NULL FROM route_places WHERE version_id = %(old)s""",
    # stop_id = place_id berarti barisnya halte atau bus stop, bukan peron di dalam halte
    "stop_renamed": """
        SELECT NULL, stop_id, to_jsonb(o.stop_name), to_jsonb(n.stop_name)
        FROM stops o JOIN stops n USING (stop_id)
        WHERE o.version_id = %(old)s AND n.version_id = %(new)s
          AND stop_id = n.place_id AND o.stop_name <> n.stop_name""",
    "fare_changed": """
        SELECT route_id, NULL, to_jsonb(o.price), to_jsonb(n.price)
        FROM route_fares o JOIN route_fares n USING (route_id)
        WHERE o.version_id = %(old)s AND n.version_id = %(new)s
          AND o.price <> n.price""",
}


def compare(conn: psycopg.Connection, old: int, new: int) -> None:
    """Isi tabel changes untuk sepasang versi. Hasil lama diganti, jadi aman diulang."""
    pair = {"old": old, "new": new}
    with conn.transaction():
        conn.execute(
            "DELETE FROM changes WHERE from_version = %(old)s AND to_version = %(new)s", pair
        )
        for kind, query in DIFFERENCES.items():
            conn.execute(
                f"""INSERT INTO changes
                        (from_version, to_version, kind, route_id, place_id, before, after)
                    SELECT %(old)s, %(new)s, %(kind)s, route_id, place_id, before::jsonb, after::jsonb
                    FROM ({query}) AS found (route_id, place_id, before, after)""",
                pair | {"kind": kind},
            )
