# make_links.py
import csv
lines = ["@prefix abox: <http://example.org/abox/> .",
         "@prefix owl: <http://www.w3.org/2002/07/owl#> .",
         "@prefix wd: <http://www.wikidata.org/entity/> .",
         "@prefix dbr: <http://dbpedia.org/resource/> .", ""]
for r in csv.DictReader(open("outputs/link_candidates.csv", encoding="utf-8")):
    if r["chosen_wd"]:  lines.append(f"abox:{r['local']} owl:sameAs wd:{r['chosen_wd']} .")
    if r["chosen_dbp"]: lines.append(f"abox:{r['local']} owl:sameAs dbr:{r['chosen_dbp']} .")
open("links_sameas.ttl", "w", encoding="utf-8").write("\n".join(lines))