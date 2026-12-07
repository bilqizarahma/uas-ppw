# Analisis Bibliometrik Berbasis Graf untuk SLR

Tugas UAS Pencarian dan Penambangan Web.
Aplikasi web (Flask) yang menampilkan hasil ekstraksi referensi, graf paper–paper
(kopling bibliografis), dan analisis **ko-sitasi** (referensi dengan ko-sitasi tertinggi).

## Struktur
```
Dockerfile            cara membangun image + perintah menjalankan aplikasi
docker-compose.yml    cara menjalankan image (port host dibedakan per mahasiswa)
requirements.txt      dependensi Python
app.py, analisis.py   aplikasi web dan logika analisis
ekstrak_referensi.py  ekstraksi referensi dari DOI (OpenAlex, cadangan Crossref)
templates/            halaman HTML
data/                 data hasil crawling dan ekstraksi
```

## Siapkan data (sekali saja)
1. Salin `hasil_slr/hasil_gabungan.csv` hasil crawling ke `data/hasil_gabungan.csv`.
2. Ekstrak referensi (tanpa API key):
   ```
   pip install -r requirements.txt
   python ekstrak_referensi.py --email emailkamu@kampus.ac.id --csv data/hasil_gabungan.csv --out data
   ```
   Menghasilkan `data/referensi_per_artikel.csv` dan `data/ringkasan_per_artikel.csv`
   (dibaca aplikasi), plus graf `.graphml` dan `.png`.

## Menjalankan dengan Docker
```
docker compose up -d --build
```
Buka `http://localhost:<port>`; port ada di `docker-compose.yml` sebelah kiri
(contoh `9001:5000` berarti buka http://localhost:9001).

Berhenti: `docker compose down`.

## Menjalankan tanpa Docker (opsional)
```
python app.py        # http://localhost:5000
```

## Halaman
| Alamat | Isi |
|---|---|
| `/` | ringkasan korpus, referensi paling banyak dikutip |
| `/sitasi` | sitasi langsung (karya paling berpengaruh) |
| `/kositasi` | graf ko-sitasi, peringkat referensi dan jurnal, klaster Louvain |
| `/kopling` | graf paper–paper (kopling bibliografis) |
| `/artikel` | daftar artikel dan referensi masing-masing |

Parameter ambang bisa diubah di halaman (`k` min. dikutip, `w` min. ko-sitasi,
`s` min. referensi bersama) dan harus dilaporkan di bagian Metode.

## Keterbatasan
Kelengkapan referensi bergantung pada OpenAlex/Crossref; artikel tanpa referensi dicatat
di `data/artikel_referensi_kosong.csv`. Klaster menunjukkan keterkaitan, bukan kualitas.
