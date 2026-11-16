"""Full experimental analysis: models x configurations.

Runs every symptom test case through each MODEL under each CONFIG
(LLM only -> +KG -> +KG+RAG), giving both deliverables the project asks for:
  * Performance table  — models compared at the full LLM+KG+RAG config
  * Ablation table     — the KG/RAG contribution, per model

Providers without an API key are skipped automatically.

Usage:
    python scripts/run_full_analysis.py
"""

from __future__ import annotations

import csv
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from ruraldoc.config import DERMNET_KNOWLEDGE_CSV, KG_EDGES_CSV  # noqa: E402
from ruraldoc.kg.kg_reasoner import KGReasoner  # noqa: E402
from ruraldoc.llm.client import LLMError, call_llm_json, llm_available  # noqa: E402
from ruraldoc.llm.prompt_builder import build_prompt  # noqa: E402
from ruraldoc.rag.text_retriever import DermNetTableRetriever  # noqa: E402

TEST_CASES = PROJECT_ROOT / "data" / "test_cases" / "test_cases.csv"
OUT_CSV = PROJECT_ROOT / "outputs" / "full_analysis.csv"

# (display name, provider, model id, parallel workers)
MODELS = [
    ("GPT-5", "openai", "gpt-5-nano", 8),
    ("Qwen2.5-72B", "siliconflow", "Qwen/Qwen2.5-72B-Instruct", 4),
    ("DeepSeek-V3", "siliconflow", "deepseek-ai/DeepSeek-V3", 4),
]
CONFIGS = [("LLM only", False, False), ("LLM+KG", True, False), ("LLM+KG+RAG", True, True)]


def _names(resp):
    if not isinstance(resp, dict):
        return []
    return [str(x.get("disease_name", "")).strip()
            for x in (resp.get("ranked_diseases") or []) if x.get("disease_name")]


def main() -> None:
    with TEST_CASES.open(newline="", encoding="utf-8-sig") as f:
        cases = list(csv.DictReader(f))
    kg = KGReasoner(KG_EDGES_CSV)
    rag = DermNetTableRetriever(DERMNET_KNOWLEDGE_CSV)

    # Precompute the prompt for every (case, config) once — shared across models.
    prompts = {c[0]: [] for c in CONFIGS}
    for case in cases:
        symptom = (case.get("symptom_text") or "").strip()
        cands = [c.strip() for c in (case.get("candidate_diseases") or "").split(";") if c.strip()]
        ranked = kg.score_candidates(symptom, cands)
        ctx = rag.retrieve_by_diseases([r["disease_name"] for r in ranked])
        expected = (case.get("expected_disease") or "").strip().casefold()
        for cname, use_kg, use_rag in CONFIGS:
            prompts[cname].append((expected, build_prompt(
                symptom_text=symptom, candidate_diseases=cands,
                kg_results=ranked if use_kg else None,
                dermnet_context=ctx if use_rag else None)))

    n = len(cases)
    rows = []
    for mname, provider, model_id, workers in MODELS:
        if not llm_available(provider):
            print(f"skip {mname} (no key for '{provider}')")
            continue
        for cname, _, _ in CONFIGS:
            print(f"running {mname} / {cname} ...", flush=True)

            def run_one(item, model_id=model_id, provider=provider):
                try:
                    return _names(call_llm_json(item[1], model=model_id, provider=provider)), False
                except LLMError:
                    return [], True

            with ThreadPoolExecutor(max_workers=workers) as ex:
                outs = list(ex.map(run_one, prompts[cname]))
            t1 = t3 = err = 0
            for (names, failed), (expected, _) in zip(outs, prompts[cname]):
                if failed:
                    err += 1; continue
                low = [x.casefold() for x in names]
                t1 += int(bool(low) and low[0] == expected)
                t3 += int(expected in low[:3])
            rows.append({"model": mname, "config": cname, "n": n,
                         "top1": t1 / n, "top3": t3 / n, "errors": err})

    # ---- report ----
    print(f"\n{'='*66}\nFULL ANALYSIS  (Top-1 / Top-3, {n} symptom cases)")
    print(f"{'model':<14}{'LLM only':>16}{'LLM+KG':>16}{'LLM+KG+RAG':>16}")
    models_seen = list(dict.fromkeys(r["model"] for r in rows))
    for m in models_seen:
        line = f"{m:<14}"
        for cname, _, _ in CONFIGS:
            r = next((x for x in rows if x["model"] == m and x["config"] == cname), None)
            cell = f"{r['top1']*100:.0f}/{r['top3']*100:.0f}" if r else "-"
            line += f"{cell:>16}"
        print(line)
    print("(each cell = Top-1 / Top-3 %)")

    OUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    with OUT_CSV.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["model", "config", "n", "top1", "top3", "errors"])
        w.writeheader()
        for r in rows:
            w.writerow({**r, "top1": round(r["top1"], 3), "top3": round(r["top3"], 3)})
    print(f"\nSaved -> {OUT_CSV}")


if __name__ == "__main__":
    main()
