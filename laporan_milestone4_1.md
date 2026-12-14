# Laporan Milestone 4 — Bagian 4.1

## Pengujian Deductive Reasoning dan SPARQL

### 1. Ruang lingkup

Laporan ini membahas bagian 4.1 saja: perbandingan hasil query SPARQL tanpa
reasoning dan dengan OWL reasoning, serta uji pengambilan label eksternal
melalui `SERVICE` Wikidata. Bagian 4.2 dan 4.3 tidak dibahas.

### 2. Metode pengujian

Ontology demo pada [ontology_tahap4_demo.ttl](./ontology_tahap4_demo.ttl)
memiliki 978 triple asserted. Delapan query SELECT dijalankan pada dua kondisi:

1. **Tanpa reasoning:** query membaca graph asserted.
2. **Dengan reasoning:** query membaca graph setelah OWL 2 RL closure
   menggunakan RDFLib 7.6.0 dan owlrl 7.6.2. Graph hasil reasoning memiliki
   2.740 triple.

Dengan demikian, dilakukan 16 eksekusi query (8 query pada masing-masing
kondisi). Delapan query yang diuji dicantumkan pada bagian 4 laporan ini.
Ontology yang diuji tersedia pada
[ontology_tahap4_demo.ttl](./ontology_tahap4_demo.ttl); file
[queries_verifikasi.rq](./queries_verifikasi.rq) berisi query verifikasi
pendamping.

### 3. Perbandingan hasil delapan query

| No. | Fokus query | Tanpa reasoning | Dengan OWL 2 RL reasoning |
|---|---|---|---|
| Q1 | Individu bertipe `PerkaraPertanahan` | Tidak ada hasil | `Uji_Perkara_A` |
| Q2 | Individu bertipe `PasalPertanahan` | Tidak ada hasil | `Uji_Pasal_C` |
| Q3 | Individu bertipe `PutusanPertanahan` | Tidak ada hasil | `Uji_Putusan_B`, `Uji_Putusan_D` |
| Q4 | Sengketa bertipe `JenisSengketaTanah` | Tidak ada hasil | `Uji_Sengketa_Kepemilikan` |
| Q5 | Jalur jenis sengketa ke perkara pertanahan | Tidak ada hasil | `Uji_Perkara_A` — `Uji_Sengketa_Kepemilikan` |
| Q6 | Jalur objek tanah ke perkara pertanahan | Tidak ada hasil | `Uji_Perkara_A` — `Uji_Objek_Tanah_A` |
| Q7 | Putusan melalui perkara pertanahan | Tidak ada hasil | `Uji_Putusan_B` — `Uji_Perkara_A` |
| Q8 | Putusan melalui pasal pertanahan | Tidak ada hasil | `Uji_Putusan_D` — `Uji_Pasal_C` |

Hasil tersebut menunjukkan fakta implisit yang muncul setelah reasoning.
Misalnya, ontology memuat relasi jenis sengketa dan objek tanah untuk
`Uji_Perkara_A`; class restriction OWL menyimpulkan bahwa perkara tersebut
termasuk `PerkaraPertanahan`. Restriction serupa menyimpulkan
`Uji_Pasal_C` sebagai `PasalPertanahan`, kemudian mengklasifikasikan kedua
putusan uji sebagai `PutusanPertanahan`.

### 4. Query yang diuji

Query berikut menggunakan namespace yang sama dan dijalankan pada kedua graph.

