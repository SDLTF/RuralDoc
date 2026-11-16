"""Render the RuralDoc knowledge graph as diagram images and a PDF report.

Produces two figures:
  1. Taxonomy tree  : root -> categories -> subcategories -> 12 diseases
  2. Look-alike net : the 12 diseases + their similar_to (differential) links
Both are embedded in RuralDoc_KG_Diagram.pdf.
"""

import csv
import textwrap
from collections import defaultdict
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch
import networkx as nx
from fpdf import FPDF

ROOT = Path(__file__).resolve().parents[1]
KG = ROOT / "data" / "processed" / "knowledge" / "kg_edges.csv"
IMG_TREE = ROOT / "outputs" / "kg_taxonomy.png"
IMG_NET = ROOT / "outputs" / "kg_lookalikes.png"
OUT = ROOT / "RuralDoc_KG_Diagram.pdf"

COL = {"root": "#0f172a", "category": "#6d5ae6", "subcategory": "#2f7fd6", "disease": "#0d9488"}
CAT_COL = {"Neoplastic lesions": "#0d9488", "Inflammatory dermatoses": "#d97706",
           "Papulosquamous disorders": "#7c5cf0", "Infectious dermatoses": "#dc2626"}

# ---------- read KG ----------
rows = list(csv.DictReader(open(KG, encoding="utf-8")))
cats = [r["target"] for r in rows if r["relation"] == "has_category"]
subof = defaultdict(list); disof = defaultdict(list)
cat_of_sub = {}; sub_of_dis = {}
for r in rows:
    if r["relation"] == "has_subcategory":
        subof[r["source"]].append(r["target"]); cat_of_sub[r["target"]] = r["source"]
    if r["relation"] == "includes_disease":
        disof[r["source"]].append(r["target"]); sub_of_dis[r["target"]] = r["source"]
diseases = [r["target"] for r in rows if r["relation"] == "includes_disease"]
cat_of_dis = {d: cat_of_sub[sub_of_dis[d]] for d in diseases}
sim_pairs = sorted({tuple(sorted([r["source"], r["target"]]))
                    for r in rows if r["relation"] == "similar_to"})


def wrap(s, n=15):
    return "\n".join(textwrap.wrap(s, n)) or s


# ---------- Figure 1: taxonomy tree ----------
# leaf (disease) x positions in grouped order; parents centered above children
order = []
for c in cats:
    for s in subof[c]:
        for d in disof[s]:
            order.append(d)
xpos = {d: i for i, d in enumerate(order)}
subx = {s: sum(xpos[d] for d in disof[s]) / len(disof[s]) for c in cats for s in subof[c]}
catx = {c: sum(subx[s] for s in subof[c]) / len(subof[c]) for c in cats}
rootx = sum(catx.values()) / len(catx)

Y = {"root": 4.4, "category": 3.0, "subcategory": 1.6, "disease": 0.0}
fig, ax = plt.subplots(figsize=(17, 8.5))


def box(x, y, text, kind, w=0.92, h=0.46, fs=8.5):
    ax.add_patch(FancyBboxPatch((x - w / 2, y - h / 2), w, h,
                 boxstyle="round,pad=0.02,rounding_size=0.08",
                 fc=COL[kind], ec="white", lw=1.2, zorder=3))
    ax.text(x, y, text, ha="center", va="center", color="white",
            fontsize=fs, fontweight="bold", zorder=4)


def link(x1, y1, x2, y2):
    ax.plot([x1, x2], [y1 - 0.23, y2 + 0.23], color="#b8c2cc", lw=1.0, zorder=1)


# edges
for c in cats:
    link(rootx, Y["root"], catx[c], Y["category"])
    for s in subof[c]:
        link(catx[c], Y["category"], subx[s], Y["subcategory"])
        for d in disof[s]:
            link(subx[s], Y["subcategory"], xpos[d], Y["disease"])
# nodes
box(rootx, Y["root"], "Skin disease", "root", w=1.6, fs=10)
for c in cats:
    box(catx[c], Y["category"], wrap(c, 16), "category", w=1.9)
for c in cats:
    for s in subof[c]:
        box(subx[s], Y["subcategory"], wrap(s, 16), "subcategory", w=1.7, fs=7.5)
for d in diseases:
    box(xpos[d], Y["disease"], wrap(d, 15), "disease", w=1.05, h=0.62, fs=7.5)

ax.set_xlim(-0.9, len(order) - 0.1)
ax.set_ylim(-0.6, 5.0)
ax.axis("off")
ax.set_title("RuralDoc Knowledge Graph - Disease Taxonomy",
             fontsize=15, fontweight="bold", color="#1c2733", pad=12)
