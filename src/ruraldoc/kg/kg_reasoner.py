"""Lightweight, explainable reasoning over the RuralDoc knowledge graph."""

from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path

import pandas as pd


CORE_RELATIONS = {
    "has_category",
    "has_subcategory",
    "includes_disease",
    "has_symptom",
    "has_visual_feature",
    "key_diagnostic_difference",
    "similar_to",
    "requires_referral_if",
}

SCORING_RELATIONS = {
    "has_symptom",
    "has_visual_feature",
    "key_diagnostic_difference",
    "requires_referral_if",
}


def _tokens(value: object) -> set[str]:
    """Return normalized words while ignoring punctuation and tiny fragments."""
    return {
        token
        for token in re.findall(r"[a-z0-9]+", str(value).casefold())
        if len(token) > 2
    }


class KGReasoner:
    """Rank candidate diseases using token overlap with diagnostic KG facts."""

    def __init__(self, edges_path: str | Path):
        self.edges_path = Path(edges_path)
        self.edges_df = pd.DataFrame(columns=["source", "relation", "target"])
        self.facts_by_source: dict[str, list[dict[str, str]]] = defaultdict(list)
        self._source_names: dict[str, str] = {}
        self._load_edges()

    def _load_edges(self) -> None:
        if not self.edges_path.is_file():
            return

        try:
            edges = pd.read_csv(self.edges_path)
        except (OSError, pd.errors.ParserError, pd.errors.EmptyDataError):
            return

        required_columns = {"source", "relation", "target"}
        if not required_columns.issubset(edges.columns):
            return

        self.edges_df = edges
        for row in edges.loc[:, ["source", "relation", "target"]].itertuples(index=False):
            if pd.isna(row.source) or pd.isna(row.relation) or pd.isna(row.target):
                continue

            source = str(row.source).strip()
            relation = str(row.relation).strip()
            target = str(row.target).strip()
            if not source or not target or relation not in CORE_RELATIONS:
                continue

            source_key = source.casefold()
            self._source_names.setdefault(source_key, source)
            self.facts_by_source[source_key].append(
                {"relation": relation, "target": target}
            )

    def get_facts(self, disease_name: str) -> list[dict[str, str]]:
        """Return all core outgoing KG facts for a disease, case-insensitively."""
        if not isinstance(disease_name, str):
            return []
        return list(self.facts_by_source.get(disease_name.strip().casefold(), []))

    def score_candidates(
        self, symptom_text: str, candidate_diseases: list[str]
    ) -> list[dict]:
        """Score each candidate by the number of diagnostic facts sharing a token."""
        symptom_tokens = _tokens(symptom_text or "")
        results: list[dict] = []

        for position, candidate in enumerate(candidate_diseases or []):
            disease_name = str(candidate).strip()
            if not disease_name:
                continue

            all_facts = self.get_facts(disease_name)
            matched_facts = [
                fact
                for fact in all_facts
                if fact["relation"] in SCORING_RELATIONS
                and symptom_tokens.intersection(_tokens(fact["target"]))
            ]
            results.append(
                {
                    "disease_name": disease_name,
                    "kg_score": len(matched_facts),
                    "matched_facts": matched_facts,
                    "all_facts": all_facts,
                    "_position": position,
                }
            )

        results.sort(key=lambda item: (-item["kg_score"], item["_position"]))
        for item in results:
            item.pop("_position")
        return results