```sparql
PREFIX ex: <http://example.org/hukumtanah#>
PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>

# Q1
SELECT DISTINCT ?perkara WHERE {
  ?perkara rdf:type ex:PerkaraPertanahan .
}

# Q2
SELECT DISTINCT ?pasal WHERE {
  ?pasal rdf:type ex:PasalPertanahan .
}

# Q3
SELECT DISTINCT ?putusan WHERE {
  ?putusan rdf:type ex:PutusanPertanahan .
}

# Q4
SELECT DISTINCT ?sengketa WHERE {
  ?sengketa rdf:type ex:JenisSengketaTanah .
}

# Q5
SELECT DISTINCT ?perkara ?sengketa WHERE {
  ?perkara ex:berjenisSengketa ?sengketa .
  ?sengketa rdf:type ex:JenisSengketaTanah .
  ?perkara rdf:type ex:PerkaraPertanahan .
}

# Q6
SELECT DISTINCT ?perkara ?objek WHERE {
  ?perkara ex:objekSengketa ?objek .
  ?objek rdf:type ex:ObjekTanah .
  ?perkara rdf:type ex:PerkaraPertanahan .
}

# Q7
SELECT DISTINCT ?putusan ?perkara WHERE {
  ?putusan ex:memutusPerkara ?perkara .
  ?perkara rdf:type ex:PerkaraPertanahan .
  ?putusan rdf:type ex:PutusanPertanahan .
}

# Q8
SELECT DISTINCT ?putusan ?pasal WHERE {
  ?putusan ex:merujukPasal ?pasal .
  ?pasal rdf:type ex:PasalPertanahan .
  ?putusan rdf:type ex:PutusanPertanahan .
}
```

### 5. Uji federasi Wikidata melalui SERVICE

Mapping lokal ke Wikidata diambil dari [links_sameas.ttl](./links_sameas.ttl).
Tiga pasangan mapping tersebut dimasukkan sebagai `VALUES`, lalu label
berbahasa Indonesia diminta melalui layanan label Wikidata. Query dijalankan
ke `https://query.wikidata.org/sparql` pada 14 Desember 2026 dan memperoleh
HTTP 200 serta tiga baris hasil.

```sparql
PREFIX abox: <http://example.org/abox/>
PREFIX wd: <http://www.wikidata.org/entity/>
PREFIX wikibase: <http://wikiba.se/ontology#>
PREFIX bd: <http://www.bigdata.com/rdf#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT ?local ?remote ?remoteLabel WHERE {
  VALUES (?local ?remote) {
    (abox:Lokasi_jakarta wd:Q3630)
    (abox:Lokasi_jakarta_selatan wd:Q10114)
    (abox:Lokasi_kota_bandung wd:Q10389)
  }
  SERVICE wikibase:label {
    bd:serviceParam wikibase:language "id" .
    ?remote rdfs:label ?remoteLabel .
  }
}
ORDER BY ?local
```

| Entitas lokal | ID Wikidata | Label yang diterima |
|---|---|---|
| `Lokasi_jakarta` | `Q3630` | Jakarta |
| `Lokasi_jakarta_selatan` | `Q10114` | Jakarta Selatan |
| `Lokasi_kota_bandung` | `Q10389` | Bandung |

Query ini menunjukkan pengambilan label secara langsung dari Wikidata
menggunakan `SERVICE wikibase:label`. Mapping yang digunakan berasal dari
ontology lokal; labelnya diambil dari layanan eksternal saat query dijalankan.

### 6. Batasan dan interpretasi

- Hasil delapan query di atas mengukur **OWL 2 RL reasoning**, bukan eksekusi
  aturan SWRL. Ontology memang memuat aturan SWRL, tetapi engine owlrl yang
  digunakan untuk perbandingan ini tidak mengeksekusi SWRL.
- Beberapa hasil yang sama dengan kepala aturan SWRL juga dapat disimpulkan
  oleh class restriction OWL di ontology. Karena itu, hasil ini tidak boleh
  dianggap sebagai bukti bahwa SWRL rule engine telah berjalan.
- `SERVICE wikibase:label` diuji pada Wikidata Query Service. Pengujian
  berhasil di sana, bukan di tab Snap SPARQL Query Protégé. Pada tab Protégé,
  parser menolak `VALUES` sebelum query dieksekusi; dukungan plugin tersebut
  untuk `SERVICE` juga belum dibuktikan. Karena itu, laporan ini tidak
  mengklaim bahwa query federasi berhasil dijalankan dari Protégé.

### 7. Kesimpulan

Perbandingan delapan query menunjukkan bahwa graph asserted belum berisi
klasifikasi target, sedangkan OWL 2 RL reasoning menurunkan fakta-fakta
tersebut dari class restriction dan relasi yang tersedia. Uji Wikidata juga
berhasil mengembalikan tiga label berdasarkan mapping lokal. Eksekusi SWRL
terpisah masih perlu diuji dengan SWRL rule engine yang kompatibel sebelum
menyatakan bahwa aturan SWRL telah berhasil dijalankan.