# legend
from matplotlib.patches import Patch
ax.legend(handles=[Patch(fc=COL[k], label=lab) for k, lab in
                   [("root", "Root"), ("category", "Category (L1)"),
                    ("subcategory", "Subcategory (L2)"), ("disease", "Disease (L3)")]],
          loc="upper right", frameon=False, fontsize=9)
plt.tight_layout()
IMG_TREE.parent.mkdir(parents=True, exist_ok=True)
fig.savefig(IMG_TREE, dpi=150, bbox_inches="tight", facecolor="white")
plt.close(fig)

# ---------- Figure 2: look-alike network ----------
G = nx.Graph()
G.add_nodes_from(diseases)
G.add_edges_from(sim_pairs)
# Pack each connected component into its own slot in a row, labels BELOW nodes.
comps = sorted(nx.connected_components(G), key=len, reverse=True)
pos = {}
for i, comp in enumerate(comps):
    sub = G.subgraph(comp)
    sp = (nx.spring_layout(sub, seed=3, k=0.9, iterations=400)
          if len(comp) > 1 else {next(iter(comp)): (0.0, 0.0)})
    xs = [p[0] for p in sp.values()]; ys = [p[1] for p in sp.values()]
    sx = (max(xs) - min(xs)) or 1; sy = (max(ys) - min(ys)) or 1
    cx = i * 3.4
    for n, (x, y) in sp.items():
        pos[n] = (((x - min(xs)) / sx - 0.5) * 2.2 + cx,
                  ((y - min(ys)) / sy - 0.5) * 2.0)

fig2, ax2 = plt.subplots(figsize=(15, 6.5))
nx.draw_networkx_edges(G, pos, ax=ax2, edge_color="#9aa7b4", width=1.6, style="dashed", alpha=0.85)
nx.draw_networkx_nodes(G, pos, ax=ax2, node_size=850,
                       node_color=[CAT_COL[cat_of_dis[d]] for d in G.nodes()],
                       edgecolors="white", linewidths=2)
for n, (x, y) in pos.items():
    ax2.text(x, y - 0.34, wrap(n, 16), ha="center", va="top",
             fontsize=8.5, color="#1c2733", fontweight="bold")
ax2.set_title("Disease Look-alike Network (similar_to links)",
              fontsize=15, fontweight="bold", color="#1c2733", pad=12)
ax2.legend(handles=[Patch(fc=col, label=cat) for cat, col in CAT_COL.items()],
           loc="lower center", frameon=False, fontsize=9, ncol=4)
ax2.set_xlim(-1.7, (len(comps) - 1) * 3.4 + 1.7)
ax2.set_ylim(-2.0, 1.5)
ax2.axis("off")
plt.tight_layout()
fig2.savefig(IMG_NET, dpi=150, bbox_inches="tight", facecolor="white")
plt.close(fig2)

# ---------- PDF ----------
pdf = FPDF(orientation="L", format="A4")
pdf.set_auto_page_break(False)

pdf.add_page()
pdf.set_fill_color(13, 148, 136); pdf.rect(0, 0, pdf.w, 3, "F")
pdf.ln(6)
pdf.set_font("Helvetica", "B", 20); pdf.set_text_color(28, 39, 51)
pdf.cell(0, 10, "RuralDoc Knowledge Graph - Diagram", ln=1)
pdf.set_font("Helvetica", "", 10); pdf.set_text_color(100, 116, 139)
pdf.cell(0, 6, "12 skin diseases organized by clinical / visual similarity  |  Generated 2026-07-08", ln=1)
pdf.image(str(IMG_TREE), x=12, y=32, w=pdf.w - 24)

pdf.add_page()
pdf.set_fill_color(13, 148, 136); pdf.rect(0, 0, pdf.w, 3, "F")
pdf.ln(6)
pdf.set_font("Helvetica", "B", 16); pdf.set_text_color(28, 39, 51)
pdf.cell(0, 9, "Differential-Diagnosis Links", ln=1)
pdf.set_font("Helvetica", "", 10); pdf.set_text_color(100, 116, 139)
pdf.cell(0, 6, "Dashed lines connect diseases that look alike - the confusions the KG + symptoms help resolve.", ln=1)
pdf.image(str(IMG_NET), x=40, y=30, w=pdf.w - 130)

pdf.output(str(OUT))
print(f"WROTE {OUT} ({OUT.stat().st_size} bytes)")
print(f"  images: {IMG_TREE.name}, {IMG_NET.name}")
