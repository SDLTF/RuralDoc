"""Generate the RuralDoc progress-report PDF (KG structure + test results)."""
import csv
from collections import defaultdict, Counter
from pathlib import Path
from fpdf import FPDF

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "RuralDoc_Progress_Report.pdf"

TEAL = (13, 148, 136)
INK = (28, 39, 51)
MUTED = (100, 116, 139)
HAIR = (210, 220, 228)
BG = (244, 246, 248)

# ---------- pull live KG data ----------
rows = list(csv.DictReader(open(ROOT / "data/processed/knowledge/kg_edges.csv", encoding="utf-8")))
rel = Counter(r["relation"] for r in rows)
nodes = {n for r in rows for n in (r["source"], r["target"])}
cats = [r["target"] for r in rows if r["relation"] == "has_category"]
subof = defaultdict(list); disof = defaultdict(list)
for r in rows:
    if r["relation"] == "has_subcategory": subof[r["source"]].append(r["target"])
    if r["relation"] == "includes_disease": disof[r["source"]].append(r["target"])
diseases = [r["target"] for r in rows if r["relation"] == "includes_disease"]
fc = defaultdict(lambda: defaultdict(int))
for r in rows:
    if r["source"] in diseases: fc[r["source"]][r["relation"]] += 1
sim_pairs = sorted({tuple(sorted([r["source"], r["target"]])) for r in rows if r["relation"] == "similar_to"})


class PDF(FPDF):
    def header(self):
        if self.page_no() == 1:
            return
        self.set_font("Helvetica", "", 8)
        self.set_text_color(*MUTED)
        self.cell(0, 8, "RuralDoc - Progress Report", align="L")
        self.cell(0, 8, f"Page {self.page_no()}", align="R")
        self.ln(10)

    def footer(self):
        self.set_y(-14)
        self.set_font("Helvetica", "", 7)
        self.set_text_color(*MUTED)
        self.cell(0, 8, "Multimodal Knowledge Graph-Elicited Healthcare Copilot", align="C")


def h1(pdf, t):
    pdf.ln(2); pdf.set_font("Helvetica", "B", 15); pdf.set_text_color(*TEAL)
    pdf.multi_cell(0, 8, t); pdf.set_draw_color(*TEAL); pdf.set_line_width(0.5)
    y = pdf.get_y(); pdf.line(pdf.l_margin, y, pdf.w - pdf.r_margin, y); pdf.ln(3)


def h2(pdf, t):
    pdf.ln(2); pdf.set_font("Helvetica", "B", 11.5); pdf.set_text_color(*INK)
    pdf.multi_cell(0, 6, t); pdf.ln(1)


def body(pdf, t, size=10):
    pdf.set_font("Helvetica", "", size); pdf.set_text_color(*INK)
    pdf.multi_cell(0, 5, t); pdf.ln(1)


def bullet(pdf, t):
    pdf.set_font("Helvetica", "", 10); pdf.set_text_color(*INK)
    pdf.set_x(pdf.l_margin)
    pdf.multi_cell(0, 5, "-  " + t)
    pdf.ln(0.5)


def table(pdf, headers, data, widths, aligns=None):
    aligns = aligns or ["L"] * len(headers)
    pdf.set_font("Helvetica", "B", 9); pdf.set_fill_color(*TEAL); pdf.set_text_color(255, 255, 255)
    for h, w, a in zip(headers, widths, aligns):
        pdf.cell(w, 7, h, border=0, align=a, fill=True)
    pdf.ln()
    pdf.set_text_color(*INK); pdf.set_draw_color(*HAIR)
    fill = False
    for row in data:
        pdf.set_font("Helvetica", "B" if row[0] in ("OVERALL", "TOTAL") else "", 9)
        pdf.set_fill_color(*(BG if fill else (255, 255, 255)))
        for val, w, a in zip(row, widths, aligns):
            pdf.cell(w, 6, str(val), border="B", align=a, fill=True)
        pdf.ln(); fill = not fill
    pdf.ln(2)


pdf = PDF(format="A4")
pdf.set_auto_page_break(True, margin=18)
pdf.set_margins(18, 16, 18)

