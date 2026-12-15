"""
dashboard.py - Data untuk Executive BI Dashboard (Chart.js) dan tabel verifikasi SPARQL Q1-Q7.
Semua angka dihitung dari Fuseki; mode dipilih lewat Reasoning Toggle Switch.
"""
from __future__ import annotations

import re

import config
import sparql_client as sc

STATUS_KRITIS = ["PerkaraPertanahan", "PutusanPertanahan", "PasalPertanahan"]


def _lbl(row, key="x", lab="l"):
    return row.get(lab) or sc.local_name(row[key])


def class_distribution(top: int = 12) -> dict:
    q = f"""SELECT ?c (COUNT(DISTINCT ?x) AS ?n) WHERE {{ ?x rdf:type ?c .
            FILTER(STRSTARTS(STR(?c), "{config.EX}")) }} GROUP BY ?c"""
    e = {sc.local_name(r["c"]): int(r["n"]) for r in sc.select(q, "explicit")}
    r_ = {sc.local_name(r["c"]): int(r["n"]) for r in sc.select(q, "reasoning")}
    names = sorted(set(e) | set(r_), key=lambda n: -max(r_.get(n, 0), e.get(n, 0)))[:top]
    return {"labels": names, "explicit": [e.get(n, 0) for n in names], "reasoning": [r_.get(n, 0) for n in names]}


def predicate_distribution(top: int = 10) -> dict:
    q = f"""SELECT ?p (COUNT(*) AS ?n) WHERE {{ ?s ?p ?o .
            FILTER(STRSTARTS(STR(?p), "{config.EX}")) }} GROUP BY ?p"""
    e = {sc.local_name(r["p"]): int(r["n"]) for r in sc.select(q, "explicit")}
    r_ = {sc.local_name(r["p"]): int(r["n"]) for r in sc.select(q, "reasoning")}
    names = sorted(set(e) | set(r_), key=lambda n: -r_.get(n, 0))[:top]
    return {"labels": names, "explicit": [e.get(n, 0) for n in names], "reasoning": [r_.get(n, 0) for n in names]}


def top_hak(mode: str, top: int = 8) -> dict:
    rows = sc.select(f"""SELECT ?h (SAMPLE(?l) AS ?lab) (COUNT(DISTINCT ?x) AS ?n) WHERE {{
        ?x ex:berstatusHak ?h . OPTIONAL {{ ?h rdfs:label ?l }} }} GROUP BY ?h ORDER BY DESC(?n) LIMIT {top}""", mode)
    return {"labels": [r.get("lab") or sc.local_name(r["h"]) for r in rows], "values": [int(r["n"]) for r in rows]}


def top_wilayah(mode: str, top: int = 10) -> dict:
    rows = sc.select(f"""SELECT ?w (SAMPLE(?l) AS ?lab) (COUNT(DISTINCT ?x) AS ?n) WHERE {{
        ?x ex:bagianDariWilayah ?w . OPTIONAL {{ ?w rdfs:label ?l }} }} GROUP BY ?w ORDER BY DESC(?n) LIMIT {top}""", mode)
    return {"labels": [r.get("lab") or sc.local_name(r["w"]) for r in rows], "values": [int(r["n"]) for r in rows]}


def status_kritis(mode: str) -> list[dict]:
    vals = " ".join(f"ex:{c}" for c in STATUS_KRITIS)
    rows = sc.select(f"""SELECT ?x (SAMPLE(?l) AS ?lab) ?c WHERE {{ VALUES ?c {{ {vals} }}
        ?x rdf:type ?c . OPTIONAL {{ ?x rdfs:label ?l }} }} GROUP BY ?x ?c""", mode)
    return [{"entitas": r.get("lab") or sc.local_name(r["x"]), "iri": r["x"], "status": sc.local_name(r["c"])}
            for r in rows]


def build(mode: str) -> dict:
    mode = sc.normalize_mode(mode)
    n_e, n_r = sc.count_triples("explicit"), sc.count_triples("reasoning")
    cls = class_distribution()
    put = lambda m: sc.select("SELECT (COUNT(DISTINCT ?x) AS ?n) WHERE { ?x rdf:type ex:Putusan }", m)[0]["n"]
    krit = {"explicit": status_kritis("explicit"), "reasoning": status_kritis("reasoning")}
    return {
        "mode": mode,
        "kpi": {"triple_explicit": n_e, "triple_reasoning": n_r, "triple_implisit": n_r - n_e,
                "putusan_explicit": int(put("explicit")), "putusan_reasoning": int(put("reasoning")),
                "status_kritis_explicit": len(krit["explicit"]), "status_kritis_reasoning": len(krit["reasoning"])},
        "kelas": cls,
        "predikat": predicate_distribution(),
        "hak": top_hak(mode),
        "wilayah": top_wilayah(mode),
        "status_kritis": krit[mode],
        "wawasan": _insight(n_e, n_r, krit, cls),
    }


def _insight(n_e, n_r, krit, cls) -> list[str]:
    out = []
    if n_e:
        out.append(f"Penalaran menambah {n_r - n_e:,} fakta implisit (+{(n_r - n_e) / n_e * 100:.0f}%) "
                   f"di atas {n_e:,} fakta eksplisit.".replace(",", "."))
    if krit["reasoning"]:
        out.append(f"{len(krit['reasoning'])} entitas berstatus pertanahan HANYA terdeteksi saat reasoning aktif "
                   f"(tanpa reasoning: {len(krit['explicit'])}).")
    if "Putusan" in cls["labels"]:
        i = cls["labels"].index("Putusan")
        out.append(f"Kelas Putusan: {cls['explicit'][i]} instans langsung vs {cls['reasoning'][i]} setelah "
                   f"subClassOf dipropagasikan dari PutusanPidana dkk.")
    return out


# ---------------------------------------------------------------- verifikasi Q1-Q7
def load_queries() -> list[dict]:
    try:
        text = config.VERIFIKASI_FILE.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    text = text.replace("\r", "")
    parts = re.split(r"(?m)^#\s*(Q\d+)\.\s*(.*)$", text)
    header = parts[0]
    prefix = "\n".join(l for l in header.splitlines() if l.upper().startswith("PREFIX"))
    qs = []
    for i in range(1, len(parts), 3):
        qid, judul, body = parts[i], parts[i + 1].strip(), parts[i + 2].strip()
        qs.append({"id": qid, "judul": judul, "sparql": f"{prefix}\n{body}"})
    return qs


def run_verification() -> list[dict]:
    out = []
    for q in load_queries():
        item = {"id": q["id"], "judul": q["judul"], "sparql": q["sparql"]}
        for mode in ("explicit", "reasoning"):
            try:
                rows = sc.select(q["sparql"], mode, add_prefixes=False)
                item[mode] = {"jumlah": len(rows), "baris": rows[:25]}
            except Exception as e:
                item[mode] = {"jumlah": 0, "baris": [], "error": str(e)[:200]}
        out.append(item)
    return out
