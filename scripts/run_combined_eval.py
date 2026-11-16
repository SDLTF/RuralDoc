"""End-to-end evaluation: image + symptoms through the FULL pipeline.

Simulates a real patient: takes a held-out test PHOTO and attaches a realistic
symptom description for its disease, then runs the whole pipeline
(image retrieval -> candidate diseases -> KG scoring -> RAG -> LLM diagnosis).

Reports two columns so you can see the lift:
    - Image only : accuracy of the image retrieval shortlist alone
    - Full       : accuracy after KG + symptoms + LLM reasoning over that shortlist

The image's top-k shortlist is what the LLM chooses from, so "Full" top-1 is
capped by the image's top-k recall — this makes the bottleneck visible.

Usage:
    python scripts/run_combined_eval.py --per-class 8
"""

from __future__ import annotations

import argparse
import csv
import random
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from ruraldoc.config import DERMNET_KNOWLEDGE_CSV, KG_EDGES_CSV  # noqa: E402
from ruraldoc.image.image_retriever import ImageRetriever  # noqa: E402
from ruraldoc.kg.kg_reasoner import KGReasoner  # noqa: E402
from ruraldoc.llm.client import LLMError, call_llm_json  # noqa: E402
from ruraldoc.llm.prompt_builder import build_prompt  # noqa: E402
from ruraldoc.rag.text_retriever import DermNetTableRetriever  # noqa: E402

TEST_INDEX = PROJECT_ROOT / "data" / "processed" / "images" / "test_index.csv"
OUT_CSV = PROJECT_ROOT / "outputs" / "eval_combined.csv"
SEB = "Seborrheic keratosis / benign keratosis-like lesion"

# Realistic symptom descriptions per disease (a patient describing their case).
SYMPTOMS = {
    "Melanocytic nevus": ["a small round evenly brown mole that has looked the same for years, no pain or itch"],
    "Melanoma": ["a dark mole that has been changing shape and colour with an irregular border and is getting bigger"],
    "Basal cell carcinoma": ["a shiny pearly bump that bleeds now and then and has not healed for months"],
    "Actinic keratosis": ["a rough dry scaly patch on sun-exposed skin that feels like sandpaper"],
    "Squamous cell carcinoma": ["a firm growing scaly sore that crusts, bleeds and will not heal"],
    SEB: ["a warty greasy brown growth that looks stuck onto the skin, not painful"],
    "Dermatofibroma": ["a small firm brownish bump that dimples inward when I pinch it"],
    "Eczema": ["dry itchy red inflamed skin in the body folds that flares up and keeps coming back"],
    "Contact dermatitis": ["an itchy red rash that appeared exactly where my skin touched an irritant or chemical"],
    "Psoriasis": ["thick red plaques with silvery scales on my elbows and knees"],
    "Tinea": ["an itchy ring-shaped rash with a raised scaly edge and a clearing centre that is spreading"],
    "Scabies": ["intense itching that is worse at night with tiny bumps, and my family members are also itching"],
}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--per-class", type=int, default=8)
    ap.add_argument("--shortlist", type=int, default=5, help="image candidates fed to the LLM")
    ap.add_argument("--model", default=None)
    ap.add_argument("--workers", type=int, default=10)
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()

    with TEST_INDEX.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    by_disease = defaultdict(list)
    for r in rows:
        by_disease[r["disease_name"]].append(r)
    rng = random.Random(args.seed)
    selected = []
    for disease, items in by_disease.items():
        if disease not in SYMPTOMS:
            continue
        pick = items if len(items) <= args.per_class else rng.sample(items, args.per_class)
        selected.extend(pick)
    print(f"Combined eval: {len(selected)} held-out photos + symptoms, "
          f"shortlist={args.shortlist}\n", flush=True)

    retr = ImageRetriever()
    kg = KGReasoner(KG_EDGES_CSV)
    rag = DermNetTableRetriever(DERMNET_KNOWLEDGE_CSV)

    # Stage 1 (sequential): image retrieval + build the prompt for each case.
    tasks = []
    for r in selected:
        truth = r["disease_name"]
        symptom = SYMPTOMS[truth][0]
        img = retr.retrieve_candidates(PROJECT_ROOT / r["image_path"],
                                       top_k=args.shortlist, n_neighbors=25)
        cand_names = img["candidate_names"]
        ranked = kg.score_candidates(symptom, cand_names)
        context = rag.retrieve_by_diseases([x["disease_name"] for x in ranked])
        prompt = build_prompt(symptom_text=symptom, candidate_diseases=cand_names,
                              kg_results=ranked, dermnet_context=context, image_evidence=img)
        tasks.append({"truth": truth, "img_names": cand_names, "prompt": prompt})

    # Stage 2 (parallel): the LLM diagnosis.
    def run_one(t):
        try:
            resp = call_llm_json(t["prompt"], model=args.model)
            names = [str(x.get("disease_name", "")).strip()
                     for x in (resp.get("ranked_diseases") or []) if x.get("disease_name")]
        except LLMError:
            names = []
        return {**t, "llm_names": names}
    print("Running LLM diagnoses...", flush=True)
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        results = list(ex.map(run_one, tasks))

    # ---- score ----
    img1 = defaultdict(int); img3 = defaultdict(int)
    full1 = defaultdict(int); full3 = defaultdict(int)
    total = defaultdict(int)
    for r in results:
        t = r["truth"]; total[t] += 1
        inn = [n for n in r["img_names"]]
        if inn and inn[0] == t: img1[t] += 1
        if t in inn[:3]: img3[t] += 1
        fn = r["llm_names"]
        if fn and fn[0] == t: full1[t] += 1
        if t in fn[:3]: full3[t] += 1

    n = sum(total.values())
    print(f"\n{'='*72}\nEND-TO-END (image + symptoms)      IMAGE ONLY      FULL PIPELINE")
    print(f"{'disease':<40}{'n':>4}{'top1':>7}{'top3':>7}{'top1':>7}{'top3':>7}")
    for d in sorted(total, key=lambda x: -total[x]):
        td = total[d]
        print(f"{d[:38]:<40}{td:>4}{img1[d]/td:>7.0%}{img3[d]/td:>7.0%}"
              f"{full1[d]/td:>7.0%}{full3[d]/td:>7.0%}")
    print("-"*72)
    print(f"{'OVERALL':<40}{n:>4}{sum(img1.values())/n:>7.0%}{sum(img3.values())/n:>7.0%}"
          f"{sum(full1.values())/n:>7.0%}{sum(full3.values())/n:>7.0%}")
    print(f"\nLift from reasoning (Top-1): image {sum(img1.values())/n:.0%} "
          f"-> full {sum(full1.values())/n:.0%}")

    OUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    with OUT_CSV.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["disease", "n", "img_top1", "img_top3", "full_top1", "full_top3"])
        for d in sorted(total):
            w.writerow([d, total[d], img1[d], img3[d], full1[d], full3[d]])
    print(f"Saved -> {OUT_CSV}")


if __name__ == "__main__":
    main()