# Force x back to the left margin before every multi_cell (indentation is done
# with leading spaces, not x), so w=0 always resolves to the full content width.
_orig_multi_cell = pdf.multi_cell
def _safe_multi_cell(*a, **k):
    pdf.set_x(pdf.l_margin)
    return _orig_multi_cell(*a, **k)
pdf.multi_cell = _safe_multi_cell

pdf.add_page()

# ---- title ----
pdf.set_fill_color(*TEAL); pdf.rect(0, 0, pdf.w, 3, "F")
pdf.ln(6)
pdf.set_font("Helvetica", "B", 22); pdf.set_text_color(*INK)
pdf.multi_cell(0, 9, "RuralDoc: Progress Report")
pdf.set_font("Helvetica", "", 11); pdf.set_text_color(*MUTED)
pdf.multi_cell(0, 6, "A Multimodal Knowledge Graph-Elicited Healthcare Copilot for Rural and Resource-Limited Regions")
pdf.ln(1); pdf.set_font("Helvetica", "", 9)
pdf.multi_cell(0, 5, "Generated 2026-07-08  |  Knowledge graph structure and experimental results")
pdf.ln(3)

# ---- system status ----
h1(pdf, "1. System Status")
body(pdf, "The proof-of-concept pipeline is working end to end: a patient's photo and/or symptom "
          "description flows through image retrieval, knowledge-graph reasoning, RAG, and a large "
          "language model to produce a ranked, explained diagnosis.")
for b in [
    "Data layer: 27,195 reference images across all 12 diseases (ISIC, SD-198, Mendeley-SCAB).",
    "Knowledge graph: complete - all 12 diseases with symptoms, visual features, differences, referral rules, and look-alike links.",
    "Image retrieval: DINOv2 image encoder + FAISS vector index (photo -> candidate diseases).",
    "Reasoning: GPT-5 produces structured diagnoses over KG evidence + DermNet reference context.",
    "Evaluation: sealed, leakage-free test sets with a reproducible harness.",
]:
    bullet(pdf, b)

# ---- KG section ----
h1(pdf, "2. Knowledge Graph Structure")
body(pdf, f"The KG contains {len(rows)} edges over {len(nodes)} distinct nodes, in 8 relation types.")
h2(pdf, "2.1  Edges by relation")
table(pdf, ["Relation", "Count", "Meaning"],
      [["has_category", rel["has_category"], "Root -> 4 disease categories"],
       ["has_subcategory", rel["has_subcategory"], "Category -> subcategory"],
       ["includes_disease", rel["includes_disease"], "Subcategory -> the 12 diseases"],
       ["has_symptom", rel["has_symptom"], "Disease -> symptoms"],
       ["has_visual_feature", rel["has_visual_feature"], "Disease -> visual features"],
       ["key_diag_difference", rel["key_diagnostic_difference"], "Disease -> distinguishing features"],
       ["requires_referral_if", rel["requires_referral_if"], "Disease -> referral triggers"],
       ["similar_to", rel["similar_to"], "Disease <-> look-alike disease"]],
      [48, 18, 108], ["L", "C", "L"])

h2(pdf, "2.2  Taxonomy (how the 12 diseases are organized)")
pdf.set_font("Courier", "", 8.5); pdf.set_text_color(*INK)
lines = ["Skin disease"]
for c in cats:
    lines.append(f"  |-- {c}")
    for s in subof.get(c, []):
        lines.append(f"  |     |-- {s}: {', '.join(disof.get(s, []))}")
for ln in lines:
    pdf.multi_cell(0, 4.6, ln)
pdf.ln(2)

h2(pdf, "2.3  Facts per disease")
body(pdf, "Every disease carries symptom, visual-feature, difference, referral, and look-alike facts.", 9)
data = [[d if len(d) < 44 else d[:42] + "..",
         fc[d]["has_symptom"], fc[d]["has_visual_feature"], fc[d]["key_diagnostic_difference"],
         fc[d]["requires_referral_if"], fc[d]["similar_to"]] for d in diseases]
table(pdf, ["Disease", "Sym", "Vis", "Diff", "Ref", "Sim"], data,
      [79, 15, 15, 15, 15, 15], ["L", "C", "C", "C", "C", "C"])

h2(pdf, "2.4  Look-alike (similar_to) links - the differential-diagnosis web")
pdf.set_font("Courier", "", 8.5); pdf.set_text_color(*INK)
for a, b in sim_pairs:
    pdf.multi_cell(0, 4.6, f"  {a}  <->  {b}")
