"""RuralDoc Version 1 text + KG + RAG pipeline."""

from __future__ import annotations

from pathlib import Path

from ruraldoc.config import DERMNET_KNOWLEDGE_CSV, KG_EDGES_CSV
from ruraldoc.kg.kg_reasoner import KGReasoner
from ruraldoc.llm.client import LLMError, call_llm_json, llm_available
from ruraldoc.llm.prompt_builder import build_prompt
from ruraldoc.offline_response import build_offline_response
from ruraldoc.rag.text_retriever import DermNetTableRetriever


class RuralDocPipeline:
    """Combine explainable KG ranking with table-based reference retrieval."""

    def __init__(
        self,
        kg_edges_path: str | Path = KG_EDGES_CSV,
        dermnet_knowledge_path: str | Path = DERMNET_KNOWLEDGE_CSV,
    ):
        self.kg_reasoner = KGReasoner(kg_edges_path)
        self.retriever = DermNetTableRetriever(dermnet_knowledge_path)
        self._image_retriever = None  # lazy: only load DINOv2 when an image is used

    def _get_image_retriever(self):
        if self._image_retriever is None:
            from ruraldoc.image.image_retriever import ImageRetriever

            self._image_retriever = ImageRetriever()
        return self._image_retriever

    def run(
        self,
        symptom_text: str,
        candidate_diseases: list[str] | None = None,
        *,
        image_path: str | Path | None = None,
        call_model: bool = True,
    ) -> dict:
        # Stage 1: if a photo is given, retrieve visual candidate diseases from
        # the embedding index. Explicit candidate_diseases still take precedence.
        image_result = None
        if image_path is not None:
            retriever = self._get_image_retriever()
            if retriever.is_ready:
                image_result = retriever.retrieve_candidates(image_path)
                if not candidate_diseases:
                    candidate_diseases = image_result["candidate_names"]

        candidate_diseases = candidate_diseases or []
        ranked_diseases = self.kg_reasoner.score_candidates(
            symptom_text, candidate_diseases
        )
        ranked_names = [item["disease_name"] for item in ranked_diseases]
        retrieved_context = self.retriever.retrieve_by_diseases(ranked_names)
        prompt = build_prompt(
            symptom_text=symptom_text,
            candidate_diseases=candidate_diseases,
            kg_results=ranked_diseases,
            dermnet_context=retrieved_context,
            image_evidence=image_result,
        )

        # Call the LLM to turn the assembled evidence into an actual diagnosis.
        # If no API key is configured, stay in offline mode and return the
        # prompt + KG ranking only, so the pipeline still runs end to end.
        llm_response: dict | None = None
        llm_error: str | None = None
        response_mode: str | None = None
        if call_model and llm_available():
            try:
                llm_response = call_llm_json(prompt)
                response_mode = "llm"
            except LLMError as exc:
                llm_error = str(exc)
                llm_response = build_offline_response(ranked_diseases, retrieved_context)
                response_mode = "offline"
        elif call_model:
            llm_error = "No OPENAI_API_KEY configured; using offline KG + reference mode."
            llm_response = build_offline_response(ranked_diseases, retrieved_context)
            response_mode = "offline"

        return {
            "ranked_diseases": ranked_diseases,
            "retrieved_context": retrieved_context,
            "image_result": image_result,
            "prompt": prompt,
            "llm_response": llm_response,
            "llm_error": llm_error,
            "response_mode": response_mode,
        }


def run_ruraldoc_case(
    symptom_text: str,
    candidate_diseases: list[str],
    *,
    call_model: bool = True,
) -> dict:
    """Run one case: KG ranking + RAG context + an LLM diagnosis.

    ``candidate_diseases`` are manually provided for the text-only version; in
    the image version they will come from the CLIP image retriever.
    """
    return RuralDocPipeline().run(
        symptom_text, candidate_diseases, call_model=call_model
    )
