"""DINOv2 image encoder for RuralDoc image retrieval.

Turns a skin image into a normalized embedding vector. Used both to build the
reference embedding index (build_embeddings.py) and to encode a user's query
photo at retrieval time. Runs on Apple GPU (MPS) when available, else CPU.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import torch
from PIL import Image
from transformers import AutoImageProcessor, AutoModel


DEFAULT_MODEL = "facebook/dinov2-small"  # 384-dim; swap to dinov2-base for more quality


class DinoV2Encoder:
    def __init__(
        self,
        model_name: str = DEFAULT_MODEL,
        device: str | None = None,
        batch_size: int = 32,
    ):
        self.model_name = model_name
        self.batch_size = batch_size
        if device is None:
            device = "mps" if torch.backends.mps.is_available() else "cpu"
        self.device = device
        self.processor = AutoImageProcessor.from_pretrained(model_name)
        self.model = AutoModel.from_pretrained(model_name).to(self.device).eval()

    @property
    def dim(self) -> int:
        return int(self.model.config.hidden_size)

    @torch.no_grad()
    def encode_images(self, images: list[Image.Image]) -> np.ndarray:
        """Encode PIL images -> L2-normalized embeddings (float32, N x dim)."""
        inputs = self.processor(images=images, return_tensors="pt").to(self.device)
        outputs = self.model(**inputs)
        # CLS token is a strong global descriptor for DINOv2.
        emb = outputs.last_hidden_state[:, 0]
        emb = torch.nn.functional.normalize(emb, dim=1)
        return emb.cpu().numpy().astype("float32")

    def encode_path(self, image_path: str | Path) -> np.ndarray:
        """Encode a single image file -> one normalized vector (dim,)."""
        img = Image.open(image_path).convert("RGB")
        return self.encode_images([img])[0]
