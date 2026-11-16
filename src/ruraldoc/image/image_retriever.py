"""Image-based candidate retrieval for RuralDoc.

Encodes a query photo with DINOv2, finds the most similar reference images in the
prebuilt embedding index, and aggregates their labels into ranked candidate
diseases. This is Stage 1 of the pipeline: it proposes WHICH diseases to
consider; the KG + LLM then decide and explain.

Build the index first with scripts/build_embeddings.py.
"""

from __future__ import annotations

import csv
from pathlib import Path

import numpy as np

from ruraldoc.config import IMAGES_DIR
from ruraldoc.image.encoder import DinoV2Encoder

EMB_NPY = IMAGES_DIR / "embeddings.npy"
EMB_META = IMAGES_DIR / "embeddings_meta.csv"

# If the best match is less similar than this, the photo doesn't clearly resemble
# anything in our reference set -> flag as uncertain rather than guess.
DEFAULT_CONFIDENCE_THRESHOLD = 0.45


class ImageRetriever:
    def __init__(
        self,
        embeddings_path: str | Path = EMB_NPY,
        meta_path: str | Path = EMB_META,
        model_name: str = "facebook/dinov2-small",
        confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD,
    ):
        self.embeddings_path = Path(embeddings_path)
        self.meta_path = Path(meta_path)
        self.model_name = model_name
        self.confidence_threshold = confidence_threshold
        self._encoder: DinoV2Encoder | None = None
        self._embeddings: np.ndarray | None = None
        self._meta: list[dict] = []
        self._load_index()

    def _load_index(self) -> None:
        if self.embeddings_path.is_file() and self.meta_path.is_file():
            self._embeddings = np.load(self.embeddings_path)
            with self.meta_path.open(newline="", encoding="utf-8") as f:
                self._meta = list(csv.DictReader(f))

    @property
    def is_ready(self) -> bool:
        return self._embeddings is not None and len(self._meta) > 0

    @property
    def encoder(self) -> DinoV2Encoder:
        if self._encoder is None:  # lazy: only load the model when first needed
            self._encoder = DinoV2Encoder(model_name=self.model_name)
        return self._encoder

    def retrieve_candidates(
        self,
        image_path: str | Path,
        top_k: int = 3,
        n_neighbors: int = 20,
    ) -> dict:
        """Return ranked candidate diseases for a query photo.

        Aggregates the labels of the n_neighbors most similar reference images,
        weighting each vote by its cosine similarity.
        """
        if not self.is_ready:
            raise RuntimeError(
                "Embedding index not found. Run scripts/build_embeddings.py first."
            )

        query = self.encoder.encode_path(image_path).astype("float32")
        sims = self._embeddings @ query  # cosine (both L2-normalized)
        order = np.argsort(-sims)[:n_neighbors]

        scores: dict[str, float] = {}
        counts: dict[str, int] = {}
        for idx in order:
            disease = self._meta[idx]["disease_name"]
            scores[disease] = scores.get(disease, 0.0) + float(sims[idx])
            counts[disease] = counts.get(disease, 0) + 1

        ranked = sorted(scores.items(), key=lambda kv: -kv[1])
        total = sum(scores.values()) or 1.0
        candidates = [
            {
                "disease_name": name,
                "vote_score": round(score, 4),
                "neighbor_count": counts[name],
                "share": round(score / total, 3),
            }
            for name, score in ranked[:top_k]
        ]

        best_similarity = float(sims[order[0]])
        return {
            "candidates": candidates,
            "candidate_names": [c["disease_name"] for c in candidates],
            "best_similarity": round(best_similarity, 3),
            "uncertain": best_similarity < self.confidence_threshold,
        }
