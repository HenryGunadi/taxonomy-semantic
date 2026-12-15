"""
reasoner.py - Mesin penalaran (materialisasi) untuk Tahap 5.

Fuseki/Jena tidak menjalankan SWRL, sehingga aturan SWRL dari
ontology_tahap4_demo.ttl dieksekusi di sini dengan forward chaining,
bersama entailment RDFS/OWL yang relevan:

  - rdfs:subClassOf          (transitif, lalu propagasi rdf:type)
  - rdfs:subPropertyOf       (propagasi triple ke properti induk)
  - owl:inverseOf            (triple kebalikan)
  - owl:TransitiveProperty   (penutup transitif)
  - rdfs:domain / rdfs:range (opsional, default MATI - lihat config.py)
  - swrl:Imp                 (aturan SWRL: ClassAtom, IndividualPropertyAtom)

Hasil: himpunan triple BARU (implisit) + provenance (alasan/pengikatan variabel).

Dipakai oleh setup_fuseki.py, dan bisa dijalankan sendiri:
    python reasoner.py
"""
from __future__ import annotations

import json
import time
from collections import defaultdict

from rdflib import BNode, Graph, Literal, Namespace, URIRef
from rdflib.namespace import OWL, RDF, RDFS
from rdflib.collection import Collection

import config

SWRL = Namespace("http://www.w3.org/2003/11/swrl#")


def short(term) -> str:
    """Nama pendek untuk ditampilkan di provenance."""
    s = str(term)
    for sep in ("#", "/"):
        if sep in s:
            s = s.rsplit(sep, 1)[-1]
    return s


