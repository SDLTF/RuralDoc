"""Table-based retrieval of DermNet reference content."""

from __future__ import annotations

from pathlib import Path

import pandas as pd


REFERENCE_FIELDS = (
    "disease_name",
    "summary",
    "symptoms",
    "visual_features",
    "distinguishing_features",
    "treatment_summary",
    "medicine_examples",
    "medicine_notes",
    "referral_warning",
    "follow_up_questions",
    "source_url",
)


class DermNetTableRetriever:
    """Retrieve reference rows by disease name without vector dependencies."""

    def __init__(self, knowledge_path: str | Path):
        self.knowledge_path = Path(knowledge_path)
        self.df = pd.DataFrame()
        if not self.knowledge_path.is_file():
            return
        try:
            self.df = pd.read_csv(self.knowledge_path)
        except (OSError, pd.errors.ParserError, pd.errors.EmptyDataError):
            self.df = pd.DataFrame()

    def retrieve_by_diseases(self, disease_names: list[str]) -> list[dict]:
        if self.df.empty or "disease_name" not in self.df.columns:
            return []

        available_fields = [field for field in REFERENCE_FIELDS if field in self.df.columns]
        lookup: dict[str, list[dict]] = {}
        for _, row in self.df.loc[:, available_fields].iterrows():
            name = row.get("disease_name")
            if pd.isna(name):
                continue
            clean_row = {
                field: value
                for field, value in row.items()
                if not pd.isna(value) and str(value).strip()
            }
            lookup.setdefault(str(name).strip().casefold(), []).append(clean_row)

        results: list[dict] = []
        for disease_name in disease_names or []:
            key = str(disease_name).strip().casefold()
            results.extend(lookup.get(key, []))
        return results
