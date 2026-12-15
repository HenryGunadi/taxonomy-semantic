"""
setup_fuseki.py - Menyiapkan dua dataset Fuseki untuk Tahap 5.

Langkah:
  1. Muat T-Box + A-Box + aturan SWRL + sameAs (file di root proyek) ke dataset EKSPLISIT  (/taxonomy)
  2. Jalankan reasoner (RDFS/OWL + SWRL) -> triple implisit
  3. Buat dataset REASONING (/taxonomy_inferred) bila belum ada
  4. Isi dataset REASONING dengan eksplisit + implisit

Pemakaian:
    python setup_fuseki.py              # tambah data (tidak menghapus isi lama)
    python setup_fuseki.py --reset      # kosongkan kedua dataset dulu (disarankan)
    python setup_fuseki.py --skip-explicit   # data eksplisit sudah ada, hanya bangun ulang reasoning
"""
import argparse
import sys

import requests
from rdflib import Graph

import config
import reasoner as rs

TTL = {"Content-Type": "text/turtle; charset=utf-8"}


def ds_url(name):
    return f"{config.FUSEKI_BASE}/{name}"


def dataset_exists(name) -> bool:
    try:
        r = requests.get(f"{config.FUSEKI_BASE}/$/datasets/{name}", timeout=10)
        return r.status_code == 200
    except requests.RequestException as e:
        sys.exit(f"[GAGAL] Tidak bisa menghubungi Fuseki di {config.FUSEKI_BASE}: {e}")


def create_dataset(name):
    if dataset_exists(name):
        print(f"  dataset '{name}' sudah ada")
        return
    r = requests.post(f"{config.FUSEKI_BASE}/$/datasets", data={"dbName": name, "dbType": "tdb2"}, timeout=30)
    if r.status_code not in (200, 201):
        sys.exit(f"[GAGAL] Membuat dataset '{name}' ({r.status_code}): {r.text[:300]}\n"
                 f"        Buat manual lewat UI Fuseki: Manage datasets -> add new dataset -> nama '{name}' (Persistent/TDB2).")
    print(f"  dataset '{name}' dibuat")


def clear(name):
    r = requests.post(f"{ds_url(name)}/update", data={"update": "CLEAR ALL"}, timeout=120)
    r.raise_for_status()
    print(f"  dataset '{name}' dikosongkan")


def upload(name, graph: Graph, chunk=40000):
    """Unggah ke default graph lewat Graph Store Protocol, per potongan agar aman."""
    triples = list(graph)
    for i in range(0, len(triples), chunk):
        part = Graph()
        for t in triples[i:i + chunk]:
            part.add(t)
        data = part.serialize(format="turtle").encode("utf-8")
        r = requests.post(f"{ds_url(name)}/data", data=data, headers=TTL, timeout=300)
        if r.status_code >= 300:
            sys.exit(f"[GAGAL] Unggah ke '{name}' ({r.status_code}): {r.text[:300]}")
    print(f"  {len(triples)} triple diunggah ke '{name}'")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reset", action="store_true", help="kosongkan dataset sebelum mengisi")
    ap.add_argument("--skip-explicit", action="store_true", help="jangan unggah ulang data eksplisit")
    a = ap.parse_args()

    print("1) Dataset eksplisit:", config.DATASET_EXPLICIT)
    create_dataset(config.DATASET_EXPLICIT)
    if a.reset and not a.skip_explicit:
        clear(config.DATASET_EXPLICIT)
    explicit_local = rs.load_local_graph()
    if len(explicit_local) == 0:
        sys.exit(f"[GAGAL] File TTL tidak ditemukan di {config.PROJECT_DIR}. Pastikan ontology_tbox.ttl, data_abox.ttl, ontology_tahap4_demo.ttl ada di root proyek.")
    if not a.skip_explicit:
        upload(config.DATASET_EXPLICIT, explicit_local)

    print("2) Penalaran (RDFS/OWL + SWRL)")
    # Ambil kondisi terkini dari Fuseki (termasuk owl:sameAs dari tahap sebelumnya)
    import sparql_client as sc
    from SPARQLWrapper import SPARQLWrapper, TURTLE
    sw = SPARQLWrapper(config.ENDPOINT_EXPLICIT)
    sw.setReturnFormat(TURTLE)
    sw.setQuery("CONSTRUCT { ?s ?p ?o } WHERE { ?s ?p ?o }")
    sw.setTimeout(300)
    current = Graph()
    current.parse(data=sw.query().convert(), format="turtle")
    print(f"  triple eksplisit di Fuseki: {len(current)}")
    r = rs.Reasoner(current, infer_domain_range=config.INFER_DOMAIN_RANGE)
    info = r.run()
    print("  ringkasan:", info)
    rs.save_outputs(r)

    print("3) Dataset reasoning:", config.DATASET_REASONING)
    create_dataset(config.DATASET_REASONING)
    clear(config.DATASET_REASONING)
    merged = Graph()
    for t in current:
        merged.add(t)
    for t in r.inferred:
        merged.add(t)
    upload(config.DATASET_REASONING, merged)

    print("\nSelesai.")
    print(f"  eksplisit : {len(current)} triple   ({config.ENDPOINT_EXPLICIT})")
    print(f"  reasoning : {len(merged)} triple   ({config.ENDPOINT_REASONING})")
    print(f"  implisit  : {len(r.inferred)} triple baru")


if __name__ == "__main__":
    main()
