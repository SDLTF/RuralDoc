"""Run RuralDoc against the CSV test cases and report accuracy.

If an OPENAI_API_KEY is configured, each case is scored on the LLM's ranked
diagnosis. Otherwise the demo runs in offline mode and scores the KG ranking,
so it still works end to end without a key.
"""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from ruraldoc.pipeline import run_ruraldoc_case  # noqa: E402


TEST_CASES_CSV = PROJECT_ROOT / "data" / "test_cases" / "test_cases.csv"
OUTPUT_CSV = PROJECT_ROOT / "outputs" / "demo_results.csv"


def _parse_candidates(value: str) -> list[str]:
    return [candidate.strip() for candidate in (value or "").split(";") if candidate.strip()]


def _llm_ranked_names(llm_response: dict | None) -> list[str]:
    """Extract the LLM's ranked disease names, if it returned any."""
    if not isinstance(llm_response, dict):
        return []
    ranked = llm_response.get("ranked_diseases") or []
    names = []
    for item in ranked:
        if isinstance(item, dict) and item.get("disease_name"):
            names.append(str(item["disease_name"]).strip())
    return names


def main() -> None:
    if not TEST_CASES_CSV.is_file():
        print(f"Test case file not found: {TEST_CASES_CSV}", file=sys.stderr)
        return

    output_rows: list[dict] = []
    top_1_correct = 0
    top_3_correct = 0
    used_llm = False

    with TEST_CASES_CSV.open(newline="", encoding="utf-8-sig") as test_file:
        test_cases = list(csv.DictReader(test_file))

    for case in test_cases:
        case_id = (case.get("case_id") or "").strip()
        symptom_text = (case.get("symptom_text") or "").strip()
        expected = (case.get("expected_disease") or "").strip()
        candidates = _parse_candidates(case.get("candidate_diseases") or "")

        result = run_ruraldoc_case(symptom_text, candidates)
        kg_ranked = result["ranked_diseases"]
        kg_names = [item["disease_name"] for item in kg_ranked]
        llm_response = result.get("llm_response")
        llm_error = result.get("llm_error")
        llm_names = _llm_ranked_names(llm_response)

        # Score on the LLM diagnosis when available, otherwise the KG ranking.
        scoring_names = llm_names if llm_names else kg_names
        if llm_names:
            used_llm = True

        expected_key = expected.casefold()
        is_top_1 = bool(scoring_names and scoring_names[0].casefold() == expected_key)
        is_top_3 = any(name.casefold() == expected_key for name in scoring_names[:3])
        top_1_correct += int(is_top_1)
        top_3_correct += int(is_top_3)

        print(f"\n{'=' * 72}\nCase ID: {case_id}")
        print(f"Symptom text: {symptom_text}")
        print(f"Expected disease: {expected}")
        print("KG-ranked candidates:")
        for rank, item in enumerate(kg_ranked, start=1):
            print(f"  {rank}. {item['disease_name']} (KG score: {item['kg_score']})")

        if llm_names:
            print("LLM diagnosis (ranked):")
            for rank, item in enumerate(llm_response["ranked_diseases"], start=1):
                name = item.get("disease_name", "?")
                conf = item.get("confidence", "?")
                reason = item.get("reasoning", "")
                print(f"  {rank}. {name} [{conf}] - {reason}")
            print(f"Referral: {llm_response.get('referral_recommendation', '')}")
            print(f"Warning signs: {llm_response.get('warning_signs', '')}")
            follow_ups = llm_response.get("follow_up_questions") or []
            if follow_ups:
                print("Follow-up questions:")
                for q in follow_ups:
                    print(f"  - {q}")
        else:
            print(f"LLM diagnosis: (offline) {llm_error or 'no response'}")

        output_rows.append(
            {
                "case_id": case_id,
                "symptom_text": symptom_text,
                "expected_disease": expected,
                "candidate_diseases": ";".join(candidates),
                "kg_ranked_diseases": ";".join(kg_names),
                "llm_ranked_diseases": ";".join(llm_names),
                "top_disease": scoring_names[0] if scoring_names else "",
                "top_1_correct": int(is_top_1),
                "top_3_correct": int(is_top_3),
                "llm_response": json.dumps(llm_response, ensure_ascii=False)
                if llm_response
                else "",
                "llm_error": llm_error or "",
            }
        )

    case_count = len(test_cases)
    top_1_accuracy = top_1_correct / case_count if case_count else 0.0
    top_3_accuracy = top_3_correct / case_count if case_count else 0.0
    mode = "LLM diagnosis" if used_llm else "KG ranking (offline — no API key)"
    print(f"\n{'=' * 72}")
    print(f"Scored on: {mode}")
    print(f"Top-1 accuracy: {top_1_accuracy:.2%} ({top_1_correct}/{case_count})")
    print(f"Top-3 accuracy: {top_3_accuracy:.2%} ({top_3_correct}/{case_count})")

    OUTPUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = list(output_rows[0]) if output_rows else ["case_id"]
    with OUTPUT_CSV.open("w", newline="", encoding="utf-8") as output_file:
        writer = csv.DictWriter(output_file, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(output_rows)
    print(f"Results saved to: {OUTPUT_CSV}")


if __name__ == "__main__":
    main()
