"""Deterministic, API-free response assembly for the RuralDoc demo.

This module keeps the web demo usable when no LLM provider is configured.  It
does not attempt open-ended diagnosis: it exposes the KG matches and copies
reviewed reference fields from the bundled DermNet table into the response
schema expected by the UI.
"""

from __future__ import annotations

from typing import Any


GENERIC_QUESTIONS = [
    "Where on the body is the skin problem?",
    "When did it start, and is it changing or spreading?",
    "Is it itchy, painful, bleeding, crusted, or not healing?",
    "Has anyone in close contact developed similar symptoms?",
]


def _split_semicolon(value: Any, *, limit: int = 5) -> list[str]:
    if not isinstance(value, str):
        return []
    return [part.strip() for part in value.split(";") if part.strip()][:limit]


def _context_lookup(rows: list[dict] | None) -> dict[str, dict]:
    lookup: dict[str, dict] = {}
    for row in rows or []:
        name = str(row.get("disease_name") or "").strip()
        if name:
            lookup[name.casefold()] = row
    return lookup


def build_offline_response(
    ranked_diseases: list[dict] | None,
    retrieved_context: list[dict] | None,
) -> dict:
    """Return a conservative UI response without calling an external model."""
    ranked = [
        item
        for item in (ranked_diseases or [])
        if item.get("disease_name") and int(item.get("kg_score") or 0) > 0
    ][:3]
    context = _context_lookup(retrieved_context)

    if not ranked:
        return {
            "ranked_diseases": [],
            "key_diagnostic_differences": (
                "The offline knowledge graph did not find a reliable English "
                "symptom match."
            ),
            "follow_up_questions": GENERIC_QUESTIONS,
            "treatment_suggestions": (
                "This offline research demo cannot identify a likely condition "
                "from the supplied description. Keep the area clean, avoid "
                "unverified treatments, and seek clinical assessment if it is "
                "persistent, worsening, painful, bleeding, or unclear."
            ),
            "referral_recommendation": (
                "Consult a healthcare professional for an examination rather "
                "than relying on this demo."
            ),
            "warning_signs": (
                "rapid change, severe pain, fever, spreading redness, pus, "
                "bleeding, ulceration, or a lesion that does not heal"
            ),
            "response_mode": "offline",
        }

    top_score = max(int(item.get("kg_score") or 0) for item in ranked)
    disease_outputs: list[dict] = []
    differences: list[str] = []

    for index, item in enumerate(ranked):
        name = str(item["disease_name"])
        score = int(item.get("kg_score") or 0)
        matched = [
            str(fact.get("target") or "").strip()
            for fact in item.get("matched_facts") or []
            if fact.get("target")
        ]
        row = context.get(name.casefold(), {})
        if matched:
            reasoning = "Matched KG features: " + "; ".join(matched[:3])
        else:
            reasoning = str(row.get("summary") or "Bundled reference candidate.")

        confidence = "medium" if index == 0 and score == top_score and score >= 2 else "low"
        disease_outputs.append(
            {
                "disease_name": name,
                "confidence": confidence,
                "reasoning": reasoning,
            }
        )
        distinguishing = str(row.get("distinguishing_features") or "").strip()
        if distinguishing:
            differences.append(f"{name}: {distinguishing}")

    top_row = context.get(str(ranked[0]["disease_name"]).casefold(), {})
    questions = _split_semicolon(top_row.get("follow_up_questions"))
    treatment = str(top_row.get("treatment_summary") or "").strip()
    referral = str(top_row.get("referral_warning") or "").strip()

    return {
        "ranked_diseases": disease_outputs,
        "key_diagnostic_differences": " | ".join(differences[:3]),
        "follow_up_questions": questions or GENERIC_QUESTIONS,
        "treatment_suggestions": (
            "Reference summary only (not a diagnosis or prescription): "
            + (treatment or "Seek clinical advice before starting treatment.")
        ),
        "referral_recommendation": referral
        or "Seek clinical review if the condition persists, worsens, or is unclear.",
        "warning_signs": (
            "rapid change, severe pain, fever, spreading redness, pus, bleeding, "
            "ulceration, or a lesion that does not heal"
        ),
        "response_mode": "offline",
    }
