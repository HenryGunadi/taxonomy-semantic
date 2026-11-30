"""
Live demo (Tahap 2): raw putusan paragraph -> NER (model + rules) -> Entity Resolution (registry + SBERT cosine)
-> Relation Extraction (SBERT cosine) -> clean RDF Turtle A-Box.

Everything domain-specific is LOADED FROM YOUR OWN OUTPUT (part12_outputs.pkl), not hard-coded:
registry (aliases, canonical, ids), label2class, pred2prop, EX_NS/ABOX_NS, id prefixes, doc-scoped labels,
predicate type-signatures, rule-based doc->entity predicates, RE threshold (min SBERT score in your triples).

pip install flask pandas numpy rdflib sentence-transformers transformers torch
python demo_app.py --data part12_outputs.pkl --triples triples_candidates.csv \
       --ner-model <HF NER model> --sbert-model <SBERT model>        # then open http://localhost:5000
python demo_app.py ... --text "raw paragraph" --out data_abox.ttl    # CLI mode
"""
import argparse, ast, hashlib, os, pickle, re
import numpy as np, pandas as pd
from flask import Flask, request, jsonify, Response
from rdflib import Graph, Namespace, URIRef, Literal, RDF, RDFS

# ---- the ONLY things not recoverable from your files (set to what your notebook used) ----
NER_MODEL = "cahya/NusaBert-ner-v1.3"   # INFERRED from your tag set (CRD/DAT/EVT/...); verify against your notebook
SBERT_MODEL = "paraphrase-multilingual-MiniLM-L12-v2"  # NOT in the files; replace with your notebook's model
# ---- tunables, defaults taken from your data ----
ER_THRESHOLD = 0.85   # lowest SBERT ER score in ner_entities_resolved.csv (sbert_cluster min = 0.851)
MAX_GAP_WORDS = 30    # window between two entities (your evidence windows: median 8, 75% <= 11 words)
CENTROID_N = 60       # evidence examples per predicate used as SBERT prototype
SBERT_ER_LABELS = {"JENIS_HAK", "LEMBAGA", "ORGANISASI", "PERSON", "LOKASI"}
LITERAL_LABELS = {"LUAS", "NILAI_UANG", "TANGGAL"}
PRED_OVERRIDE = {}  # e.g. {"menyebutPasal": "http://example.org/hukumtanah#menyebutPasal"} -- see note: pred2prop in your pkl has odd mappings
MODEL_LABEL_MAP = {"ORG": "ORGANISASI", "PER": "PERSON", "LOC": "LOKASI", "GPE": "LOKASI"}
DOC_PRED = {"NO_PUTUSAN": "hasNomorPutusan", "LEMBAGA": "diputusOleh", "PERAN": "melibatkanPeran", "JENIS_HAK": "membahasHak",
            "OBJEK_TANAH": "membahasObjek", "PASAL": "menyebutPasal", "UU": "menyebutUndangUndang"}  # = your rule triples

BULAN = "januari|februari|maret|april|mei|juni|juli|agustus|september|oktober|november|desember"
RULES = [  # regex rules on normalized text (patterns inferred from mentions in your ner_log.txt)
    ("UU", r"(?:undang undang|uu)(?: republik indonesia)? (?:nomor|no) \d+ tahun \d{4}(?: tentang(?: [a-z]+){1,8})?"),
    ("PASAL", r"pasal \d+(?: ayat \d+)?(?: huruf [a-z])?(?: (?:kuhp|kuhap))?"),
    ("NO_PUTUSAN", r"nomor \d+(?: [a-z]{1,5}){1,4} \d{4}(?: p[a-z]{1,4}(?: [a-z]{2,6})?)?"),
    ("NILAI_UANG", r"rp \d+(?: \d{3})*"),
    ("LUAS", r"\d+(?: \d+)* (?:hektar|ha|meter persegi|m2)\b"),
    ("TANGGAL", rf"\d{{1,2}} (?:{BULAN}) \d{{4}}"),
    ("LEMBAGA", r"(?:pengadilan (?:negeri|tinggi|agama|tata usaha negara|tipikor)|mahkamah agung)(?: [a-z]+)?"),
]
norm_text = lambda s: re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", s.lower())).strip()
slug = lambda s: re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


