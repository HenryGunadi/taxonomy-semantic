"""Batch converter: your part12 triples -> data_abox.ttl (full dataset A-Box).
python build_abox.py --data part12_outputs.pkl --out data_abox.ttl [--min-score 0.0]"""
import argparse, pickle
from rdflib import Graph, Namespace, URIRef, Literal, RDF, RDFS

ap = argparse.ArgumentParser()
ap.add_argument("--data", default="part12_outputs.pkl"); ap.add_argument("--out", default="data_abox.ttl")
ap.add_argument("--min-score", type=float, default=0.0)
a = ap.parse_args()

d = pickle.load(open(a.data, "rb"))
reg, t, l2c, p2p = d["df_registry"], d["df_triples"], d["label2class"], d["pred2prop"]
EX, AB = Namespace(d["EX_NS"]), Namespace(d["ABOX_NS"])
info = {r.entity_id: (r.label, r.canonical) for r in reg.itertuples()}
t = t[t.score >= a.min_score]

g = Graph(); g.bind("ex", EX); g.bind("abox", AB); g.bind("rdfs", RDFS)
used, skipped = set(), 0
for r in t.itertuples():
    if r.predicate not in p2p: skipped += 1; continue
    s, o = r.subject, r.object
    obj = AB[o]
    if o in info and l2c.get(info[o][0]) == "LITERAL": obj = Literal(info[o][1])
    g.add((AB[s], URIRef(p2p[r.predicate]), obj))
    used.add(s)
    if obj is not None and not isinstance(obj, Literal): used.add(o)
for e in used:
    if e.startswith("Putusan_"):
        g.add((AB[e], RDF.type, EX["PutusanPidana"])); g.add((AB[e], RDFS.label, Literal(e)))
    elif e in info and l2c.get(info[e][0], "LITERAL") != "LITERAL":
        g.add((AB[e], RDF.type, URIRef(l2c[info[e][0]]))); g.add((AB[e], RDFS.label, Literal(info[e][1])))
g.serialize(a.out, format="turtle")
print(f"triples read: {len(t)} | skipped (no predicate map): {skipped} | entities: {len(used)} | RDF triples written: {len(g)} -> {a.out}")