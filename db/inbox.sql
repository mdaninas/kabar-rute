-- Kabar Rute: catatan yang harus tetap ada.
-- Berbeda dengan schema.sql, isi tabel di sini tidak bisa dimuat ulang dari ZIP. Jadi file ini tidak
-- pernah membuang tabel, dan dijalankan tiap kali aplikasinya menyala.

-- Versi data yang ditemukan sendiri, supaya bisa diunduh lagi kalau schema.sql berubah
CREATE TABLE IF NOT EXISTS known_feeds (
    code      text PRIMARY KEY,             -- lihat app/feeds.py
    found_at  timestamptz NOT NULL DEFAULT now()
);

-- Rute yang sudah dicari beritanya, supaya tidak dicari dan dibayar dua kali
CREATE TABLE IF NOT EXISTS searches (
    route_id     text PRIMARY KEY,
    seen_by      date        NOT NULL,      -- perubahan sampai versi data ini sudah ikut dicari
    searched_at  timestamptz NOT NULL DEFAULT now()
);

-- Berita yang sudah dibuka
CREATE TABLE IF NOT EXISTS articles (
    url        text PRIMARY KEY,
    problem    text,                        -- kenapa tidak ada catatannya
    can_paste  boolean     NOT NULL,        -- masih bisa dibaca kalau isinya ditempel sendiri
    read_at    timestamptz NOT NULL DEFAULT now()
);

-- Catatan AI dari berita itu
CREATE TABLE IF NOT EXISTS notes (
    note_id  bigserial PRIMARY KEY,
    url      text  NOT NULL REFERENCES articles ON DELETE CASCADE,
    result   jsonb NOT NULL,                -- isi kelas Result di app/checker.py
    status   text  NOT NULL CHECK (status IN (
                 'waiting',                 -- lolos pemeriksaan, menunggu persetujuan
                 'rejected',                -- tidak lolos pemeriksaan
                 'saved',                   -- disimpan ke bukti.csv
                 'dismissed'))              -- dibuang oleh pemilik aplikasi
);

-- Catatan satu baris, misalnya apakah pencarian beritanya jalan tiap hari
CREATE TABLE IF NOT EXISTS settings (
    name   text PRIMARY KEY,
    value  text NOT NULL
);

-- Kabar yang sudah pernah tampil di halaman web, supaya yang baru bisa dikenali
CREATE TABLE IF NOT EXISTS known_news (
    place_id  text        NOT NULL,
    kind      text        NOT NULL,
    route_id  text        NOT NULL,         -- kosong kalau yang berubah nama haltenya
    seen_by   date        NOT NULL,         -- versi data yang pertama kali memuat perubahannya
    found_at  timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (place_id, kind, route_id, seen_by)
);

-- Halte yang dipilih orang di Telegram
CREATE TABLE IF NOT EXISTS follows (
    chat_id      bigint      NOT NULL,
    place_id     text        NOT NULL,
    followed_at  timestamptz NOT NULL DEFAULT now(),
    told_at      timestamptz NOT NULL DEFAULT now(),  -- kabar yang tampil sampai waktu ini sudah dikirim
    PRIMARY KEY (chat_id, place_id)
);
