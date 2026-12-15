# Tahap 5 — Aplikasi Cerdas (GraphRAG / Semantic Search & Visualisasi Graf)

Aplikasi berbahasa Indonesia: **Flask + SPARQLWrapper → Apache Jena Fuseki**, pencarian vektor **SBERT**,
graf interaktif **Vis.js**, dashboard **Chart.js**, dan tombol **Reasoning Toggle Switch**.

## Letak folder

Salin folder `tahap5_app` ke dalam proyek Anda (sejajar dengan `data_abox.ttl`, dst.):

```
taxonomy-semantic\
├── data_abox.ttl, ontology_tbox.ttl, ontology_tahap4_demo.ttl
├── links_sameas.ttl, queries_verifikasi.rq      <- dibaca langsung oleh aplikasi
└── tahap5_app\                                   <- BARU
    ├── app.py              backend Flask (API + halaman)
    ├── config.py           semua pengaturan (endpoint, model, dll.)
    ├── sparql_client.py    pembungkus SPARQLWrapper
    ├── semantic_index.py   indeks vektor SBERT (cadangan TF-IDF)
    ├── graphrag.py         pipeline GraphRAG (retrieve -> ekspansi graf -> jawaban)
    ├── dashboard.py        data BI + kueri verifikasi Q1-Q7
    ├── reasoner.py         materialisasi RDFS/OWL + SWRL (penyedia data mode "Dengan Reasoning")
    ├── setup_fuseki.py     memuat data & membangun dataset reasoning di Fuseki
    ├── static\             index.html, app.js, style.css
    └── tests\mock_fuseki.py  (opsional) endpoint tiruan bila Fuseki bermasalah
```

## Cara menjalankan (PowerShell)

```powershell
# 1. Jalankan Fuseki seperti biasa (http://localhost:3030), lalu di folder proyek:
cd C:\Users\LENOVO\coding\taxonomy-semantic
venv\Scripts\Activate.ps1
cd tahap5_app
pip install -r requirements.txt

# 2. Sekali saja: muat data ke Fuseki + bangun dataset reasoning
python setup_fuseki.py --reset

# 3. Jalankan aplikasi
python app.py
# buka http://127.0.0.1:5000
```

`setup_fuseki.py` membuat dua dataset: `taxonomy` (fakta eksplisit) dan `taxonomy_inferred` (eksplisit + hasil penalaran).
Tombol **Reasoning Toggle** hanya berpindah endpoint di antara keduanya.
`--reset` mengosongkan `taxonomy` lalu mengisinya ulang dari file TTL (termasuk `links_sameas.ttl`).
Jika `pip install` PyTorch terlalu berat, hapus baris `sentence-transformers` — aplikasi tetap jalan dengan TF-IDF.

Run pertama dengan SBERT mengunduh model (~470 MB) dan meng-encode ±7.000 entitas (beberapa menit); setelahnya di-cache di `.cache\`.

## Pengaturan opsional (environment variable)

```powershell
$env:FUSEKI_BASE="http://localhost:3030"; $env:DATASET_EXPLICIT="taxonomy"; $env:DATASET_REASONING="taxonomy_inferred"
$env:ANTHROPIC_API_KEY="sk-ant-..."   # jawaban disusun LLM, dibatasi hanya fakta graf (tanpa halusinasi)
```

## Fitur

* **Pencarian Cerdas**: pertanyaan → SBERT top-k → ekspansi SPARQL → jawaban + rekomendasi + graf. Klik fakta → alur penalaran & pengikatan variabel; klik dua kali simpul → perluas.
* **Dashboard BI**: KPI, instans per kelas & frekuensi relasi (eksplisit vs reasoning), hak atas tanah, wilayah, status kritis.
* **Verifikasi Q1–Q7**: kueri dari `queries_verifikasi.rq` dijalankan di kedua mode (tabel komparasi untuk laporan).

## Pemecahan masalah

| Gejala | Solusi |
|---|---|
| `Tidak bisa menghubungi Fuseki` | Pastikan Fuseki aktif di port 3030. |
| Gagal membuat dataset otomatis | Buat manual di UI Fuseki: *Manage datasets → add new dataset* → `taxonomy_inferred` (Persistent), lalu ulangi `setup_fuseki.py`. |
| Status bar “Reasoning tidak terhubung” | `setup_fuseki.py` belum dijalankan. |
| Graf kosong / CDN gagal | Butuh internet untuk memuat Vis.js & Chart.js dari CDN. |

Catatan data: A-Box saat ini belum punya individu `ex:Perkara`, `ex:memutusPerkara`, atau teks putusan (`ex:teks`), sehingga
aturan SWRL hanya terpicu pada individu uji (`Uji_*`) dan pencarian vektor memakai label + tetangga graf, bukan isi putusan.
Domain/range sengaja tidak diinferensikan (`INFER_DOMAIN_RANGE=1` untuk mengaktifkan) karena A-Box masih berisik.