class Enc:
    """SBERT wrapper (normalized embeddings -> dot product == cosine). DEMO_STUB=1 uses a hash encoder for plumbing tests."""
    def __init__(self, name):
        self.stub = os.environ.get("DEMO_STUB") == "1"
        if not self.stub:
            from sentence_transformers import SentenceTransformer
            self.m = SentenceTransformer(name)
    def __call__(self, texts):
        if self.stub:
            out = np.zeros((len(texts), 256), dtype="float32")
            for i, t in enumerate(texts):
                for w in set(t.split()): out[i, int(hashlib.md5(w.encode()).hexdigest(), 16) % 256] += 1
            return out / np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-9)
        return self.m.encode(list(texts), normalize_embeddings=True, batch_size=64, show_progress_bar=False)


class Pipeline:
    def __init__(self, pkl, triples_csv, ner_model, sbert_model):
        d = pickle.load(open(pkl, "rb"))
        self.reg, self.l2c, self.p2p = d["df_registry"], d["label2class"], d["pred2prop"]
        self.EX, self.AB = Namespace(d["EX_NS"]), Namespace(d["ABOX_NS"])
        self.prefix = {l: g.entity_id.iloc[0].split("_")[0] for l, g in self.reg.groupby("label")}
        self.scoped = set(self.reg[self.reg.doc_scoped].label)
        lab = dict(zip(self.reg.entity_id, self.reg.label))
        t = d["df_triples"] if triples_csv is None else pd.read_csv(triples_csv)
        t = t[t.method == "sbert"].copy()
        t["sl"], t["ol"] = t.subject.map(lab), t.object.map(lab)
        self.sig = {(r.sl, r.ol, r.predicate) for r in t.dropna(subset=["sl", "ol"]).drop_duplicates(["sl", "ol", "predicate"]).itertuples()}
        self.re_th = float(t.score.min())
        self.enc = Enc(sbert_model)
        # SBERT prototypes per predicate = centroid of your own evidence windows
        self.pnames, cents = [], []
        for p, g in t.groupby("predicate"):
            ev = g.evidence.dropna().drop_duplicates()
            e = self.enc(ev.sample(min(CENTROID_N, len(ev)), random_state=0).tolist()).mean(0)
            self.pnames.append(p); cents.append(e / np.linalg.norm(e))
        self.cent = np.vstack(cents)
        # registry lookups
        self.alias, self.canon_of, self.by_label = {}, {}, {}
        for r in self.reg.itertuples():
            al = r.aliases if isinstance(r.aliases, list) else ast.literal_eval(r.aliases)
            for a in set(al) | {norm_text(r.canonical)}:
                (self.canon_of if r.label in self.scoped else self.alias).setdefault((r.label, a), r.entity_id if r.label not in self.scoped else r.canonical)
            if r.label not in self.scoped: self.by_label.setdefault(r.label, []).append((r.entity_id, r.canonical))
        self.emb = {}
        gaz = {}
        for (l, a) in list(self.alias) + list(self.canon_of):
            if l in {"JENIS_HAK", "OBJEK_TANAH", "PERAN", "LEMBAGA"} and len(a) >= 3: gaz.setdefault(l, set()).add(a)
        self.gaz = [(l, re.compile(r"\b(?:" + "|".join(sorted(map(re.escape, s), key=len, reverse=True)) + r")\b")) for l, s in gaz.items()]
        self.ner = None
        if os.environ.get("DEMO_STUB") != "1":
            from transformers import pipeline
            self.ner = pipeline("token-classification", model=ner_model, aggregation_strategy="simple")
        print(f"[ready] registry={len(self.reg)} predicates={len(self.pnames)} RE threshold={self.re_th:.2f} ER threshold={ER_THRESHOLD}")

    # ---- 1. NER (rules/gazetteer first, then model for non-overlapping spans) ----
    def ner_spans(self, text):
        sp = [(m.start(), m.end(), l, "rule") for l, rx in RULES for m in re.finditer(rx, text)]
        sp += [(m.start(), m.end(), l, "gazetteer") for l, rx in self.gaz for m in re.finditer(rx, text)]
        if self.ner:
            for e in self.ner(text):
                l = MODEL_LABEL_MAP.get(e["entity_group"], e["entity_group"])
                if l in self.l2c: sp.append((e["start"], e["end"], l, "model"))
        prio = {"rule": 0, "gazetteer": 1, "model": 2}
        sp.sort(key=lambda s: (prio[s[3]], -(s[1] - s[0]), s[0])); keep = []
        for s in sp:
            if not any(s[0] < k[1] and k[0] < s[1] for k in keep): keep.append(s)
        return sorted(keep)

    # ---- 2. Entity Resolution ----
    def resolve(self, label, mention, doc8):
        pre = self.prefix.get(label, label.title())
        if label in self.scoped:
            c = self.canon_of.get((label, mention), mention)
            return f"{pre}_{slug(c)}_{doc8}", c, "doc_scoped", 1.0
        if (label, mention) in self.alias:
            eid = self.alias[(label, mention)]
            return eid, dict(self.by_label[label])[eid], "alias_exact", 1.0
        if label in SBERT_ER_LABELS and label in self.by_label:
            if label not in self.emb: self.emb[label] = self.enc([norm_text(c) for _, c in self.by_label[label]])
            sims = self.emb[label] @ self.enc([mention])[0]; i = int(sims.argmax())
            if sims[i] >= ER_THRESHOLD:
                return self.by_label[label][i][0], self.by_label[label][i][1], "sbert_canonical", round(float(sims[i]), 3)
        return f"{pre}_{slug(mention)}", mention, "new", 1.0

    # ---- full run ----
    def run(self, raw):
        text = norm_text(raw); doc = hashlib.md5(text.encode()).hexdigest(); doc8, docid = doc[:8], "Putusan_" + doc[:12]
        ents = []
        for s, e, l, src in self.ner_spans(text):
            m = text[s:e]; eid, canon, how, sc = self.resolve(l, m, doc8)
            ents.append(dict(start=s, end=e, mention=m, label=l, source=src, id=eid, canonical=canon, er_method=how, er_score=sc))
        trip = []
        for p, l in [(DOC_PRED[x], x) for x in DOC_PRED]:
            for eid in dict.fromkeys(e["id"] for e in ents if e["label"] == l):
                trip.append(dict(s=docid, p=p, o=eid, score=1.0, method="rule", evidence=""))
        for i in range(len(ents)):
            for j in range(i + 1, min(len(ents), i + 12)):
                a, b = ents[i], ents[j]
                ev = text[a["start"]:b["end"]]
                if a["id"] == b["id"] or len(ev.split()) > MAX_GAP_WORDS: continue
                v = self.enc([ev])[0]; sims = self.cent @ v
                for s_, o_ in ((a, b), (b, a)):
                    cand = [(float(sims[k]), p) for k, p in enumerate(self.pnames) if (s_["label"], o_["label"], p) in self.sig]
                    if cand and max(cand)[0] >= self.re_th:
                        sc, p = max(cand)
                        trip.append(dict(s=s_["id"], p=p, o=o_["id"], score=round(sc, 3), method="sbert", evidence=ev))
        seen, clean = set(), []
        for t in trip:
            k = (t["s"], t["p"], t["o"])
            if k not in seen: seen.add(k); clean.append(t)
        g = Graph(); g.bind("ex", self.EX); g.bind("abox", self.AB); g.bind("rdfs", RDFS)
        info = {e["id"]: e for e in ents}
        g.add((self.AB[docid], RDF.type, self.EX["PutusanPidana"])); g.add((self.AB[docid], RDFS.label, Literal(docid)))
        for e in info.values():
            cls = self.l2c.get(e["label"])
            if cls and cls != "LITERAL":
                g.add((self.AB[e["id"]], RDF.type, URIRef(cls))); g.add((self.AB[e["id"]], RDFS.label, Literal(e["canonical"])))
        for t in clean:
            o = info.get(t["o"])
            obj = Literal(o["canonical"]) if o and self.l2c.get(o["label"]) == "LITERAL" else self.AB[t["o"]]
            g.add((self.AB[t["s"]], URIRef(PRED_OVERRIDE.get(t["p"], self.p2p[t["p"]])), obj))
        lbl = lambda x: info[x]["canonical"] if x in info else x
        for t in clean: t["s_label"], t["o_label"] = lbl(t["s"]), lbl(t["o"])
        return dict(normalized=text, entities=ents, triples=clean, turtle=g.serialize(format="turtle"),
                    n_triples=len(g))