class Reasoner:
    def __init__(self, graph: Graph, infer_domain_range: bool = False):
        self.g = graph
        self.infer_domain_range = infer_domain_range
        self.triples: set = set()                    # semua triple (eksplisit + implisit)
        self.by_p = defaultdict(set)                 # p -> {(s, o)}
        self.by_ps = defaultdict(set)                # (p, s) -> {o}
        self.by_po = defaultdict(set)                # (p, o) -> {s}
        self.inferred: dict = {}                     # (s,p,o) -> {"jenis":..., "detail":...}
        self.rules: list = []

        for t in graph:
            self._index(*t)

    # ----------------------------------------------------------- indeks
    def _index(self, s, p, o):
        self.triples.add((s, p, o))
        self.by_p[p].add((s, o))
        self.by_ps[(p, s)].add(o)
        self.by_po[(p, o)].add(s)

    def add(self, s, p, o, jenis: str, detail: dict | None = None) -> bool:
        if (s, p, o) in self.triples:
            return False
        if isinstance(s, Literal):
            return False
        self._index(s, p, o)
        self.inferred[(s, p, o)] = {"jenis": jenis, "detail": detail or {}}
        return True

    # ----------------------------------------------------------- utilitas
    def _closure(self, prop):
        """Penutup transitif dari pasangan (a prop b) -> dict a -> {semua leluhur}."""
        direct = defaultdict(set)
        for a, b in self.by_p[prop]:
            direct[a].add(b)
        up = {}
        for a in list(direct):
            seen, stack = set(), list(direct[a])
            while stack:
                x = stack.pop()
                if x in seen:
                    continue
                seen.add(x)
                stack.extend(direct.get(x, ()))
            up[a] = seen
        return up

    # ----------------------------------------------------------- aturan RDFS/OWL
    def _rdfs_subclass(self) -> int:
        n = 0
        supers = self._closure(RDFS.subClassOf)
        for c, sups in supers.items():
            for sup in sups:
                n += self.add(c, RDFS.subClassOf, sup, "RDFS", {"aturan": "subClassOf transitif"})
        for x, c in list(self.by_p[RDF.type]):
            for sup in supers.get(c, ()):
                n += self.add(x, RDF.type, sup, "RDFS",
                              {"aturan": "subClassOf", "dari_kelas": short(c), "ke_kelas": short(sup)})
        return n

    def _rdfs_subproperty(self) -> int:
        n = 0
        supers = self._closure(RDFS.subPropertyOf)
        for p, sups in supers.items():
            for sup in sups:
                for s, o in list(self.by_p[p]):
                    n += self.add(s, sup, o, "RDFS",
                                  {"aturan": "subPropertyOf", "dari_properti": short(p), "ke_properti": short(sup)})
        return n

    def _owl_inverse(self) -> int:
        n = 0
        pairs = set(self.g.subject_objects(OWL.inverseOf))
        pairs |= {(b, a) for a, b in pairs}
        for p, q in pairs:
            for s, o in list(self.by_p[p]):
                if not isinstance(o, Literal):
                    n += self.add(o, q, s, "OWL",
                                  {"aturan": "inverseOf", "dari_properti": short(p), "ke_properti": short(q)})
        return n

    def _owl_transitive(self) -> int:
        n = 0
        for p in set(self.g.subjects(RDF.type, OWL.TransitiveProperty)):
            direct = defaultdict(set)
            for a, b in self.by_p[p]:
                if not isinstance(b, Literal):
                    direct[a].add(b)
            for a in list(direct):
                seen, stack = set(), list(direct[a])
                while stack:
                    x = stack.pop()
                    if x in seen:
                        continue
                    seen.add(x)
                    stack.extend(direct.get(x, ()))
                for b in seen:
                    n += self.add(a, p, b, "OWL", {"aturan": "TransitiveProperty", "properti": short(p)})
        return n

    def _domain_range(self) -> int:
        n = 0
        for p, dom in self.g.subject_objects(RDFS.domain):
            for s, _ in list(self.by_p[p]):
                n += self.add(s, RDF.type, dom, "RDFS", {"aturan": "domain", "properti": short(p)})
        for p, rng in self.g.subject_objects(RDFS.range):
            for _, o in list(self.by_p[p]):
                if not isinstance(o, Literal):
                    n += self.add(o, RDF.type, rng, "RDFS", {"aturan": "range", "properti": short(p)})
        return n

    # ----------------------------------------------------------- SWRL
    def load_rules(self):
        """Parse swrl:Imp dari graf menjadi struktur Python."""
        variables = {s for s in self.g.subjects(RDF.type, SWRL.Variable)}

        def parse_arg(a):
            return ("var", short(a)) if (a in variables or str(a).startswith("urn:swrl:var#")) else ("ind", a)

        def parse_atoms(head_node):
            atoms = []
            if head_node is None:
                return atoms
            for atom in Collection(self.g, head_node):
                tipe = set(self.g.objects(atom, RDF.type))
                a1 = self.g.value(atom, SWRL.argument1)
                if SWRL.ClassAtom in tipe:
                    atoms.append(("C", parse_arg(a1), self.g.value(atom, SWRL.classPredicate)))
                elif SWRL.IndividualPropertyAtom in tipe or SWRL.DatavaluedPropertyAtom in tipe:
                    a2 = self.g.value(atom, SWRL.argument2)
                    atoms.append(("P", parse_arg(a1), parse_arg(a2) if not isinstance(a2, Literal) else ("ind", a2),
                                  self.g.value(atom, SWRL.propertyPredicate)))
            return atoms

        for imp in self.g.subjects(RDF.type, SWRL.Imp):
            label = self.g.value(imp, RDFS.label)
            self.rules.append({
                "label": str(label) if label else f"Rule {len(self.rules) + 1}",
                "body": parse_atoms(self.g.value(imp, SWRL.body)),
                "head": parse_atoms(self.g.value(imp, SWRL.head)),
            })
        self.rules.sort(key=lambda r: r["label"])
        return self.rules

    def _candidates(self, atom, env):
        """Hasilkan pengikatan baru yang konsisten dengan env untuk satu atom body."""
        def val(arg):
            if arg[0] == "ind":
                return arg[1]
            return env.get(arg[1])

        if atom[0] == "C":
            _, arg, cls = atom
            v = val(arg)
            if v is not None:
                if (v, RDF.type, cls) in self.triples:
                    yield env
            else:
                for x in self.by_po[(RDF.type, cls)]:
                    e = dict(env); e[arg[1]] = x
                    yield e
            return

        _, a1, a2, prop = atom
        v1, v2 = val(a1), val(a2)
        if v1 is not None and v2 is not None:
            if (v1, prop, v2) in self.triples:
                yield env
        elif v1 is not None:
            for o in self.by_ps[(prop, v1)]:
                e = dict(env); e[a2[1]] = o
                yield e
        elif v2 is not None:
            for s in self.by_po[(prop, v2)]:
                e = dict(env); e[a1[1]] = s
                yield e
        else:
            for s, o in self.by_p[prop]:
                e = dict(env); e[a1[1]] = s; e[a2[1]] = o
                yield e

    def _solve(self, atoms, env):
        if not atoms:
            yield env
            return
        # pilih atom yang paling terikat dulu (hemat penelusuran)
        def score(a):
            args = [a[1]] if a[0] == "C" else [a[1], a[2]]
            return -sum(1 for x in args if x[0] == "ind" or x[1] in env)
        atoms = sorted(atoms, key=score)
        first, rest = atoms[0], atoms[1:]
        for e in list(self._candidates(first, env)):
            yield from self._solve(rest, e)

    def _swrl(self) -> int:
        n = 0
        for rule in self.rules:
            for env in list(self._solve(rule["body"], {})):
                ikatan = {k: short(v) for k, v in env.items()}
                for h in rule["head"]:
                    def res(arg):
                        return arg[1] if arg[0] == "ind" else env.get(arg[1])
                    if h[0] == "C":
                        x = res(h[1])
                        if x is not None:
                            n += self.add(x, RDF.type, h[2], "SWRL",
                                          {"aturan": rule["label"], "pengikatan_variabel": ikatan})
                    else:
                        s, o = res(h[1]), res(h[2])
                        if s is not None and o is not None:
                            n += self.add(s, h[3], o, "SWRL",
                                          {"aturan": rule["label"], "pengikatan_variabel": ikatan})
        return n

    # ----------------------------------------------------------- driver
    def run(self, max_iter: int = 10) -> dict:
        self.load_rules()
        t0 = time.time()
        for i in range(1, max_iter + 1):
            n = self._rdfs_subclass() + self._rdfs_subproperty() + self._owl_inverse() + self._owl_transitive()
            if self.infer_domain_range:
                n += self._domain_range()
            n += self._swrl()
            if n == 0:
                break
        stat = defaultdict(int)
        for meta in self.inferred.values():
            stat[meta["jenis"]] += 1
        return {"iterasi": i, "detik": round(time.time() - t0, 2),
                "total_implisit": len(self.inferred), "per_jenis": dict(stat),
                "jumlah_aturan_swrl": len(self.rules)}

    def inferred_graph(self) -> Graph:
        out = Graph()
        for p, u in self.g.namespaces():
            out.bind(p, u)
        for t in self.inferred:
            out.add(t)
        return out


def load_local_graph() -> Graph:
    g = Graph()
    for f in (config.TBOX_FILE, config.ABOX_FILE, config.RULES_FILE, config.LINKS_FILE):
        if f.exists():
            g.parse(f, format="turtle")
    return g


def save_outputs(r: Reasoner):
    r.inferred_graph().serialize(config.INFERRED_TTL, format="turtle")
    prov = {}
    for (s, p, o), meta in r.inferred.items():
        prov[f"{s}|{p}|{o}"] = meta
    with open(config.PROVENANCE_JSON, "w", encoding="utf-8") as f:
        json.dump(prov, f, ensure_ascii=False)


if __name__ == "__main__":
    g = load_local_graph()
    print(f"Triple eksplisit : {len(g)}")
    r = Reasoner(g, infer_domain_range=config.INFER_DOMAIN_RANGE)
    info = r.run()
    print("Aturan SWRL      :", [x["label"] for x in r.rules])
    print("Ringkasan        :", info)
    save_outputs(r)
    print(f"Tersimpan -> {config.INFERRED_TTL.name}, {config.PROVENANCE_JSON.name}")