pdf.ln(1)
body(pdf, "Clinical knowledge (treatments, rural medicines, follow-up questions) is stored separately "
          "in dermnet_knowledge.csv - one detailed row per disease, used by the RAG step.", 9)

# ---- results ----
pdf.add_page()
h1(pdf, "3. Experiments and Results")
body(pdf, "Four evaluations were run, all on held-out data with no leakage between training and test.")

h2(pdf, "Test 1 - Image retrieval accuracy (6,341 sealed test photos)")
body(pdf, "Each held-out photo is encoded and matched to the nearest reference images; the predicted "
          "disease is checked against the true label.", 9)
table(pdf, ["Metric", "DINOv2-small"],
      [["Top-1 accuracy", "50.3%"], ["Top-3 accuracy", "81.8%"]], [90, 90], ["L", "C"])

h2(pdf, "Test 2 - KG / RAG ablation (25 symptom cases)")
body(pdf, "Does adding the knowledge graph and RAG improve the LLM's text diagnosis? Same candidate "
          "shortlist in every configuration, so differences isolate the KG and RAG contribution.", 9)
table(pdf, ["Configuration", "Top-1", "Top-3"],
      [["LLM only", "88%", "88%"], ["LLM + KG", "96%", "100%"], ["LLM + KG + RAG", "100%", "100%"]],
      [90, 45, 45], ["L", "C", "C"])
body(pdf, "The KG adds +8 points of Top-1 accuracy over the LLM alone; RAG adds a further +4.", 9)

h2(pdf, "Test 3 - Image encoder comparison (6,341 sealed test photos)")
body(pdf, "Is a larger general-purpose image model worth the extra cost?", 9)
table(pdf, ["Encoder", "Dim", "Top-1", "Top-3"],
      [["DINOv2-small", "384", "50.3%", "81.8%"], ["DINOv2-base", "768", "50.9%", "81.9%"]],
      [70, 30, 40, 40], ["L", "C", "C", "C"])
body(pdf, "Scaling the general encoder barely helps (+0.6%). The lever for image accuracy is a "
          "domain-specific encoder (e.g. Derm Foundation) or fine-tuning, not model size.", 9)

h2(pdf, "Test 4 - End-to-end multimodal (96 held-out photos + symptoms)")
body(pdf, "The full pipeline: a held-out photo paired with a realistic symptom description, run through "
          "image retrieval -> KG -> RAG -> GPT-5. This is the headline result.", 9)
table(pdf, ["Metric", "Image only", "Full pipeline"],
      [["Top-1 accuracy", "50%", "89%"], ["Top-3 accuracy", "80%", "89%"]],
      [70, 55, 55], ["L", "C", "C"])
body(pdf, "Reasoning over the image's shortlist lifts Top-1 from 50% to 89% - a +39-point gain. "
          "The image narrows the diagnosis; the symptoms and KG break the ties the image cannot.", 9)

# ---- caveats ----
h1(pdf, "4. Honest Caveats")
for b in [
    "Tests 2 and 4 use hand-written / simulated symptom descriptions (disease-consistent and clearer than real patients), so those absolute numbers are optimistic; the trends (KG helps, multimodal helps) are the robust findings.",
    "Tests 2 and 4 use small samples (25 and 96 cases).",
    "Tests 1 and 3 are the honest large-scale image benchmarks - thousands of held-out photos, verified zero leakage.",
    "The full-pipeline Top-1 is capped by the image's shortlist recall: if the correct disease is not in the image's top candidates, the reasoning stage cannot recover it.",
]:
    bullet(pdf, b)

h1(pdf, "5. Summary")
body(pdf, "The knowledge graph is complete (12 diseases, fully linked), and the experiments confirm the "
          "system works as designed: the image model returns a correct shortlist about 82% of the time, "
          "and the KG + symptoms + GPT-5 reason over it to reach roughly 89% end-to-end Top-1 accuracy - "
          "a +39-point lift over using images alone. This satisfies the initial experimental-results "
          "(feasibility-check) milestone.")

pdf.output(str(OUT))
print(f"WROTE {OUT} ({OUT.stat().st_size} bytes)")
