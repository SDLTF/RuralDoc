"""Export the KG (kg_edges.csv) to a Cypher script for Neo4j.

Read-only: does NOT modify kg_edges.csv. Produces neo4j/ruraldoc_kg.cypher,
a single Cypher statement you paste into the Neo4j Browser (Aura Free / Sandbox)
to recreate the whole knowledge graph with typed, colour-coded nodes.
"""

import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KG = ROOT / "data" / "processed" / "knowledge" / "kg_edges.csv"
OUT = ROOT / "neo4j" / "ruraldoc_kg.cypher"

# relation -> the Neo4j label its TARGET node should carry
TARGET_LABEL = {
    "has_category": "Category",
    "has_subcategory": "Subcategory",
    "includes_disease": "Disease",
    "has_symptom": "Symptom",
    "has_visual_feature": "VisualFeature",
    "key_diagnostic_difference": "Difference",
    "requires_referral_if": "Referral",
}

rows = [r for r in csv.DictReader(open(KG, encoding="utf-8"))]

# ---- decide each node's label ----
label = {"Skin disease": "Root"}
for r in rows:
    rel, tgt = r["relation"].strip(), r["target"].strip()
    if rel in TARGET_LABEL:
        label.setdefault(tgt, TARGET_LABEL[rel])
    elif rel == "similar_to":
        label.setdefault(tgt, "Disease")

# ---- ordered unique node list + a variable name each ----
nodes, seen = [], set()
for r in rows:
    for n in (r["source"].strip(), r["target"].strip()):
        if n not in seen:
            seen.add(n); nodes.append(n)
var = {n: f"n{i}" for i, n in enumerate(nodes)}


def esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"')


lines = [
    "// ==============================================================",
    "// RuralDoc Knowledge Graph  ->  Neo4j",
    "// Select ALL of this text, paste into the Neo4j query box, and Run.",
    "// Generated from data/processed/knowledge/kg_edges.csv (CSV unchanged).",
    "// ==============================================================",
    "",
]
# nodes
for n in nodes:
    lines.append(f'MERGE ({var[n]}:{label.get(n, "Disease")} {{name: "{esc(n)}"}})')
# relationships
for r in rows:
    s, t = r["source"].strip(), r["target"].strip()
    rel = r["relation"].strip().upper()
    lines.append(f"MERGE ({var[s]})-[:{rel}]->({var[t]})")
lines.append(";")

OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")

from collections import Counter
print(f"Wrote {OUT}")
print(f"  {len(nodes)} nodes, {len(rows)} relationships, one Cypher statement")
print("  node labels:", dict(Counter(label.get(n, 'Disease') for n in nodes)))
