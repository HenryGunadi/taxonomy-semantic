"""
semantic_index.py - Pencarian semantik (vektor) atas entitas graf.

  * Dokumen indeks = kelas T-Box (label + komentar + ex:search_terms)
                     + individu A-Box (label + tipe + label tetangga langsung)
  * Embedding      = SBERT multibahasa (paraphrase-multilingual-MiniLM-L12-v2, mendukung bahasa Indonesia)
  * Cadangan       = TF-IDF n-gram karakter bila sentence-transformers / model tidak tersedia
  * Embedding disimpan di .cache/ sehingga start berikutnya cepat.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

import numpy as np

import config
import sparql_client as sc


def humanize(name: str) -> str:
    """camelCase / snake_case -> kata biasa huruf kecil."""
    name = re.sub(r"([a-z])([A-Z])", r"\1 \2", name)
    return re.sub(r"[_\-]+", " ", name).strip()


@dataclass
class Doc:
    iri: str
    label: str
    tipe: str            # nama lokal kelas (untuk individu) / "Kelas" (untuk kelas)
    kind: str            # "class" | "individual"
    text: str = ""
    extra: dict = field(default_factory=dict)


class SemanticIndex:
    def __init__(self):
        self.docs: list[Doc] = []
        self.meta: dict[str, Doc] = {}
        self.backend = "belum dibangun"
        self._matrix = None
        self._model = None
        self._tfidf = None

    # ------------------------------------------------------------ ambil data
    def _load_docs(self):
        ex = config.EX
        docs: dict[str, Doc] = {}

        # 1) kelas T-Box (label, komentar) + sinonim ex:search_terms
        rows = sc.select(f"""
            SELECT ?c (SAMPLE(?l) AS ?label) (SAMPLE(?k) AS ?komentar)
            WHERE {{
              ?c a owl:Class . FILTER(STRSTARTS(STR(?c), "{ex}"))
              OPTIONAL {{ ?c rdfs:label ?l }}
              OPTIONAL {{ ?c rdfs:comment ?k }}
            }} GROUP BY ?c""", "explicit")
        terms: dict[str, list[str]] = {}
        for r in sc.select("SELECT DISTINCT ?c ?t WHERE { ?c ex:search_terms ?t }", "explicit"):
            terms.setdefault(r["c"], []).append(r["t"])
        for r in rows:
            iri = r["c"]
            label = r.get("label") or humanize(sc.local_name(iri))
            text = f"{label}. {r.get('komentar', '')} {'; '.join(terms.get(iri, []))}"
            docs[iri] = Doc(iri, label, "Kelas", "class", text)

        # 2) individu A-Box dan individu uji
        rows = sc.select(f"""
            SELECT ?s (SAMPLE(?l) AS ?label) (SAMPLE(?t) AS ?tipe)
            WHERE {{
              ?s a ?t .
              FILTER(isIRI(?s))
              FILTER(?t != owl:NamedIndividual && ?t != owl:Class && ?t != owl:ObjectProperty
                     && ?t != owl:DatatypeProperty && ?t != owl:Ontology)
              FILTER(STRSTARTS(STR(?s), "{config.ABOX}") || (STRSTARTS(STR(?s), "{ex}") && CONTAINS(STR(?s), "Uji_")))
              OPTIONAL {{ ?s rdfs:label ?l }}
            }} GROUP BY ?s""", "explicit")
        for r in rows:
            iri = r["s"]
            label = r.get("label") or humanize(sc.local_name(iri))
            docs[iri] = Doc(iri, label, sc.local_name(r["tipe"]), "individual", "")

        # 3) tetangga langsung -> konteks untuk teks dokumen individu
        rows = sc.select(f"""
            SELECT ?s ?p ?o (SAMPLE(?ol) AS ?olabel) WHERE {{
              ?s ?p ?o . FILTER(STRSTARTS(STR(?p), "{ex}") && isIRI(?o))
              OPTIONAL {{ ?o rdfs:label ?ol }}
            }} GROUP BY ?s ?p ?o""", "explicit")
        ctx: dict[str, list[str]] = {}
        for r in rows:
            d = docs.get(r["s"])
            if d is None or d.kind != "individual":
                continue
            ol = r.get("olabel") or humanize(sc.local_name(r["o"]))
            ctx.setdefault(r["s"], []).append(f"{humanize(sc.local_name(r['p']))} {ol}")
        for iri, d in docs.items():
            if d.kind == "individual":
                neigh = "; ".join(list(dict.fromkeys(ctx.get(iri, [])))[:10])
                d.text = f"{d.label}. {humanize(d.tipe)}. {neigh}"

        self.docs = list(docs.values())
        self.meta = docs

    # ------------------------------------------------------------ bangun indeks
    def build(self, force: bool = False):
        self._load_docs()
        texts = [d.text for d in self.docs]
        key = hashlib.sha1((config.SBERT_MODEL + "||" + "\n".join(texts)).encode("utf-8")).hexdigest()[:16]
        cache_file = config.CACHE_DIR / f"emb_{key}.npy"
        config.CACHE_DIR.mkdir(exist_ok=True)

        try:
            from sentence_transformers import SentenceTransformer
            self._model = SentenceTransformer(config.SBERT_MODEL)
            if cache_file.exists() and not force:
                self._matrix = np.load(cache_file)
            else:
                print(f"[index] meng-encode {len(texts)} dokumen dengan SBERT (sekali saja, lalu di-cache)...")
                self._matrix = self._model.encode(texts, batch_size=64, normalize_embeddings=True,
                                                  show_progress_bar=True).astype("float32")
                np.save(cache_file, self._matrix)
            self.backend = f"SBERT ({config.SBERT_MODEL.split('/')[-1]})"
        except Exception as e:  # paket tidak ada / model tak bisa diunduh
            print(f"[index] SBERT tidak tersedia ({type(e).__name__}: {str(e)[:120]}). Memakai TF-IDF cadangan.")
            from sklearn.feature_extraction.text import TfidfVectorizer
            self._tfidf = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True)
            self._matrix = self._tfidf.fit_transform(texts)
            self.backend = "TF-IDF n-gram karakter (cadangan)"
        print(f"[index] {len(self.docs)} dokumen terindeks - backend: {self.backend}")
        return self

    # ------------------------------------------------------------ cari
    def search(self, query: str, k: int = 6, kinds: tuple[str, ...] | None = None) -> list[tuple[Doc, float]]:
        if self._matrix is None:
            raise RuntimeError("Indeks belum dibangun")
        if self._model is not None:
            qv = self._model.encode([query], normalize_embeddings=True).astype("float32")[0]
            sims = self._matrix @ qv
        else:
            qv = self._tfidf.transform([query])
            sims = np.asarray((self._matrix @ qv.T).todense()).ravel()

        # dorongan leksikal kecil: token kueri yang muncul tepat pada teks dokumen
        toks = [t for t in re.findall(r"\w+", query.lower()) if len(t) > 2]
        if toks:
            boost = np.array([sum(t in d.text.lower() for t in toks) / len(toks) for d in self.docs])
            sims = sims + 0.12 * boost

        order = np.argsort(-sims)
        out = []
        for i in order:
            d = self.docs[i]
            if kinds and d.kind not in kinds:
                continue
            out.append((d, float(sims[i])))
            if len(out) >= k:
                break
        return out

    def label(self, iri: str) -> str:
        d = self.meta.get(iri)
        return d.label if d else humanize(sc.local_name(iri))

    def tipe(self, iri: str) -> str:
        d = self.meta.get(iri)
        return d.tipe if d else "Eksternal"
