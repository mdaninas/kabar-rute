# Kabar Rute

Isi asal dan tujuanmu, lalu lihat rute Transjakarta yang hilang, yang baru, dan cara ke sana sekarang. Contohnya dari Blok M ke Tanah Abang:

> **1N tidak melayani perjalanan ini lagi**
> Rute 1N ditutup sejak 1 Juli 2026.
>
> **Cara ke sana sekarang**
> Naik 1P di Blok M Jalur 2, turun di Benhil 3. Lalu naik 9D di Benhil 3, turun di Explorer Tanah Abang.

Kalau tujuannya dikosongkan, yang dicari haltenya. Halaman tiap halte berisi riwayatnya, yaitu rute yang hilang dan yang baru beserta waktunya, lalu rute yang lewat sekarang. Riwayat semua halte ada di http://localhost:8010/riwayat

Kabar Rute bukan aplikasi resmi Transjakarta.

## Menjalankan

1. Buka Docker Desktop dan tunggu sampai siap.
2. Klik dua kali `jalankan.bat`. Kalau sudah siap, halamannya terbuka sendiri di browser: http://localhost:8010

Yang pertama kali lebih lama, karena Docker mengunduh Python dan PostgreSQL dulu. Untuk berhenti, tekan tombol stop di baris `kabar-rute` di Docker Desktop.

Tanpa `jalankan.bat`, perintahnya `docker compose up --build`. Kalau port 8010 sudah dipakai, ganti semua angka 8010 di `compose.yaml` dan `jalankan.bat`.

### Mengaktifkan AI

AI dipakai untuk mencari berita, membacanya, dan mencatat perubahan rutenya. Tanpa AI, halaman untuk penumpang tetap jalan.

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
| 1 | `app/load.py` | Memasukkan semua versi data rute ke PostgreSQL | 10 versi, dari 14 Maret sampai 21 November 2026 |
| 2 | `app/compare.py` | Mencari beda tiap dua versi yang berurutan | 1.711 perubahan |
| 3 | `app/evidence.py` | Mencocokkannya dengan bukti di `data/bukti.csv` | 310 halte punya kabar per 25 Desember 2026 |
| 4 | `app/web.py`, `app/news.py` | Menampilkan kabarnya di halaman web | |
| 5 | `app/article.py` | Membuka halaman berita, mengambil teks dan tanggal terbitnya | |
| | `app/reader.py` | AI membaca berita dan mencatat perubahannya | |
| | `app/checker.py` | Memeriksa catatan AI, menolak yang tidak cocok | |
| | `app/editor.py` | Halaman untuk mencari berita dan menyetujui kabarnya | |
| 6 | `app/places.py` | Mencari halte dari nama yang diketik, juga kalau disingkat atau salah ketik | |
| | `app/network.py` | Mencari bus dari satu tempat ke tempat lain, paling banyak tiga kali pindah | |
| | `app/journey.py` | Membandingkan perjalanannya di data lama dan baru, lalu mencocokkannya dengan bukti | |
| 7 | `app/history.py` | Menyusun riwayat tiap halte dan riwayat semua halte menurut waktunya | |
| 8 | `app/finder.py` | Mencari berita untuk rute yang berubah tetapi belum ada buktinya | 130 rute perlu dicari per 28 Desember 2026 |
| | `app/inbox.py` | Menyimpan kabar yang lolos pemeriksaan sampai kamu setujui | |

Perubahan yang belum ada buktinya tetap tersimpan di database, tetapi tidak ditampilkan. Bedanya bisa muncul karena data dirapikan, bukan karena rutenya benar-benar berubah.

### Cara cek perjalanan memilih jalur

- Halte lain dalam 300 meter ikut dihitung, atau 500 meter untuk sesama halte busway. Kalau nama haltenya beda dari yang diketik, jaraknya ditulis.
- Rute yang langsung didahulukan. Kalau tidak ada, dicari jalur dengan pindah bus. Pindah lagi hanya disarankan kalau jalurnya jauh lebih pendek.
- Pengganti yang disebut di berita ditaruh paling atas, asal tidak terlalu memutar.
- Rute yang hanya jalan pada jam atau hari tertentu diberi keterangan. Royaltrans dan Bus Wisata tidak disarankan untuk pindah bus.
- Lama perjalanan tidak ditampilkan, karena waktu tempuh di data rutenya bukan waktu yang sebenarnya.

### Cara riwayat menentukan waktunya

