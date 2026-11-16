"""Build prompts from RuralDoc's text, KG, and retrieved reference context."""

from __future__ import annotations

import json


def build_prompt(
    symptom_text: str,
    candidate_diseases: list[str],
    kg_results: list[dict] | None,
    dermnet_context: list[dict] | None,
    image_evidence: dict | None = None,
) -> str:
    """Return an LLM-ready prompt without making an external model call.

    Passing ``kg_results=None`` or ``dermnet_context=None`` OMITS that section
    entirely — used by the ablation study to toggle KG / RAG on and off.
    """
    candidates = ", ".join(candidate_diseases) if candidate_diseases else "None provided"

    sections = []
    if image_evidence:
        visual = json.dumps(image_evidence.get("candidates", []), ensure_ascii=False)
        note = (
            " (LOW visual confidence — the photo does not clearly match the "
            "reference images; weight the symptom text more heavily)"
            if image_evidence.get("uncertain")
            else ""
        )
        sections.append(
            f"Image retrieval evidence (visually most-similar diseases){note}:\n{visual}"
        )
    if kg_results is not None:
        sections.append(
            "Ranked knowledge-graph diagnostic evidence:\n"
            + json.dumps(kg_results, indent=2, ensure_ascii=False)
        )
    if dermnet_context is not None:
        sections.append(
            "Retrieved DermNet reference context:\n"
            + json.dumps(dermnet_context, indent=2, ensure_ascii=False)
        )

    evidence_block = ("\n\n" + "\n\n".join(sections)) if sections else ""

    if kg_results is not None:
        guidance = (
            "Use KG evidence for diagnostic reasoning. Use the retrieved reference "
            "context, including treatment and medicine fields, only as reference "
            "context. Do not treat treatment or medicine information as KG reasoning "
            "evidence."
        )
    else:
        guidance = (
            "Reason from the patient's symptom description and your own medical "
            "knowledge to rank the candidate diseases."
        )

    return f"""You are RuralDoc, a healthcare decision-support assistant for rural and resource-limited settings.

Patient symptom description:
{symptom_text or "No symptom text provided."}

Candidate diseases:
{candidates}{evidence_block}

{guidance}

Respond ONLY with a valid JSON object (no markdown, no code fences, no prose outside the JSON) using exactly this schema:
{{
  "ranked_diseases": [
    {{"disease_name": "<one of the candidate diseases>", "confidence": "high|medium|low", "reasoning": "<why, citing the supplied evidence>"}}
  ],
  "key_diagnostic_differences": "<how to tell the leading possibilities apart>",
  "follow_up_questions": ["<question to help distinguish them>", "..."],
  "treatment_suggestions": "<general, rural-appropriate treatment guidance>",
  "referral_recommendation": "<whether/when to refer to a clinic or hospital>",
  "warning_signs": "<red-flag symptoms that require urgent care>"
}}

Order "ranked_diseases" from most to least likely, drawn from the candidate diseases.

Safety instruction: Do not give a definitive diagnosis. Recommend clinical review when needed.
""".strip()
