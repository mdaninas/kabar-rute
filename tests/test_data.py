"""Tahap 1 sampai 3.

Angka acuannya dihitung terpisah, langsung dari kedua ZIP dan bukti.csv, tanpa kode di folder app.
Kalau ada yang tidak cocok, cari sebabnya di kode. Jangan mengubah angkanya.
"""

import pytest


@pytest.mark.parametrize("table, march, november", [
    ("routes", 253, 241),
    ("stops", 8993, 8149),
    ("trips", 680, 694),
    ("stop_times", 24951, 25715),
    ("frequencies", 686, 747),
    ("route_fares", 244, 238),
])
def test_isi_kedua_zip_masuk_semua(database, table, march, november):
    counts = database.execute(
        f"""SELECT count(*) FROM {table} JOIN feed_versions USING (version_id)
            GROUP BY feed_date ORDER BY feed_date"""
    ).fetchall()
    assert counts == [(march,), (november,)]


def test_jumlah_perubahan_per_jenis(database):
    counts = database.execute("SELECT kind, count(*) FROM changes GROUP BY kind").fetchall()
    assert dict(counts) == {
        "route_removed": 17,
        "route_added": 5,
        "route_renamed": 7,
        "stop_removed_from_route": 585,
        "stop_added_to_route": 399,
        "stop_renamed": 28,
        "fare_changed": 1,
    }


def test_tiap_bukti_menempel_ke_perubahan(database):
    total, unused = database.execute(
        """SELECT count(*),
                  count(*) FILTER (WHERE NOT EXISTS (
                      SELECT FROM changes c WHERE c.event_id = e.event_id))
           FROM events e"""
    ).fetchone()
    assert (total, unused) == (35, 0)


def test_yang_boleh_tampil(database):
    counts = database.execute(
        "SELECT verdict, kind, count(*) FROM place_news GROUP BY verdict, kind"
    ).fetchall()
    assert {(verdict, kind): count for verdict, kind, count in counts} == {
        ("real", "stop_removed_from_route"): 204,
        ("real", "stop_added_to_route"): 106,
        ("real", "stop_renamed"): 1,
        ("real", "fare_changed"): 24,
        ("seasonal", "stop_removed_from_route"): 10,
    }
    places = database.execute("SELECT count(DISTINCT place_id) FROM place_news").fetchone()[0]
    assert places == 301


@pytest.mark.parametrize("route, places", [
    ("1Q", {"B08291P"}),  # beritanya cuma menyebut Jln. Cendrawasih 2
    ("8E", {"B08291P"}),
    ("JAK.113", set()),  # buktinya soal nama, bukan soal jalur
])
def test_bukti_tidak_dipakai_di_luar_isinya(database, route, places):
    shown = database.execute("SELECT place_id FROM place_news WHERE route_id = %s", [route])
    assert {place_id for (place_id,) in shown} == places
