# link_entities.py   (pip install requests)
import csv
import os
import time
import requests

H = {"User-Agent": "taxonomy-semantic-student/1.0 (student project)"}
TIMEOUT = 20
CSV_PATH = "outputs/link_candidates.csv"

# local URI suffix -> search terms (first = Indonesian, the rest = English)
entities = {
    "Lembaga_badan_pertanahan_nasional": ["Badan Pertanahan Nasional", "National Land Agency Indonesia"],
    "Lembaga_mahkamah_agung": ["Mahkamah Agung", "Supreme Court of Indonesia"],
    "Lokasi_jakarta": ["Jakarta", "DKI Jakarta"],
    "Lokasi_jakarta_selatan": ["Jakarta Selatan", "South Jakarta"],
    "Lokasi_kota_bandung": ["Kota Bandung", "Bandung city"],
    "Lokasi_kabupaten_bandung": ["Kabupaten Bandung", "Bandung Regency"],
    "JenisHak_hak_guna_bangunan": ["Hak Guna Bangunan", "right to build Indonesia"],
    "JenisHak_hak_pakai": ["Hak Pakai", "right to use Indonesia"],
    "JenisHak_hak_tanggungan": ["Hak Tanggungan", "mortgage Indonesia"],
}

# Already checked by hand on wikidata.org
VERIFIED = {
    "Lembaga_badan_pertanahan_nasional": "Q4121194",
    "Lembaga_mahkamah_agung": "Q4200557",
}


def wikidata(term, lang):
    for attempt in range(2):
        try:
            r = requests.get(
                "https://www.wikidata.org/w/api.php",
                headers=H, timeout=TIMEOUT,
                params={"action": "wbsearchentities", "search": term,
                        "language": lang, "uselang": lang,
                        "format": "json", "limit": 5},
            )
            r.raise_for_status()
            return [(x["id"], x.get("label", ""), x.get("description", ""))
                    for x in r.json().get("search", [])]
        except Exception as e:
            print(f"   attempt {attempt + 1} failed: {type(e).__name__}")
            time.sleep(2)
    return []


# keep anything already chosen in the existing CSV
previous = {}
if os.path.exists(CSV_PATH):
    with open(CSV_PATH, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            if row.get("chosen_wd") or row.get("chosen_dbp"):
                previous[row["local"]] = (row.get("chosen_wd", ""), row.get("chosen_dbp", ""))

with open(CSV_PATH, "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f)
    w.writerow(["local", "term", "wd_candidates", "dbp_candidates", "chosen_wd", "chosen_dbp"])
    for local, terms in entities.items():
        print("Entity:", local)
        seen, cands = set(), []
        for i, term in enumerate(terms):
            lang = "id" if i == 0 else "en"
            print(f"   searching '{term}' ({lang})")
            for qid, label, desc in wikidata(term, lang):
                if qid not in seen:
                    seen.add(qid)
                    cands.append(f"{qid} | {label} | {desc}")
            time.sleep(0.5)
        chosen_wd, chosen_dbp = previous.get(local, (VERIFIED.get(local, ""), ""))
        w.writerow([local, terms[0], " || ".join(cands), "", chosen_wd, chosen_dbp])
        f.flush()
        print("   ->", len(cands), "candidates")

print("Done ->", CSV_PATH)