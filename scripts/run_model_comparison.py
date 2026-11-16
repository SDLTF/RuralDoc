"""Baseline LLM comparison for the RuralDoc feasibility table.

Runs the full pipeline configuration (LLM + KG + RAG) over the symptom test
cases for several models and reports Accuracy (Top-1) and Top-3 per model.

Models span providers (OpenAI + SiliconFlow-hosted open models). A model is
skipped automatically if its provider's API key is not set, so you can run it
with whatever keys you have.

Setup for the free open models (Qwen, DeepSeek):
  1. Get a free key at https://siliconflow.cn (no credit card).
  2. Add to .env:  SILICONFLOW_API_KEY=sk-...

Usage:
    python scripts/run_model_comparison.py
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
OUT_CSV = PROJECT_ROOT / "outputs" / "model_comparison.csv"

# (display name, provider, model id, parallel workers)
# SiliconFlow free tier ~60K tokens/min, so 2 workers keeps large KG+RAG prompts
# (~4K tokens each) under the limit without throttling.
# Flagship models; paid-tier rate limits allow high parallelism.
MODELS = [
    ("GPT-5", "openai", "gpt-5-nano", 8),
    ("Qwen2.5-72B", "siliconflow", "Qwen/Qwen2.5-72B-Instruct", 6),
    ("DeepSeek-V3", "siliconflow", "deepseek-ai/DeepSeek-V3", 6),
    ("Gemma-4-31B", "siliconflow", "google/gemma-4-31B-it", 6),
]


def _names(resp: dict | None) -> list[str]:
    """Extract ranked disease names, tolerating open-model output shapes.

    GPT-5 returns [{"disease_name": ...}]; some open models return plain
    strings ["Tinea", ...] or use a "name"/"disease" key.
    """
    if not isinstance(resp, dict):
        return []
    out = []
    for x in (resp.get("ranked_diseases") or []):
        if isinstance(x, str) and x.strip():
            out.append(x.strip())
        elif isinstance(x, dict):
            name = x.get("disease_name") or x.get("name") or x.get("disease")
            if name:
                out.append(str(name).strip())
    return out


def main() -> None:
    with TEST_CASES.open(newline="", encoding="utf-8-sig") as f:
        cases = list(csv.DictReader(f))
    kg = KGReasoner(KG_EDGES_CSV)
    rag = DermNetTableRetriever(DERMNET_KNOWLEDGE_CSV)

    # Precompute the full-config prompt for each case once (shared across models).
    prepared = []
    for case in cases:
        symptom = (case.get("symptom_text") or "").strip()
        cands = [c.strip() for c in (case.get("candidate_diseases") or "").split(";") if c.strip()]
        ranked = kg.score_candidates(symptom, cands)
        ctx = rag.retrieve_by_diseases([r["disease_name"] for r in ranked])
        prompt = build_prompt(symptom_text=symptom, candidate_diseases=cands,
                              kg_results=ranked, dermnet_context=ctx)
        prepared.append({"expected": (case.get("expected_disease") or "").strip().casefold(),
                         "prompt": prompt})

    results = {}
    for name, provider, model_id, workers in MODELS:
        if not llm_available(provider):
            print(f"skip  {name:<16} (no key for provider '{provider}')")
            continue
        print(f"running {name} ({model_id}) ...", flush=True)

        def run_one(item, model_id=model_id, provider=provider):
            try:
                resp = call_llm_json(item["prompt"], model=model_id, provider=provider)
                return _names(resp), False
            except LLMError:
                return [], True

        with ThreadPoolExecutor(max_workers=workers) as ex:
            outs = list(ex.map(run_one, prepared))

        t1 = t3 = err = 0
        for (names, failed), item in zip(outs, prepared):
            if failed:
                err += 1; continue
            low = [n.casefold() for n in names]
            t1 += int(bool(low) and low[0] == item["expected"])
            t3 += int(item["expected"] in low[:3])
        n = len(prepared)
        results[name] = {"top1": t1 / n, "top3": t3 / n, "err": err, "n": n}

    # ---- report ----
    print(f"\n{'='*56}\nBASELINE MODEL COMPARISON (full pipeline: LLM + KG + RAG)")
    print(f"{'model':<18}{'n':>5}{'Top-1':>10}{'Top-3':>10}{'errors':>9}")
    for name, _, _, _ in MODELS:
        if name in results:
            r = results[name]
            print(f"{name:<18}{r['n']:>5}{r['top1']:>10.1%}{r['top3']:>10.1%}{r['err']:>9}")
    if not results:
        print("  (no models ran — set OPENAI_API_KEY and/or SILICONFLOW_API_KEY in .env)")
        return

    OUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    with OUT_CSV.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["model", "n", "top1", "top3", "errors"])
        for name in results:
            r = results[name]
            w.writerow([name, r["n"], round(r["top1"], 3), round(r["top3"], 3), r["err"]])
    print(f"\nSaved -> {OUT_CSV}")


if __name__ == "__main__":
    main()
