# Kabar Rute

Isi asal dan tujuanmu, lalu lihat rute Transjakarta yang hilang, yang baru, dan cara ke sana sekarang. Contohnya dari Blok M ke Tanah Abang:

> **1N tidak melayani perjalanan ini lagi**
> Rute 1N ditutup sejak 1 Juli 2026.
>
> **Cara ke sana sekarang**
> Naik 1P di Blok M Jalur 2, turun di Benhil 3. Lalu naik 9D di Benhil 3, turun di Explorer Tanah Abang.

Kalau tujuannya dikosongkan, yang dicari haltenya. Halaman tiap halte berisi rute yang hilang, yang baru, dan yang lewat sekarang.

Kabar Rute bukan aplikasi resmi Transjakarta.

## Menjalankan

1. Buka Docker Desktop dan tunggu sampai siap.
2. Klik dua kali `jalankan.bat`. Kalau sudah siap, halamannya terbuka sendiri di browser: http://localhost:8010

Yang pertama kali lebih lama, karena Docker mengunduh Python dan PostgreSQL dulu. Untuk berhenti, tekan tombol stop di baris `kabar-rute` di Docker Desktop.

Tanpa `jalankan.bat`, perintahnya `docker compose up --build`. Kalau port 8010 sudah dipakai, ganti semua angka 8010 di `compose.yaml` dan `jalankan.bat`.

### Mengaktifkan AI

AI dipakai untuk membaca berita dan mencatat perubahan rutenya. Tanpa AI, halaman untuk penumpang tetap jalan.

1. Di folder ini, buat file bernama `.env` yang isinya satu baris: `OPENAI_API_KEY=` disambung API key OpenAI-mu, tanpa spasi. Kalau memakai Notepad, pilih "All files" saat menyimpan supaya namanya tidak menjadi `.env.txt`.
2. Klik dua kali `jalankan.bat` lagi.
3. Buka http://localhost:8010/berita

File `.env` tidak ikut ke GitHub. Jangan kirim isinya ke siapa pun.

### Tes

```
docker compose run --rm web python -m pytest
```

## Cara kerja

| Tahap | File | Yang dikerjakan | Hasil |
|---|---|---|---|
| 1 | `app/load.py` | Memasukkan dua versi data rute ke PostgreSQL | Data 14 Maret dan 21 November 2026 |
| 2 | `app/compare.py` | Mencari semua bedanya | 1.042 perubahan |
| 3 | `app/evidence.py` | Mencocokkannya dengan bukti di `data/bukti.csv` | 309 halte punya kabar per 25 Desember 2026 |
| 4 | `app/web.py`, `app/news.py` | Menampilkan kabarnya di halaman web | |
| 5 | `app/reader.py` | AI membaca berita dan mencatat perubahannya | |
| | `app/checker.py` | Memeriksa catatan AI, menolak yang tidak cocok | |
| | `app/editor.py` | Halaman untuk menempel tautan dan menyimpan hasilnya | |
| 6 | `app/places.py` | Mencari halte dari nama yang diketik, juga kalau disingkat atau salah ketik | |
| | `app/network.py` | Mencari bus dari satu tempat ke tempat lain, paling banyak tiga kali pindah | |
| | `app/journey.py` | Membandingkan perjalanannya di data lama dan baru, lalu mencocokkannya dengan bukti | |

Perubahan yang belum ada buktinya tetap tersimpan di database, tetapi tidak ditampilkan. Bedanya bisa muncul karena data dirapikan, bukan karena rutenya benar-benar berubah.

### Cara cek perjalanan memilih jalur

- Halte lain dalam 300 meter ikut dihitung, atau 500 meter untuk sesama halte busway. Kalau nama haltenya beda dari yang diketik, jaraknya ditulis.
- Rute yang langsung didahulukan. Kalau tidak ada, dicari jalur dengan pindah bus. Pindah lagi hanya disarankan kalau jalurnya jauh lebih pendek.
- Pengganti yang disebut di berita ditaruh paling atas, asal tidak terlalu memutar.
- Rute yang hanya jalan pada jam atau hari tertentu diberi keterangan. Royaltrans dan Bus Wisata tidak disarankan untuk pindah bus.
- Lama perjalanan tidak ditampilkan, karena waktu tempuh di data rutenya bukan waktu yang sebenarnya.

## Menambah kabar

Buka http://localhost:8010/berita, tempel tautan beritanya, lalu tekan "Baca beritanya". AI mencatat rute, tanggal, pengganti, dan halte yang disebut. Setelah itu program memeriksa:

- kutipannya benar-benar ada di berita
- rute dan perubahannya memang ada di data
- halte yang disebut berita memang berubah di data
- tanggal, rute pengganti, dan semua angka di judul tertulis di berita
- tanggalnya di antara dua versi data

Kalau semua cocok, muncul tombol "Simpan kabar ini". Hasilnya masuk ke `data/bukti.csv`. Kalau ada satu saja yang tidak cocok, kabarnya tidak bisa disimpan dan alasannya ditampilkan.

`bukti.csv` juga bisa diisi sendiri. Pakai editor teks seperti VS Code, bukan Excel, karena Excel bisa mengubah format tanggalnya. Setelah itu klik dua kali `jalankan.bat` lagi.

| Kolom | Isi |
|---|---|
| `jenis_objek` | `rute` atau `halte` |
| `objek_id` | Kode rute seperti `1N`, atau ID halte seperti `B05774P`. ID halte terlihat di alamat halamannya |
| `tentang` | Isi beritanya: `jalur`, `nama`, atau `tarif` |
| `hanya_halte` | ID halte yang disebut di berita, dipisah spasi. Kosongkan kalau berlaku untuk seluruh rute |
| `judul` | Penjelasan singkat yang tampil di halaman |
| `verdict` | `real` dan `seasonal` tampil. `late_data`, `name_only`, dan `data_fix` tidak tampil |
| `berlaku_sejak` | Tanggal seperti `2026-07-01`. Boleh kosong |
| `pengganti` | Rute atau halte pengganti, ditulis untuk dibaca penumpang. Boleh kosong |
| `rute_pengganti` | Kode rute penggantinya, dipisah spasi. Dipakai untuk mengecek apakah penggantinya lewat di halte itu |
| `sumber_url` | Tautan berita atau pengumuman |

## Sumber data

Data rutenya milik Transjakarta dalam format GTFS, diambil dari [Mobility Database](https://mobilitydatabase.org/feeds/gtfs/mdb-1909). Izin menyebarkannya belum jelas, jadi kedua ZIP di folder `data` tidak ikut ke GitHub. Kalau proyek ini dipindah ke komputer lain, salin juga kedua ZIP itu.

Huruf di halaman web memakai [Overpass](https://github.com/RedHatOfficial/Overpass), lisensinya ada di `app/static/overpass-LICENSE.txt`.
