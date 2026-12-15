"""
mock_fuseki.py - Endpoint SPARQL tiruan berbasis rdflib (HANYA untuk uji tanpa Fuseki).
Menyajikan /taxonomy/sparql dan /taxonomy_inferred/sparql dari file di data/.
    python tests/mock_fuseki.py        # port 3030
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from flask import Flask, request, jsonify
from rdflib import Graph, Literal, URIRef, BNode
import config, reasoner as rs

app = Flask(__name__)
explicit = rs.load_local_graph()
r = rs.Reasoner(explicit, infer_domain_range=False); r.run()
reasoning = Graph()
for t in explicit: reasoning.add(t)
for t in r.inferred: reasoning.add(t)
# jalankan ulang reasoner pada graf awal tidak mengubah 'explicit' (Reasoner memakai indeks sendiri)
G = {"taxonomy": explicit, "taxonomy_inferred": reasoning}

def term(t):
    if isinstance(t, URIRef): return {"type": "uri", "value": str(t)}
    if isinstance(t, BNode): return {"type": "bnode", "value": str(t)}
    d = {"type": "literal", "value": str(t)}
    if t.language: d["xml:lang"] = t.language
    return d

@app.route("/<ds>/sparql", methods=["GET", "POST"])
def sparql(ds):
    q = request.values.get("query") or request.get_data(as_text=True)
    res = G[ds].query(q)
    vars_ = [str(v) for v in res.vars]
    binds = [{str(k): term(v) for k, v in row.asdict().items()} for row in res]
    return jsonify({"head": {"vars": vars_}, "results": {"bindings": binds}})

if __name__ == "__main__":
    print(len(explicit), len(reasoning)); app.run(port=3030)
