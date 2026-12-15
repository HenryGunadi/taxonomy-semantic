"""
graphrag.py - GraphRAG: pencarian vektor (SBERT) + ekspansi graf SPARQL + jawaban berbasis fakta.

Alur:  pertanyaan -> top-k entitas (SBERT) -> ekspansi 1-hop lewat SPARQL (mode eksplisit / reasoning)
       -> daftar fakta ber-ID [F1..Fn] -> jawaban (templat atau LLM, hanya dari fakta) + subgraf Vis.js
"""
from __future__ import annotations

import json
from collections import Counter, defaultdict

import requests

import config
import sparql_client as sc
from semantic_index import SemanticIndex, humanize

RDF_TYPE = "http://www.w3.org/1999/02/22-rdf-syntax-ns#type"
RDFS_LABEL = "http://www.w3.org/2000/01/rdf-schema#label"
SKIP_TYPES = {"http://www.w3.org/2002/07/owl#NamedIndividual", "http://www.w3.org/2000/01/rdf-schema#Resource"}

_prov = None


def provenance() -> dict:
    """Provenance hasil penalaran (dibuat oleh setup_fuseki.py / reasoner.py)."""
    global _prov
    if _prov is None:
        try:
            with open(config.PROVENANCE_JSON, encoding="utf-8") as f:
                _prov = json.load(f)
        except FileNotFoundError:
            _prov = {}
    return _prov


def is_inferred(s, p, o) -> bool:
    return f"{s}|{p}|{o}" in provenance()


def pred_label(p: str) -> str:
    if p == RDF_TYPE:
        return "adalah"
    if p.endswith("subClassOf"):
        return "subkelas dari"
    if p.endswith("subPropertyOf"):
        return "subproperti dari"
    return humanize(sc.local_name(p)).lower()


