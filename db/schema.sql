-- Kabar Rute: skema database (PostgreSQL)
-- Tabel 1 sampai 7 menyimpan isi GTFS per versi. Tabel 8 sampai 10 menyimpan hasil kerja sistem.
-- Di bagian akhir ada view place_news, yang dibaca halaman web.
-- Nama kolom input mengikuti GTFS supaya gampang dicocokkan dengan file aslinya.
-- shapes.txt sengaja tidak dimuat: 77% ukuran data, tetapi hanya untuk menggambar garis di peta.
-- Diuji di PostgreSQL 16 dengan 10 versi feed Transjakarta, 14 Maret sampai 21 November 2026.

-- Kalau file ini berubah, app/prepare.py menjalankannya lagi di dalam satu transaksi. Tabel lamanya
-- boleh dibuang, karena semua isinya bisa dimuat ulang dari ZIP-nya.
DROP TABLE IF EXISTS changes, events, route_fares, frequencies, stop_times, trips, stops, routes,
                     feed_versions CASCADE;
DROP TABLE IF EXISTS route_places; -- terpisah, karena dulunya view yang ikut terbuang oleh baris di atas

-- 1. Satu baris per ZIP. Feed ini tidak punya feed_info.txt dan calendar.txt-nya berlaku 2004-2027,
--    jadi "kapan berubah" hanya bisa diketahui dari tanggal versi ini.
CREATE TABLE feed_versions (
    version_id  serial PRIMARY KEY,
    feed_date   date        NOT NULL UNIQUE,
    code        text        NOT NULL UNIQUE,          -- lihat app/feeds.py, contoh: 202611210041
    loaded_at   timestamptz NOT NULL DEFAULT now()
);

-- 2. routes.txt
CREATE TABLE routes (
    version_id  int  NOT NULL REFERENCES feed_versions ON DELETE CASCADE,
    route_id    text NOT NULL,                        -- contoh: 10D, 7F, JAK.79
    long_name   text NOT NULL,                        -- contoh: Tanjung Priok - PGC
    category    text NOT NULL,                        -- dari route_desc: BRT, Mikrotrans, dst.
    color       char(6) NOT NULL,                     -- warna bulatan rute, contoh: D62126
    text_color  char(6) NOT NULL,
    PRIMARY KEY (version_id, route_id)
);

-- 3. stops.txt
CREATE TABLE stops (
    version_id      int  NOT NULL REFERENCES feed_versions ON DELETE CASCADE,
    stop_id         text NOT NULL,
    stop_name       text NOT NULL,
    lat             double precision NOT NULL,
    lon             double precision NOT NULL,
    location_type   smallint NOT NULL,                -- 1 = halte, 0 = peron atau bus stop
    parent_station  text,                             -- isi NULL kalau kosong di file
    -- peron digabung ke haltenya: G00025 menjadi H00251P (Tosari)
    place_id        text GENERATED ALWAYS AS (COALESCE(parent_station, stop_id)) STORED,
    PRIMARY KEY (version_id, stop_id)
);
CREATE INDEX ON stops (version_id, place_id);

-- 4. trips.txt. Di feed ini satu trip adalah satu pola perjalanan, bukan satu keberangkatan bus.
CREATE TABLE trips (
    version_id    int  NOT NULL,
    trip_id       text NOT NULL,
    route_id      text NOT NULL,
    service_id    text NOT NULL,                      -- SH = setiap hari, HK = Senin-Jumat, dst.
    direction_id  smallint,
    label         text,                               -- contoh: Kampung Rambutan - Kampung Melayu via Tol Hek
    PRIMARY KEY (version_id, trip_id),
    FOREIGN KEY (version_id, route_id) REFERENCES routes ON DELETE CASCADE
);

-- 5. stop_times.txt. Waktu disimpan sebagai detik karena GTFS boleh menulis jam lewat 24:00.
CREATE TABLE stop_times (
    version_id     int  NOT NULL,
    trip_id        text NOT NULL,
    stop_sequence  int  NOT NULL,
    stop_id        text NOT NULL,
    arrival_sec    int  NOT NULL,
    PRIMARY KEY (version_id, trip_id, stop_sequence),
    FOREIGN KEY (version_id, trip_id) REFERENCES trips ON DELETE CASCADE,
    FOREIGN KEY (version_id, stop_id) REFERENCES stops ON DELETE CASCADE
);
CREATE INDEX ON stop_times (version_id, stop_id);

-- 6. frequencies.txt: seberapa sering bus datang
CREATE TABLE frequencies (
    version_id   int  NOT NULL,
    trip_id      text NOT NULL,
    start_sec    int  NOT NULL,
    end_sec      int  NOT NULL,
    headway_sec  int  NOT NULL CHECK (headway_sec > 0),
    PRIMARY KEY (version_id, trip_id, start_sec),
    FOREIGN KEY (version_id, trip_id) REFERENCES trips ON DELETE CASCADE
);

-- 7. fare_rules.txt digabung dengan fare_attributes.txt
CREATE TABLE route_fares (
    version_id  int  NOT NULL,
    route_id    text NOT NULL,
    fare_id     text NOT NULL,
    price       int  NOT NULL,                        -- rupiah
    PRIMARY KEY (version_id, route_id, fare_id),
    FOREIGN KEY (version_id, route_id) REFERENCES routes ON DELETE CASCADE
);

