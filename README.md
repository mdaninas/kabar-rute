# Kabar Rute

Isi asal dan tujuanmu, lalu lihat rute Transjakarta yang hilang, yang baru, dan cara ke sana sekarang.

**Coba di https://kabar-rute.vercel.app**

<img src="docs/cek-perjalanan.png" width="700" alt="Dari Blok M ke Tanah Abang. 1N tidak melayani perjalanan ini lagi, jadi sekarang naik 1P lalu 9D.">

Kalau tujuannya dikosongkan, yang dicari haltenya. Halaman tiap halte berisi riwayatnya, yaitu rute yang hilang dan yang baru beserta waktunya, lalu rute yang lewat sekarang. Dari halaman itu, kamu juga bisa minta dikabari lewat Telegram kalau ada yang berubah. Riwayat semua halte ada di https://kabar-rute.vercel.app/riwayat

<img src="docs/riwayat-halte.png" width="700" alt="Riwayat Halte Tosari 2. 1N tidak lewat sini lagi sejak 1 Juli 2026.">

Kabar Rute bukan aplikasi resmi Transjakarta.

## Menjalankan di laptop

1. Buka Docker Desktop dan tunggu sampai siap.
2. Klik dua kali `jalankan.bat`. Kalau sudah siap, halamannya terbuka sendiri di browser: http://localhost:8010

Yang pertama kali lebih lama, karena Docker mengunduh Python dan PostgreSQL dulu, lalu aplikasinya mengunduh data rute. Untuk berhenti, tekan tombol stop di baris `kabar-rute` di Docker Desktop.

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

## Versi online

Semua yang masuk ke branch `main` di GitHub dipasang otomatis oleh [Vercel](https://vercel.com). Datanya disimpan di [Neon](https://neon.com), yaitu PostgreSQL yang dihubungkan lewat menu Storage di Vercel. Dua-duanya memakai paket gratis.

Bedanya dengan versi laptop:

- Halaman `/berita` tidak ada, karena memakai saldo OpenAI-mu. Jangan isi `OPENAI_API_KEY` di Vercel.
- Data rute yang baru dicek sekali sehari, sekitar jam 10 pagi WIB. Di laptop, dicek tiap kali aplikasinya dinyalakan.
- Kabar yang kamu simpan di laptop baru tampil setelah `data/bukti.csv` masuk ke GitHub.
- Pemberitahuan lewat Telegram hanya ada di versi online.
- Halaman yang pernah dibuka disimpan sementara oleh Vercel supaya cepat. Jadi isinya bisa terlambat sampai sehari, dan halaman depan sampai seminggu.
- Mesin pencari diminta tidak menampilkan situsnya dulu, sampai Transjakarta memberi izin. Pengaturannya `X-Robots-Tag` di `vercel.json`.

Cara memasangnya di akun Vercel yang lain:

1. Buat proyek dari repo ini di https://vercel.com/new. Pemasangan pertamanya gagal, karena databasenya belum ada.
2. Di menu Storage, buat database Neon di Washington, D.C. (`iad1`), lalu hubungkan ke proyeknya. Kalau tempatnya lain, ganti juga `regions` di `vercel.json`, supaya aplikasinya tidak jauh dari datanya.
3. Di menu Deployments, buka yang gagal tadi, lalu tekan Redeploy.

### Pemberitahuan Telegram

Halte dipilih dari tautan di halamannya, atau dengan mengetik namanya di bot. Kalau ada kabar baru di halte itu, pesannya dikirim sekali sehari, sekitar jam 10 pagi WIB.

- Yang dikirim sama seperti di halaman web, yaitu hanya perubahan yang ada buktinya. Jadi kabar yang kamu simpan baru terkirim setelah `data/bukti.csv` masuk ke GitHub.
- Perubahan yang terjadi lebih dari 30 hari sebelum haltenya dipilih tidak dikirim.
- Satu orang bisa memilih paling banyak 20 halte. Untuk menghapus salah satu, kirim `/halte` ke bot. Untuk menghapus semuanya, kirim `/berhenti`.
- Yang disimpan hanya nomor chat dan halte pilihannya. Kalau botnya diblokir, dua-duanya dihapus.

Cara menyalakannya:

1. Di Telegram, buka [@BotFather](https://t.me/BotFather), kirim `/newbot`, lalu ikuti petunjuknya sampai mendapat token.
2. Di Vercel, buka Settings, lalu Environment Variables. Simpan token itu dengan nama `TELEGRAM_TOKEN`, khusus untuk Production.
3. Di menu Deployments, tekan Redeploy di yang paling atas. Botnya disambungkan sendiri ke situsnya.

Token itu seperti kata sandi, jadi jangan dikirim ke siapa pun. Kalau bocor, minta yang baru dengan `/revoke` di @BotFather, lalu ulangi langkah 2 dan 3.

## Cara kerja

| Tahap | File | Yang dikerjakan | Hasil |
|---|---|---|---|
| 1 | `app/feeds.py` | Mengunduh data rute, dan mencari versi yang lebih baru | 10 versi, dari 14 Maret sampai 21 November 2026 |
| | `app/load.py` | Memasukkannya ke PostgreSQL | |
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
| 9 | `index.py`, `vercel.json` | Versi online dan pengaturannya | |
| | `app/laptop.py` | Versi laptop, yaitu halaman yang sama ditambah `/berita` | |
| 10 | `app/telegram.py` | Menghubungi Telegram, dan menyambungkan botnya ke situs | |
| | `app/bot.py` | Menjawab pesan di bot: mencari, memilih, dan menghapus halte | |
| | `app/alerts.py` | Mengirim kabar yang baru ke orang yang memilih haltenya | |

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

Data rutenya milik Transjakarta dalam format GTFS, diambil dari [Mobility Database](https://mobilitydatabase.org/feeds/gtfs/mdb-1909) yang menyimpan semua versinya. Sepuluh versi pertama tercatat di `app/feeds.py`, dan yang lebih baru dicari sendiri. Makin banyak versinya, makin tepat waktu di riwayatnya. Versi baru yang isinya berkurang lebih dari seperlima ditolak, karena mungkin tidak lengkap.

ZIP yang sudah diunduh disimpan di folder `data`, dengan nama tanggal datanya, seperti `2026-03-14.zip`. Izin menyebarkannya belum jelas, jadi ZIP-nya tidak ikut ke GitHub.

Huruf di halaman web memakai [Plus Jakarta Sans](https://github.com/tokotype/PlusJakartaSans), lisensinya ada di `app/static/plus-jakarta-sans-LICENSE.txt`.