class GraphRAG:
    def __init__(self, index: SemanticIndex):
        self.idx = index

    # ------------------------------------------------------------ ekspansi
    def expand(self, iri: str, mode: str, limit: int | None = None) -> list[dict]:
        """Fakta 1-hop (keluar + masuk) suatu simpul."""
        limit = limit or config.MAX_FACTS_PER_NODE
        iri = sc.esc(iri)
        facts = []
        out = sc.select(f"""
            SELECT ?p ?o (SAMPLE(?ol) AS ?olabel) WHERE {{
              <{iri}> ?p ?o . FILTER(?p != rdfs:label && ?p != rdfs:comment && ?p != ex:search_terms)
              OPTIONAL {{ ?o rdfs:label ?ol }}
            }} GROUP BY ?p ?o LIMIT {limit * 2}""", mode)
        for r in out:
            if r["o"] in SKIP_TYPES:
                continue
            facts.append({"s": iri, "p": r["p"], "o": r["o"], "o_label": r.get("olabel"), "arah": "keluar"})
        inc = sc.select(f"""
            SELECT ?s ?p (SAMPLE(?sl) AS ?slabel) WHERE {{
              ?s ?p <{iri}> . FILTER(?p != rdf:type)
              OPTIONAL {{ ?s rdfs:label ?sl }}
            }} GROUP BY ?s ?p LIMIT {limit}""", mode)
        for r in inc:
            facts.append({"s": r["s"], "p": r["p"], "o": iri, "s_label": r.get("slabel"), "arah": "masuk"})
        return facts

    def class_info(self, iri: str, mode: str) -> dict:
        iri = sc.esc(iri)
        n = sc.select(f"SELECT (COUNT(DISTINCT ?x) AS ?n) WHERE {{ ?x rdf:type <{iri}> }}", mode)
        sample = sc.select(f"""SELECT ?x (SAMPLE(?l) AS ?label) WHERE {{ ?x rdf:type <{iri}> .
            OPTIONAL {{ ?x rdfs:label ?l }} }} GROUP BY ?x LIMIT 8""", mode)
        subs = sc.select(f"""SELECT DISTINCT ?c (SAMPLE(?l) AS ?label) WHERE {{ ?c rdfs:subClassOf <{iri}> .
            FILTER(?c != <{iri}>) OPTIONAL {{ ?c rdfs:label ?l }} }} GROUP BY ?c LIMIT 15""", mode)
        return {"jumlah_instans": int(n[0]["n"]) if n else 0, "contoh": sample, "subkelas": subs}

    def count_facts(self, iris: list[str], mode: str) -> dict:
        """Jumlah triple yang menyentuh tiap simpul - untuk perbandingan mode."""
        if not iris:
            return {}
        vals = " ".join(f"<{sc.esc(i)}>" for i in iris)
        rows = sc.select(f"""SELECT ?x (COUNT(*) AS ?n) WHERE {{ VALUES ?x {{ {vals} }}
            {{ ?x ?p ?o }} UNION {{ ?s ?p ?x }} }} GROUP BY ?x""", mode)
        return {r["x"]: int(r["n"]) for r in rows}

    # ------------------------------------------------------------ pipeline utama
    def ask(self, question: str, mode: str = "explicit", k: int | None = None) -> dict:
        mode = sc.normalize_mode(mode)
        k = k or config.TOP_K
        hits = self.idx.search(question, k)
        seeds = [{"iri": d.iri, "label": d.label, "tipe": d.tipe, "kind": d.kind, "skor": round(s, 3)}
                 for d, s in hits]

        facts, class_blocks = [], []
        for d, _ in hits:
            if d.kind == "class":
                class_blocks.append({"iri": d.iri, "label": d.label,
                                     "explicit": self.class_info(d.iri, "explicit"),
                                     "aktif": self.class_info(d.iri, mode)})
            facts.extend(self.expand(d.iri, mode))

        # dedup + penomoran + penanda hasil inferensi
        seen, uniq = set(), []
        for f in facts:
            key = (f["s"], f["p"], f["o"])
            if key in seen:
                continue
            seen.add(key)
            f["inferred"] = mode == "reasoning" and is_inferred(*key)
            f["s_label"] = f.get("s_label") or self.idx.label(f["s"])
            f["o_label"] = f.get("o_label") or self.idx.label(f["o"])
            f["p_label"] = pred_label(f["p"])
            uniq.append(f)
        for i, f in enumerate(uniq, 1):
            f["id"] = f"F{i}"

        graph = self._to_graph(uniq, {s["iri"] for s in seeds}, class_blocks)
        cmp_e = self.count_facts([s["iri"] for s in seeds], "explicit")
        cmp_r = self.count_facts([s["iri"] for s in seeds], "reasoning")
        compare = {"explicit": sum(cmp_e.values()), "reasoning": sum(cmp_r.values()),
                   "per_simpul": [{"label": s["label"], "explicit": cmp_e.get(s["iri"], 0),
                                   "reasoning": cmp_r.get(s["iri"], 0)} for s in seeds]}

        answer, answer_by = self._answer(question, mode, seeds, uniq, class_blocks)
        return {"pertanyaan": question, "mode": mode, "seeds": seeds, "fakta": uniq[:150],
                "jumlah_fakta": len(uniq), "jumlah_inferensi": sum(f["inferred"] for f in uniq),
                "kelas": class_blocks, "jawaban": answer, "dijawab_oleh": answer_by,
                "graf": graph, "rekomendasi": self._recommend(uniq, mode, class_blocks), "perbandingan": compare,
                "backend_vektor": self.idx.backend}

    # ------------------------------------------------------------ graf Vis.js
    def node(self, iri: str, seed: bool = False, is_class: bool = False) -> dict:
        return {"id": iri, "label": self.idx.label(iri)[:42], "title": iri, "group": "Kelas" if is_class else self.idx.tipe(iri),
                "seed": seed}

    def _to_graph(self, facts, seed_ids, class_blocks) -> dict:
        class_iris = {c["iri"] for c in class_blocks} | {d.iri for d in self.idx.docs if d.kind == "class"}
        nodes, edges = {}, []
        for f in facts[:120]:
            for end in ("s", "o"):
                iri = f[end]
                if iri not in nodes:
                    nodes[iri] = self.node(iri, iri in seed_ids, iri in class_iris)
                    nodes[iri]["label"] = (f[end + "_label"] or nodes[iri]["label"])[:42]
            edges.append({"from": f["s"], "to": f["o"], "label": f["p_label"], "inferred": f["inferred"],
                          "fid": f["id"]})
        # contoh instans kelas -> simpul tambahan
        for c in class_blocks:
            nodes.setdefault(c["iri"], self.node(c["iri"], True, True))
            for x in c["aktif"]["contoh"][:6]:
                nodes.setdefault(x["x"], self.node(x["x"]))
                if x.get("label"):
                    nodes[x["x"]]["label"] = x["label"][:42]
                edges.append({"from": x["x"], "to": c["iri"], "label": "adalah",
                              "inferred": False, "fid": ""})
        return {"nodes": list(nodes.values()), "edges": edges}

    # ------------------------------------------------------------ rekomendasi
    def _recommend(self, facts, mode, class_blocks=()) -> list[dict]:
        rec = []
        for c in class_blocks:
            e, a = c["explicit"]["jumlah_instans"], c["aktif"]["jumlah_instans"]
            if mode == "reasoning" and a > e and a <= 50:
                rec.append({"judul": f"Instans “{c['label']}” hasil penalaran",
                            "isi": [x.get("label") or sc.local_name(x["x"]) for x in c["aktif"]["contoh"][:6]],
                            "catatan": f"{a - e} instans baru dibanding fakta eksplisit."})
        status = [f for f in facts if f["p"] == RDF_TYPE and f["inferred"] and "Pertanahan" in f["o"]]
        if status:
            rec.append({"judul": "Status hasil penalaran",
                        "isi": [f"{f['s_label']} → {f['o_label']}" for f in status[:6]],
                        "catatan": "Disimpulkan otomatis oleh aturan SWRL (klik fakta untuk melihat alurnya)."})
        groups = defaultdict(Counter)
        for f in facts:
            if f["p"] == RDF_TYPE:
                continue
            other_iri, other_label = (f["o"], f["o_label"]) if f["arah"] == "keluar" else (f["s"], f["s_label"])
            groups[self.idx.tipe(other_iri)][other_label] += 1
        names = {"HakAtasTanah": "Jenis hak atas tanah terkait", "KabupatenKota": "Wilayah terkait",
                 "UndangUndang": "Dasar hukum terkait", "PeraturanPerundangan": "Peraturan terkait",
                 "PutusanPidana": "Putusan terkait", "Lembaga": "Lembaga terkait",
                 "SengketaKepemilikanTanah": "Sengketa/objek tanah terkait", "PihakBerperkara": "Pihak terkait"}
        for tipe, title in names.items():
            if groups.get(tipe):
                rec.append({"judul": title, "isi": [f"{l} ({n}×)" if n > 1 else l
                                                   for l, n in groups[tipe].most_common(5)]})
        return rec

    # ------------------------------------------------------------ jawaban
    def _answer(self, q, mode, seeds, facts, class_blocks):
        if not facts and not class_blocks:
            return "Tidak ada fakta yang relevan ditemukan di graf pengetahuan untuk pertanyaan ini.", "templat"
        if config.ANTHROPIC_API_KEY:
            try:
                return self._llm_answer(q, mode, facts, class_blocks), f"LLM ({config.LLM_MODEL}) - dibatasi fakta graf"
            except Exception as e:
                print("[llm] gagal, pakai templat:", e)
        return self._template_answer(mode, seeds, facts, class_blocks), "templat (tanpa LLM)"

    def _template_answer(self, mode, seeds, facts, class_blocks) -> str:
        m = "DENGAN reasoning" if mode == "reasoning" else "TANPA reasoning (hanya fakta eksplisit)"
        lines = [f"Berdasarkan graf pengetahuan ({m}), ditemukan {len(seeds)} entitas yang paling relevan."]
        for c in class_blocks:
            e, a = c["explicit"]["jumlah_instans"], c["aktif"]["jumlah_instans"]
            lines.append(f"Kelas “{c['label']}” memiliki {a} instans pada mode ini "
                         f"(eksplisit saja: {e}).")
        by_seed = defaultdict(list)
        for f in facts:
            key = f["s"] if f["arah"] == "keluar" else f["o"]
            by_seed[key].append(f)
        for s in seeds:
            if s["kind"] != "individual" or not by_seed.get(s["iri"]):
                continue
            fs = by_seed[s["iri"]][:4]
            frag = "; ".join(f"{pred_label(f['p'])} {f['o_label'] if f['arah']=='keluar' else f['s_label']} [{f['id']}]"
                             for f in fs)
            lines.append(f"{s['label']} ({humanize(s['tipe'])}): {frag}.")
        n_inf = sum(f["inferred"] for f in facts)
        if mode == "reasoning":
            lines.append(f"{n_inf} dari {len(facts)} fakta merupakan hasil penalaran (garis putus-putus pada graf).")
        return "\n".join(lines)

    def _llm_answer(self, q, mode, facts, class_blocks) -> str:
        ctx = "\n".join(f"[{f['id']}] {f['s_label']} —{f['p_label']}→ {f['o_label']}"
                        + (" (hasil penalaran)" if f["inferred"] else "") for f in facts[:80])
        ctx += "".join(f"\n[KELAS] {c['label']}: {c['aktif']['jumlah_instans']} instans" for c in class_blocks)
        system = ("Kamu asisten bantuan hukum pertanahan. Jawab dalam bahasa Indonesia, singkat dan jelas. "
                  "Gunakan HANYA fakta pada KONTEKS. Sebutkan rujukan fakta seperti [F3]. Jika konteks tidak "
                  "memuat jawabannya, katakan bahwa data tidak tersedia. Jangan menambah fakta, pasal, atau angka sendiri. "
                  "Ini bukan nasihat hukum.")
        r = requests.post("https://api.anthropic.com/v1/messages", timeout=60,
                          headers={"x-api-key": config.ANTHROPIC_API_KEY, "anthropic-version": "2023-06-01",
                                   "content-type": "application/json"},
                          json={"model": config.LLM_MODEL, "max_tokens": 700, "system": system,
                                "messages": [{"role": "user", "content": f"KONTEKS:\n{ctx}\n\nPERTANYAAN: {q}"}]})
        r.raise_for_status()
        return "".join(b.get("text", "") for b in r.json()["content"])
