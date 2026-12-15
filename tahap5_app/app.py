"""
app.py - Backend Flask Tahap 5: GraphRAG / Semantic Search + Visualisasi Graf + BI Dashboard.

Jalankan:  python app.py     lalu buka  http://127.0.0.1:5000
"""
from flask import Flask, jsonify, request, send_from_directory

import config
import dashboard
import sparql_client as sc
from graphrag import GraphRAG, is_inferred, provenance, pred_label
from semantic_index import SemanticIndex

app = Flask(__name__, static_folder="static", static_url_path="/static")
app.json.ensure_ascii = False

INDEX = SemanticIndex()
RAG = None

CONTOH = [
    "Sengketa kepemilikan tanah dengan sertifikat hak milik",
    "Putusan pertanahan apa saja yang disimpulkan otomatis?",
    "Kasus korupsi yang berkaitan dengan hak guna bangunan",
    "Pemalsuan sertifikat tanah dan mafia tanah",
    "Tanah di Jakarta Selatan dan hak atas tanahnya",
]


def ensure_provenance():
    """Jika belum ada hasil penalaran lokal (provenance), buat dari file TTL (hanya ~2 detik)."""
    if config.PROVENANCE_JSON.exists():
        return
    import reasoner as rs
    print("[init] provenance belum ada -> menjalankan reasoner lokal sekali...")
    r = rs.Reasoner(rs.load_local_graph(), infer_domain_range=config.INFER_DOMAIN_RANGE)
    print("[init]", r.run())
    rs.save_outputs(r)


def init():
    global RAG
    ensure_provenance()
    print(f"[init] Fuseki eksplisit : {config.ENDPOINT_EXPLICIT}")
    print(f"[init] Fuseki reasoning : {config.ENDPOINT_REASONING}")
    INDEX.build()
    RAG = GraphRAG(INDEX)


def err(e, code=500):
    return jsonify({"error": f"{type(e).__name__}: {e}"}), code


@app.get("/")
def home():
    return send_from_directory("static", "index.html")


@app.get("/api/status")
def status():
    out = {"backend_vektor": INDEX.backend, "dokumen_terindeks": len(INDEX.docs),
           "llm": config.LLM_MODEL if config.ANTHROPIC_API_KEY else None, "contoh": CONTOH}
    for mode in ("explicit", "reasoning"):
        try:
            out[mode] = {"hidup": True, "triple": sc.count_triples(mode), "endpoint": sc.endpoint_for(mode)}
        except Exception as e:
            out[mode] = {"hidup": False, "error": str(e)[:160], "endpoint": sc.endpoint_for(mode)}
    return jsonify(out)


@app.post("/api/search")
def search():
    d = request.get_json(force=True, silent=True) or {}
    q = (d.get("pertanyaan") or "").strip()
    if not q:
        return err(ValueError("Pertanyaan kosong"), 400)
    try:
        return jsonify(RAG.ask(q, d.get("mode", "explicit"), int(d.get("k") or config.TOP_K)))
    except Exception as e:
        return err(e)


@app.get("/api/expand")
def expand():
    iri, mode = request.args.get("iri", ""), sc.normalize_mode(request.args.get("mode"))
    try:
        facts = RAG.expand(iri, mode, 30)
        nodes, edges = {}, []
        for f in facts:
            f["inferred"] = mode == "reasoning" and is_inferred(f["s"], f["p"], f["o"])
            f["s_label"] = f.get("s_label") or INDEX.label(f["s"])
            f["o_label"] = f.get("o_label") or INDEX.label(f["o"])
            f["p_label"] = pred_label(f["p"])
            for end in ("s", "o"):
                nodes.setdefault(f[end], {**RAG.node(f[end]), "label": f[end + "_label"][:42]})
            edges.append({"from": f["s"], "to": f["o"], "label": f["p_label"], "inferred": f["inferred"]})
        return jsonify({"nodes": list(nodes.values()), "edges": edges, "jumlah": len(facts)})
    except Exception as e:
        return err(e)


@app.get("/api/explain")
def explain():
    key = f"{request.args.get('s')}|{request.args.get('p')}|{request.args.get('o')}"
    meta = provenance().get(key)
    return jsonify({"inferred": meta is not None, **(meta or {"jenis": "eksplisit", "detail": {}})})


@app.get("/api/dashboard")
def dash():
    try:
        return jsonify(dashboard.build(request.args.get("mode", "explicit")))
    except Exception as e:
        return err(e)


@app.get("/api/verifikasi")
def verif():
    try:
        return jsonify(dashboard.run_verification())
    except Exception as e:
        return err(e)


if __name__ == "__main__":
    init()
    print(f"\n>>> Buka http://{config.HOST}:{config.PORT}\n")
    app.run(host=config.HOST, port=config.PORT, debug=False)
