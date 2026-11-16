"""Ablation study: does the KG (and RAG) improve the LLM's diagnosis?

Runs every symptom test case under three configurations and compares accuracy:
    1. LLM only        — symptoms + candidate diseases, no KG, no RAG
    2. LLM + KG         — adds ranked knowledge-graph diagnostic evidence
    3. LLM + KG + RAG   — adds DermNet reference context on top

All three see the SAME candidate diseases (the shortlist an image retriever
would produce), so the differences isolate the contribution of the KG and RAG.

Usage:
    python scripts/run_ablation.py                    # gpt-5-nano
    python scripts/run_ablation.py --model gpt-5      # stronger model
"""

from __future__ import annotations

import argparse
import csv
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from ruraldoc.config import DERMNET_KNOWLEDGE_CSV, KG_EDGES_CSV  # noqa: E402
from ruraldoc.kg.kg_reasoner import KGReasoner  # noqa: E402
from ruraldoc.llm.client import LLMError, call_llm_json  # noqa: E402
from ruraldoc.llm.prompt_builder import build_prompt  # noqa: E402
from ruraldoc.rag.text_retriever import DermNetTableRetriever  # noqa: E402

TEST_CASES = PROJECT_ROOT / "data" / "test_cases" / "test_cases.csv"
OUT_CSV = PROJECT_ROOT / "outputs" / "ablation_results.csv"

CONFIGS = [
    ("LLM only", False, False),
    ("LLM+KG", True, False),
    ("LLM+KG+RAG", True, True),
]


def _ranked_names(resp: dict | None) -> list[str]:
    if not isinstance(resp, dict):
        return []
    return [str(x.get("disease_name", "")).strip()
            for x in (resp.get("ranked_diseases") or []) if x.get("disease_name")]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--model", default=None, help="override OPENAI_MODEL")
    ap.add_argument("--workers", type=int, default=8, help="parallel LLM calls")
    args = ap.parse_args()

    with TEST_CASES.open(newline="", encoding="utf-8-sig") as f:
        cases = list(csv.DictReader(f))

    kg = KGReasoner(KG_EDGES_CSV)
    rag = DermNetTableRetriever(DERMNET_KNOWLEDGE_CSV)

    # Build all (case, config) tasks up front; KG/RAG context is computed once
    # per case (cheap, no LLM), then LLM calls run concurrently.
    tasks = []
    for case in cases:
        symptom = (case.get("symptom_text") or "").strip()
        candidates = [c.strip() for c in (case.get("candidate_diseases") or "").split(";") if c.strip()]
        ranked = kg.score_candidates(symptom, candidates)
        context = rag.retrieve_by_diseases([r["disease_name"] for r in ranked])
        for name, use_kg, use_rag in CONFIGS:
            prompt = build_prompt(
                symptom_text=symptom, candidate_diseases=candidates,
                kg_results=ranked if use_kg else None,
                dermnet_context=context if use_rag else None,
            )
            tasks.append({"case": case, "config": name,
                          "expected": (case.get("expected_disease") or "").strip().casefold(),
                          "prompt": prompt})

    print(f"Ablation over {len(cases)} cases x {len(CONFIGS)} configs "
          f"= {len(tasks)} LLM calls, {args.workers} in parallel\n", flush=True)

    def run_one(t):
        try:
            resp = call_llm_json(t["prompt"], model=args.model)
        except LLMError:
            return {**t, "err": True, "names": []}
        return {**t, "err": False, "names": _ranked_names(resp)}

    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        results = list(ex.map(run_one, tasks))

    stats = {name: {"top1": 0, "top3": 0, "n": 0, "err": 0} for name, _, _ in CONFIGS}
    rows_out = []
    for r in results:
        name = r["config"]
        stats[name]["n"] += 1
        if r["err"]:
            stats[name]["err"] += 1
            continue
        names = [n.casefold() for n in r["names"]]
        is1 = bool(names) and names[0] == r["expected"]
        is3 = r["expected"] in names[:3]
        stats[name]["top1"] += int(is1)
        stats[name]["top3"] += int(is3)
        rows_out.append({"case_id": r["case"].get("case_id", ""), "config": name,
                         "expected": r["case"].get("expected_disease", ""),
                         "predicted": r["names"][0] if r["names"] else "",
                         "top1": int(is1), "top3": int(is3)})

    # ---- report ----
    print(f"\n{'='*58}\nABLATION RESULTS ({args.model or 'default model'})")
    print(f"{'config':<16}{'n':>5}{'Top-1':>10}{'Top-3':>10}{'errors':>9}")
    for name, _, _ in CONFIGS:
        s = stats[name]
        n = s["n"] or 1
        print(f"{name:<16}{s['n']:>5}{s['top1']/n:>10.1%}{s['top3']/n:>10.1%}{s['err']:>9}")

    OUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    with OUT_CSV.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["case_id", "config", "expected", "predicted", "top1", "top3"])
        w.writeheader()
        w.writerows(rows_out)
    print(f"\nSaved -> {OUT_CSV}")


if __name__ == "__main__":
    main()
