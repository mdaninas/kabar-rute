"""Tahap 1 sampai 3, dengan dua versi data. Yang memakai sepuluh versi ada di test_history.py.

Angka acuannya dihitung terpisah, langsung dari kedua ZIP dan bukti.csv, tanpa kode di folder app.
Kalau ada yang tidak cocok, cari sebabnya di kode. Jangan mengubah angkanya.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.db import get_setting, set_setting
from app.evidence import EvidenceError, evidence_path, read_evidence
from app.prepare import create_tables


@pytest.mark.parametrize("table, march, november", [
    ("routes", 253, 241),
    ("stops", 8993, 8149),
    ("trips", 680, 694),
    ("stop_times", 24951, 25715),
    ("frequencies", 686, 747),
    ("route_fares", 244, 238),
])
def test_isi_kedua_zip_masuk_semua(two_feeds, table, march, november):
    counts = two_feeds.execute(
        f"""SELECT count(*) FROM {table} JOIN feed_versions USING (version_id)
            GROUP BY feed_date ORDER BY feed_date"""
    ).fetchall()
    assert counts == [(march,), (november,)]


def test_jumlah_perubahan_per_jenis(two_feeds):
    counts = two_feeds.execute("SELECT kind, count(*) FROM changes GROUP BY kind").fetchall()
    assert dict(counts) == {
        "route_removed": 17,
        "route_added": 5,
        "route_renamed": 7,
        "stop_removed_from_route": 585,
        "stop_added_to_route": 399,
        "stop_renamed": 28,
        "fare_changed": 1,
    }


def test_tiap_bukti_menempel_ke_perubahan(two_feeds):
    total, unused = two_feeds.execute(
        """SELECT count(*),
                  count(*) FILTER (WHERE NOT EXISTS (
                      SELECT FROM changes c WHERE c.event_id = e.event_id))
           FROM events e"""
    ).fetchone()
    assert (total, unused) == (35, 0)


def test_yang_boleh_tampil(two_feeds):
    counts = two_feeds.execute(
        "SELECT verdict, kind, count(*) FROM place_news GROUP BY verdict, kind"
    ).fetchall()
    assert {(verdict, kind): count for verdict, kind, count in counts} == {
        ("real", "stop_removed_from_route"): 204,
        ("real", "stop_added_to_route"): 106,
        ("real", "stop_renamed"): 1,
        ("real", "fare_changed"): 24,
        ("seasonal", "stop_removed_from_route"): 10,
    }
    places = two_feeds.execute("SELECT count(DISTINCT place_id) FROM place_news").fetchone()[0]
    assert places == 301


@pytest.mark.parametrize("route, places", [
    ("1Q", {"B08291P"}),  # beritanya cuma menyebut Jln. Cendrawasih 2
    ("8E", {"B08291P"}),
    ("JAK.113", set()),  # buktinya soal nama, bukan soal jalur
])
def test_bukti_tidak_dipakai_di_luar_isinya(two_feeds, route, places):
    shown = two_feeds.execute("SELECT place_id FROM place_news WHERE route_id = %s", [route])
    assert {place_id for (place_id,) in shown} == places


def test_antrean_kabar_tidak_hilang_kalau_skema_berubah(two_feeds):
    with two_feeds.transaction(force_rollback=True):
        set_setting(two_feeds, "search_daily", "ya")
        two_feeds.execute("COMMENT ON TABLE feed_versions IS 'isi schema.sql yang lama'")
        create_tables(two_feeds)
        assert two_feeds.execute("SELECT count(*) FROM routes").fetchone()[0] == 0  # dimuat ulang
        assert get_setting(two_feeds, "search_daily") == "ya"


@pytest.mark.parametrize("right, wrong, problem", [
    (",real,", ",rael,", "baris 2, isi verdict harus real, seasonal, late_data, name_only, atau data_fix"),
    ("halte,H", "Halte,H", "baris 2, isi jenis_objek harus rute atau halte, bukan “Halte”"),
    ("2026-05-06", "05/06/2026", "baris 2, isi berlaku_sejak harus tanggal seperti 2026-07-01"),
    ("2026-05-06", "2026-05-32", "baris 2, isi berlaku_sejak harus tanggal seperti 2026-07-01"),
    ("Manggarai tutup", "Manggarai, tutup", "baris 2, jumlah kolomnya tidak pas"),
    ("H00126P", "", "baris 2, objek_id masih kosong"),
    ("https://", "javascript:", "baris 2, sumber_url harus tautan"),
    ("tentang", "tetnang", "tidak ada kolom tentang."),
    ("tutup sementara", "tutup s\udce9mentara", "harus disimpan dengan encoding UTF-8"),
])
def test_salah_ketik_di_bukti_csv_dijelaskan(evidence, monkeypatch, tmp_path, right, wrong, problem):
    text = evidence_path().read_text(encoding="utf-8")
    monkeypatch.setenv("EVIDENCE_PATH", str(tmp_path / "bukti.csv"))
    evidence_path().write_text(text.replace(right, wrong, 1), encoding="utf-8", errors="surrogateescape")
    with pytest.raises(EvidenceError) as error:
        read_evidence()
    assert problem in str(error.value)


def test_bukti_csv_dari_excel(evidence, monkeypatch, tmp_path):
    text = evidence_path().read_text(encoding="utf-8")
    before = read_evidence()
    monkeypatch.setenv("EVIDENCE_PATH", str(tmp_path / "bukti.csv"))
    evidence_path().write_text(text, encoding="utf-8-sig", newline="\r\n")
    assert read_evidence() == before

    evidence_path().write_text(text.replace(",", ";"), encoding="utf-8")
    with pytest.raises(EvidenceError, match="pastikan pemisah kolomnya koma"):
        read_evidence()


def test_aplikasi_berhenti_dengan_pesan_singkat_kalau_bukti_csv_salah(evidence, tmp_path):
    path = tmp_path / "bukti.csv"
    path.write_text(evidence_path().read_text(encoding="utf-8").replace(",real,", ",rael,", 1))
    done = subprocess.run([sys.executable, "-m", "app.prepare"], cwd=Path(__file__).parent.parent,
                          env=os.environ | {"EVIDENCE_PATH": str(path)},
                          capture_output=True, text=True, check=False)
    assert done.returncode == 1
    assert done.stderr.startswith("Berhenti: Di bukti.csv baris 2") and "Traceback" not in done.stderr


def test_bukti_yang_ada_di_repo_bisa_dibaca(monkeypatch):
    monkeypatch.delenv("EVIDENCE_PATH", raising=False)
    assert len(read_evidence()) >= 36
