"""Explainability metric for the RuralDoc baseline comparison.

For each model we measure how well its diagnosis is EXPLAINED, two ways:

  1. Evidence Grounding (%) - automatic & reproducible. The fraction of the
     predicted disease's knowledge-graph diagnostic facts (symptoms / visual
     features / key differences) that the model's own reasoning actually cites.
     High = the explanation is faithful to the supplied KG evidence, not generic
     or hallucinated.

  2. Explanation Quality (0-100) - an LLM judge (GPT-5) rates how well each
     explanation justifies the diagnosis with specific evidence and rules out
     alternatives.

Writes outputs/explainability.json for the analysis PDF.

Usage:
    python scripts/eval_explainability.py
"""

from __future__ import annotations

import csv
import json
import re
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
OUT = PROJECT_ROOT / "outputs" / "explainability.json"

MODELS = [
    ("GPT-5", "openai", "gpt-5-nano", 8),
    ("Qwen2.5-72B", "siliconflow", "Qwen/Qwen2.5-72B-Instruct", 6),
    ("DeepSeek-V3", "siliconflow", "deepseek-ai/DeepSeek-V3", 6),
    ("Gemma-4-31B", "siliconflow", "google/gemma-4-31B-it", 6),
]
JUDGE_MODEL, JUDGE_PROVIDER = "gpt-5-nano", "openai"

GROUND_RELS = {"has_symptom", "has_visual_feature", "key_diagnostic_difference"}


def _tokens(s: str, minlen: int = 4) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]+", str(s).lower()) if len(t) >= minlen}


def grounding_score(reasoning: str, facts: list[str]) -> float:
    """Fraction of KG facts whose distinctive words appear in the reasoning."""
    if not facts:
        return 0.0
    rtok = _tokens(reasoning, 4)
    cited = 0
    for f in facts:
        ftok = _tokens(f, 4)
        if not ftok:
            continue
        overlap = len(rtok & ftok)
        # cited if >=2 distinctive words match, or a clear majority of a short fact
        if overlap >= 2 or (ftok and overlap / len(ftok) >= 0.5):
            cited += 1
    return cited / len(facts)


def judge_prompt(symptom: str, disease: str, reasoning: str, kg_facts: list[str]) -> str:
    return (
        "You are grading how well an AI's explanation justifies a skin-disease "
        "diagnosis. Score 0-100 based on: (a) does it cite specific clinical "
        "evidence, (b) is it clinically coherent, (c) does it explain why this "
        "disease over alternatives.\n\n"
        f"Patient symptoms: {symptom}\n"
        f"Predicted disease: {disease}\n"
        f"AI explanation: {reasoning}\n"
        f"Available knowledge-graph facts: {kg_facts}\n\n"
        'Respond ONLY with JSON: {"score": <0-100 integer>}'
    )


def main() -> None:
    with TEST_CASES.open(newline="", encoding="utf-8-sig") as f:
        cases = list(csv.DictReader(f))
    kg = KGReasoner(KG_EDGES_CSV)
    rag = DermNetTableRetriever(DERMNET_KNOWLEDGE_CSV)

    prepared = []
    for c in cases:
        s = (c.get("symptom_text") or "").strip()
        cands = [x.strip() for x in (c.get("candidate_diseases") or "").split(";") if x.strip()]
        ranked = kg.score_candidates(s, cands)
        ctx = rag.retrieve_by_diseases([r["disease_name"] for r in ranked])
        prepared.append({"symptom": s,
                         "prompt": build_prompt(s, cands, ranked, ctx)})

    def disease_facts(disease: str) -> list[str]:
        return [f["target"] for f in kg.get_facts(disease) if f["relation"] in GROUND_RELS]

    judge_ready = llm_available(JUDGE_PROVIDER)
    results = {}
    for mname, provider, model_id, workers in MODELS:
        if not llm_available(provider):
            print(f"skip {mname} (no key)"); continue
        print(f"explainability: {mname} ...", flush=True)

        def run_case(item, model_id=model_id, provider=provider):
            try:
                resp = call_llm_json(item["prompt"], model=model_id, provider=provider)
            except LLMError:
                return None
            ranked = resp.get("ranked_diseases") or []
            if not ranked:
                return None
            top = ranked[0]
            name = top.get("disease_name") if isinstance(top, dict) else (top if isinstance(top, str) else None)
            reasoning = top.get("reasoning", "") if isinstance(top, dict) else ""
            if not name:
                return None
            return {"symptom": item["symptom"], "disease": str(name).strip(),
                    "reasoning": str(reasoning), "facts": disease_facts(str(name).strip())}

        with ThreadPoolExecutor(max_workers=workers) as ex:
            cases_out = [r for r in ex.map(run_case, prepared) if r]

        grounds = [grounding_score(c["reasoning"], c["facts"]) for c in cases_out if c["reasoning"]]
        avg_ground = sum(grounds) / len(grounds) if grounds else 0.0

        avg_judge = None
        if judge_ready and cases_out:
            def judge_one(c):
                try:
                    r = call_llm_json(judge_prompt(c["symptom"], c["disease"], c["reasoning"], c["facts"]),
                                      model=JUDGE_MODEL, provider=JUDGE_PROVIDER)
                    return float(r.get("score", 0))
                except Exception:
                    return None
            with ThreadPoolExecutor(max_workers=8) as ex:
                scores = [s for s in ex.map(judge_one, [c for c in cases_out if c["reasoning"]]) if s is not None]
            avg_judge = sum(scores) / len(scores) if scores else None

        results[mname] = {"grounding": round(avg_ground, 3),
                          "judge": round(avg_judge, 1) if avg_judge is not None else None,
                          "n": len(cases_out)}
        print(f"  {mname}: grounding {avg_ground:.0%}"
              + (f", judge {avg_judge:.0f}/100" if avg_judge is not None else ""))

    OUT.parent.mkdir(parents=True, exist_ok=True)
    json.dump(results, OUT.open("w"), indent=2)
    print(f"\n{'='*50}\nEXPLAINABILITY")
    print(f"{'model':<16}{'Grounding':>12}{'Quality/100':>14}")
    for m, r in results.items():
        print(f"{m:<16}{r['grounding']*100:>11.0f}%{(str(r['judge']) if r['judge'] else '-'):>14}")
    print(f"\nSaved -> {OUT}")


if __name__ == "__main__":
    main()