SAMPLE = ("Bahwa Terdakwa Sutrisno bin Karto telah menjual sebidang tanah seluas 2 hektar yang terletak di Kabupaten Sidoarjo "
          "dengan Sertifikat Hak Milik kepada Saksi Karyono seharga Rp 200.000.000 pada tanggal 27 Desember 2013, "
          "perbuatan mana diatur dalam Pasal 378 KUHP sebagaimana Putusan Pengadilan Negeri Sidoarjo Nomor 29 Pdt G 2012 PN Sda.")
HTML = """<!doctype html><meta charset=utf-8><title>Text to RDF demo</title>
<style>body{font-family:system-ui;margin:2rem auto;max-width:1100px;padding:0 1rem}textarea{width:100%;height:140px;font-size:15px;padding:8px}
button{padding:8px 18px;font-size:15px;cursor:pointer}table{border-collapse:collapse;width:100%;margin:6px 0 18px;font-size:13px}
td,th{border:1px solid #ccc;padding:4px 8px;text-align:left}th{background:#f0f0f0}pre{background:#111;color:#8f8;padding:12px;overflow:auto;border-radius:6px;max-height:420px}
.b{font-size:12px;background:#eef;border-radius:4px;padding:1px 6px}</style>
<h2>Raw text &rarr; NER &rarr; SBERT resolution &rarr; clean RDF</h2>
<textarea id=t></textarea><br><button onclick=go()>Extract</button> <button onclick=dl()>Download data_abox.ttl</button> <span id=s></span>
<h3>0. Normalized text</h3><div id=n></div><h3>1-2. Entities (NER + Entity Resolution)</h3><div id=e></div>
<h3>3. Relations (SBERT cosine)</h3><div id=r></div><h3>4. RDF Turtle (A-Box)</h3><pre id=ttl></pre>
<script>let ttl="";t.value=__SAMPLE__;const x=s=>String(s).replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
const tb=(h,r)=>'<table><tr>'+h.map(a=>'<th>'+a+'</th>').join('')+'</tr>'+r.map(q=>'<tr>'+q.map(a=>'<td>'+a+'</td>').join('')+'</tr>').join('')+'</table>';
async function go(){s.textContent='running...';const d=await(await fetch('/api/extract',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:t.value})})).json();
if(d.error){s.textContent=d.error;return}s.textContent=d.entities.length+' entities, '+d.n_triples+' RDF triples';n.textContent=d.normalized;
e.innerHTML=tb(['Mention','Label','Source','Resolved entity','ER method','Cosine'],d.entities.map(a=>[x(a.mention),a.label,'<span class=b>'+a.source+'</span>',x(a.canonical)+' <small>'+x(a.id)+'</small>',a.er_method,a.er_score]));
r.innerHTML=d.triples.length?tb(['Subject','Predicate','Object','Cosine','Method','Evidence'],d.triples.map(a=>[x(a.s_label),a.p,x(a.o_label),a.score,a.method,x(a.evidence)])):'<i>none</i>';
ttl=d.turtle;document.getElementById('ttl').textContent=ttl}
function dl(){const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([ttl]));a.download='data_abox.ttl';a.click()}</script>"""
app, P = Flask(__name__), None
@app.get("/")
def index(): return Response(HTML.replace("__SAMPLE__", __import__("json").dumps(SAMPLE)), mimetype="text/html")
@app.post("/api/extract")
def extract():
    tx = (request.get_json(silent=True) or {}).get("text", "").strip()
    return jsonify(P.run(tx)) if tx else jsonify(error="Empty text")

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="part12_outputs.pkl"); ap.add_argument("--triples", default=None)
    ap.add_argument("--ner-model", default=NER_MODEL); ap.add_argument("--sbert-model", default=SBERT_MODEL)
    ap.add_argument("--text"); ap.add_argument("--out"); ap.add_argument("--port", type=int, default=5000)
    a = ap.parse_args()
    P = Pipeline(a.data, a.triples, a.ner_model, a.sbert_model)
    if a.text:
        r = P.run(a.text); print(r["turtle"])
        if a.out: open(a.out, "w", encoding="utf-8").write(r["turtle"])
    else: app.run(host="0.0.0.0", port=a.port)