- Kalau beritanya menyebut tanggal, tanggal itu yang dipakai.
- Kalau tidak, waktunya diambil dari dua versi data yang mengapitnya, misalnya "Antara 28 Juli dan 31 Oktober 2026".
- Satu rute bisa berubah beberapa kali, sedangkan satu berita hanya tentang satu kejadian. Jadi buktinya hanya dipakai untuk perubahan yang waktunya paling dekat.
- Rute yang pernah hilang lalu ada lagi, atau sebaliknya, ditulis dengan kata "sempat".

## Menambah kabar

Buka http://localhost:8010/berita. Beritanya bisa didapat dengan dua cara, dan dua-duanya memakai saldo OpenAI-mu:

- **Dicari sendiri.** Tekan "Cari sekarang". AI mencari berita untuk 10 rute yang berubah di data tetapi belum ada buktinya. Biayanya paling banyak sekitar 30 sen dolar. Kalau "Cari sendiri tiap hari" ditekan, pencariannya jalan sekali sehari selama aplikasinya menyala. Bawaannya mati.
- **Ditempel sendiri.** Tempel tautan beritanya, lalu tekan "Baca beritanya".

AI mencatat rute, tanggal, pengganti, dan halte yang disebut. Setelah itu program memeriksa:

- kutipannya benar-benar ada di berita
- rute dan perubahannya memang ada di data, dan belum tercatat
- kalau menurut berita dibuka, di data ada yang bertambah. Kalau ditutup, di data ada yang hilang
- halte yang disebut berita memang berubah di data
- tanggal, rute pengganti, dan semua angka di judul tertulis di berita
- tanggalnya di dalam rentang data, dan tidak lebih dari 60 hari dari waktu perubahannya di data
- tanggalnya tidak lebih dari 90 hari sesudah beritanya terbit

Kabar yang lolos menunggu di halaman itu. Kamu bisa melihat tulisan yang akan dibaca penumpang dan haltenya, lalu menekan "Simpan kabar ini" atau "Buang". Yang disimpan masuk ke `data/bukti.csv`. Kalau ada satu saja yang tidak cocok, kabarnya tidak bisa disimpan dan alasannya ditampilkan.

Tiap rute dicari sekali saja, kecuali kalau berubah lagi di data yang lebih baru.

Situs yang melarang isinya dibaca AI tidak dibaca. Per 28 Desember 2026, contohnya Kompas dan ANTARA. Larangannya dilihat dari `robots.txt` dan dari tulisan di halaman beritanya. Berita yang sama biasanya ada di situs lain.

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
| `versi_data` | Tanggal versi data yang pertama kali memuat perubahannya, seperti `2026-07-28`. Kalau kosong, dipilih yang paling dekat dengan `berlaku_sejak`, atau yang paling baru kalau itu juga kosong |
| `pengganti` | Rute atau halte pengganti, ditulis untuk dibaca penumpang. Boleh kosong |
| `rute_pengganti` | Kode rute penggantinya, dipisah spasi. Dipakai untuk mengecek apakah penggantinya lewat di halte itu |
| `sumber_url` | Tautan berita atau pengumuman |

## Sumber data

Data rutenya milik Transjakarta dalam format GTFS, diambil dari [Mobility Database](https://mobilitydatabase.org/feeds/gtfs/mdb-1909). Izin menyebarkannya belum jelas, jadi semua ZIP di folder `data` tidak ikut ke GitHub. Kalau proyek ini dipindah ke komputer lain, salin juga ZIP-nya.

Nama tiap ZIP adalah tanggal datanya, seperti `2026-03-14.zip`. Aplikasinya jalan dengan dua ZIP atau lebih. Makin banyak ZIP-nya, makin tepat waktu di riwayatnya. Tesnya butuh sepuluh ZIP ini, yang alamatnya `https://files.mobilitydatabase.org/mdb-1909/mdb-1909-KODE/mdb-1909-KODE.zip`:

| Nama ZIP | KODE |
|---|---|
| `2026-03-14.zip` | `202603140020` |
| `2026-03-29.zip` | `202603290053` |
| `2026-05-07.zip` | `202605070137` |
| `2026-05-30.zip` | `202605300000` |
| `2026-06-30.zip` | `202606300115` |
| `2026-07-28.zip` | `202607280154` |
| `2026-10-31.zip` | `202610310101` |
| `2026-11-07.zip` | `202611070112` |
| `2026-11-14.zip` | `202611140049` |
| `2026-11-21.zip` | `202611210041` |

Huruf di halaman web memakai [Overpass](https://github.com/RedHatOfficial/Overpass), lisensinya ada di `app/static/overpass-LICENSE.txt`.
