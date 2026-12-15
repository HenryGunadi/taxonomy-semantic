"""
sparql_client.py - Pembungkus SPARQLWrapper untuk Apache Jena Fuseki.

Dua mode (Reasoning Toggle Switch):
  - "explicit"  -> dataset  /taxonomy            (hanya fakta eksplisit)
  - "reasoning" -> dataset  /taxonomy_inferred   (fakta eksplisit + hasil inferensi)
"""
from __future__ import annotations

from SPARQLWrapper import JSON, POST, SPARQLWrapper

import config

PREFIXES = f"""PREFIX ex: <{config.EX}>
PREFIX abox: <{config.ABOX}>
PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX owl: <http://www.w3.org/2002/07/owl#>
PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>
"""


def endpoint_for(mode: str) -> str:
    return config.ENDPOINT_REASONING if mode == "reasoning" else config.ENDPOINT_EXPLICIT


def normalize_mode(mode: str | None) -> str:
    return "reasoning" if str(mode).lower() in ("reasoning", "true", "1", "on") else "explicit"


def select(query: str, mode: str = "explicit", add_prefixes: bool = True) -> list[dict]:
    """Jalankan SELECT dan kembalikan list baris {var: nilai-string}."""
    sw = SPARQLWrapper(endpoint_for(mode))
    sw.setMethod(POST)
    sw.setReturnFormat(JSON)
    sw.setTimeout(config.SPARQL_TIMEOUT)
    sw.setQuery((PREFIXES if add_prefixes else "") + query)
    res = sw.query().convert()
    rows = []
    for b in res["results"]["bindings"]:
        rows.append({k: v["value"] for k, v in b.items()})
    return rows


def count_triples(mode: str) -> int:
    rows = select("SELECT (COUNT(*) AS ?n) WHERE { ?s ?p ?o }", mode)
    return int(rows[0]["n"]) if rows else 0


def is_alive(mode: str) -> bool:
    try:
        select("SELECT ?s WHERE { ?s ?p ?o } LIMIT 1", mode)
        return True
    except Exception:
        return False


def local_name(iri: str) -> str:
    for sep in ("#", "/"):
        if sep in iri:
            iri = iri.rsplit(sep, 1)[-1]
    return iri


def esc(iri: str) -> str:
    """Pastikan IRI aman dimasukkan ke dalam <...> pada query."""
    if any(c in iri for c in '<>"{}|\\^` \n\t'):
        raise ValueError("IRI tidak valid")
    return iri