-- 8. Rute apa saja yang lewat di tiap halte, dirangkum dari tabel 3 sampai 5. Disimpan sebagai tabel,
--    karena menghitungnya lagi untuk semua versi butuh sekitar 0,3 detik.
CREATE TABLE route_places (
    version_id  int  NOT NULL REFERENCES feed_versions ON DELETE CASCADE,
    route_id    text NOT NULL,
    place_id    text NOT NULL,
    PRIMARY KEY (version_id, route_id, place_id)
);
CREATE INDEX ON route_places (place_id, version_id);

-- 9. Satu kejadian = satu baris di data/bukti.csv, yaitu perubahan yang sudah dicek ke sumber luar.
--    Satu kejadian bisa menjelaskan banyak baris di tabel changes.
CREATE TABLE events (
    event_id        bigserial PRIMARY KEY,
    title           text NOT NULL,                    -- contoh: Rute 10D dihapus
    verdict         text NOT NULL DEFAULT 'unreviewed' CHECK (verdict IN (
                        'unreviewed',
                        'real',                       -- contoh: 10D ditutup 1 Juli 2026
                        'seasonal',                   -- contoh: 10C hanya jalan saat libur panjang
                        'late_data',                  -- contoh: 7Q berubah Agustus 2025, datanya baru menyusul
                        'name_only',                  -- contoh: Puri Beta 2 ditulis Puri Beta
                        'data_fix')),
    effective_date  date,                             -- tanggal kejadian, bukan tanggal data
    impact          jsonb,                            -- contoh: {"pengganti": "3C", "rute_pengganti": ["3C"]}
    evidence_url    text,                             -- berita atau pengumuman resmi
    -- yang tampil ke penumpang wajib punya bukti
    CHECK (verdict NOT IN ('real', 'seasonal') OR evidence_url IS NOT NULL)
);

-- 10. Hasil mentah perbandingan tiap dua versi yang berurutan (tahap 2)
CREATE TABLE changes (
    change_id     bigserial PRIMARY KEY,
    event_id      bigint REFERENCES events ON DELETE SET NULL,   -- NULL = belum ada buktinya
    from_version  int  NOT NULL REFERENCES feed_versions ON DELETE CASCADE,
    to_version    int  NOT NULL REFERENCES feed_versions ON DELETE CASCADE,
    kind          text NOT NULL CHECK (kind IN (
                      'route_added', 'route_removed', 'route_renamed',
                      'stop_added_to_route', 'stop_removed_from_route',
                      'stop_renamed', 'stop_moved',
                      'headway_changed', 'fare_changed')),
    route_id      text,
    place_id      text,
    before        jsonb,
    after         jsonb,
    CHECK (from_version <> to_version),
    CHECK (route_id IS NOT NULL OR place_id IS NOT NULL)
);
CREATE INDEX ON changes (event_id);
CREATE INDEX ON changes (to_version, route_id);
CREATE INDEX ON changes (to_version, place_id);

-- Kabar yang boleh dibaca penumpang: yang terbukti nyata dan yang terbukti musiman.
-- Halaman web hanya membaca perubahan dari view ini, jadi yang belum ada buktinya tidak mungkin tampil.
CREATE VIEW place_news AS
WITH dated AS (
    -- Perubahannya terjadi setelah tanggal seen_after, dan sudah ada di data tanggal seen_by.
    -- is_latest dihitung dari semua perubahan, juga yang belum ada buktinya. Kabar yang sudah
    -- disusul perubahan lain hanya untuk riwayat.
    SELECT c.*, f.feed_date AS seen_after, t.feed_date AS seen_by,
           t.feed_date = max(t.feed_date) OVER (
               PARTITION BY c.route_id, c.place_id, replace(c.kind, 'removed_from', 'added_to')
           ) AS is_latest
    FROM changes c
    JOIN feed_versions f ON f.version_id = c.from_version
    JOIN feed_versions t ON t.version_id = c.to_version
)
SELECT c.place_id, c.kind, c.route_id, c.before, c.after, c.from_version, c.to_version,
       c.seen_after, c.seen_by, c.is_latest,
       e.event_id, e.title, e.verdict, e.effective_date, e.impact, e.evidence_url
FROM dated c
JOIN events e USING (event_id)
WHERE e.verdict IN ('real', 'seasonal')
  AND c.kind IN ('stop_removed_from_route', 'stop_added_to_route', 'stop_renamed')
UNION ALL
-- Perubahan tarif tidak punya halte sendiri, jadi muncul di semua halte yang dilewati rutenya
SELECT rp.place_id, c.kind, c.route_id, c.before, c.after, c.from_version, c.to_version,
       c.seen_after, c.seen_by, c.is_latest,
       e.event_id, e.title, e.verdict, e.effective_date, e.impact, e.evidence_url
FROM dated c
JOIN events e USING (event_id)
JOIN route_places rp ON rp.version_id = c.to_version AND rp.route_id = c.route_id
WHERE e.verdict IN ('real', 'seasonal')
  AND c.kind = 'fare_changed';
