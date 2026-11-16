"""Build the reference embedding index for RuralDoc image retrieval.

Encodes the reference images listed in image_index.csv with DINOv2 and writes:
  data/processed/images/embeddings.npy        (N x dim, L2-normalized float32)
  data/processed/images/embeddings_meta.csv   (row i <-> embeddings[i])
  data/processed/images/faiss.index           (cosine / inner-product index)

To keep retrieval fair despite heavy class imbalance (e.g. 13k nevus vs 60
contact dermatitis), each disease is capped to --max-per-class images (sampled
deterministically). Only ORIGINAL reference images are here; test/augmented
images live elsewhere and never enter this index.

Usage:
    python scripts/build_embeddings.py                    # full build
    python scripts/build_embeddings.py --max-per-class 20 # quick smoke test
"""

from __future__ import annotations

import argparse
import csv
import random
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
from PIL import Image
from tqdm import tqdm

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from ruraldoc.image.encoder import DinoV2Encoder  # noqa: E402

IMAGES_DIR = PROJECT_ROOT / "data" / "processed" / "images"
IMAGE_INDEX_CSV = IMAGES_DIR / "image_index.csv"
TEST_INDEX_CSV = IMAGES_DIR / "test_index.csv"  # held-out; must NEVER be embedded


def _test_image_ids() -> set[str]:
    """Image ids held out for evaluation — excluded from the reference index."""
    ids: set[str] = set()
    if TEST_INDEX_CSV.is_file():
        with TEST_INDEX_CSV.open(newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                ids.add(r["image_id"])
    return ids


def _select_rows(rows: list[dict], max_per_class: int, seed: int) -> list[dict]:
    """Cap each disease to at most max_per_class images (deterministic sample)."""
    by_disease: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_disease[r["disease_name"]].append(r)
    rng = random.Random(seed)
    selected: list[dict] = []
    for disease, items in sorted(by_disease.items()):
        if len(items) > max_per_class:
            items = rng.sample(items, max_per_class)
        selected.extend(items)
    return selected


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-per-class", type=int, default=800)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--model", default="facebook/dinov2-small")
    parser.add_argument("--out-suffix", default="",
                        help="suffix for outputs, e.g. _base -> embeddings_base.npy")
    args = parser.parse_args()

    emb_npy = IMAGES_DIR / f"embeddings{args.out_suffix}.npy"
    emb_meta = IMAGES_DIR / f"embeddings{args.out_suffix}_meta.csv"
    faiss_index = IMAGES_DIR / f"faiss{args.out_suffix}.index"

    if not IMAGE_INDEX_CSV.is_file():
        raise SystemExit(f"image_index.csv not found: {IMAGE_INDEX_CSV}")

    with IMAGE_INDEX_CSV.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    # Exclude held-out test images so the reference index never sees them.
    test_ids = _test_image_ids()
    kept_rows = [r for r in rows if r["image_id"] not in test_ids]
    excluded = len(rows) - len(kept_rows)
    print(f"Excluded {excluded} held-out test images from the reference index.")

    selected = _select_rows(kept_rows, args.max_per_class, args.seed)
    print(f"Selected {len(selected)} of {len(kept_rows)} images "
          f"(capped at {args.max_per_class}/disease).")

    encoder = DinoV2Encoder(model_name=args.model, batch_size=args.batch_size)
    print(f"Encoder: {args.model} on {encoder.device}, dim={encoder.dim}")

    vectors: list[np.ndarray] = []
    meta: list[dict] = []
    failed = 0

    batch_imgs: list[Image.Image] = []
    batch_rows: list[dict] = []

    def flush():
        nonlocal batch_imgs, batch_rows
        if not batch_imgs:
            return
        emb = encoder.encode_images(batch_imgs)
        vectors.append(emb)
        meta.extend(batch_rows)
        batch_imgs, batch_rows = [], []

    for row in tqdm(selected, desc="encoding"):
        path = PROJECT_ROOT / row["image_path"]
        try:
            img = Image.open(path).convert("RGB")
        except Exception:  # noqa: BLE001 - skip unreadable images
            failed += 1
            continue
        batch_imgs.append(img)
        batch_rows.append(row)
        if len(batch_imgs) >= args.batch_size:
            flush()
    flush()

    if not vectors:
        raise SystemExit("No images could be encoded — check image paths.")

    embeddings = np.concatenate(vectors, axis=0).astype("float32")
    print(f"\nEncoded {embeddings.shape[0]} images "
          f"(dim={embeddings.shape[1]}); {failed} failed to load.")

    IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    np.save(emb_npy, embeddings)
    with emb_meta.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f, fieldnames=["image_id", "disease_name", "image_path", "dataset"]
        )
        writer.writeheader()
        for r in meta:
            writer.writerow({k: r.get(k, "") for k in writer.fieldnames})

    # FAISS: inner product over L2-normalized vectors == cosine similarity.
    try:
        import faiss

        index = faiss.IndexFlatIP(embeddings.shape[1])
        index.add(embeddings)
        faiss.write_index(index, str(faiss_index))
        print(f"Wrote {emb_npy.name}, {emb_meta.name}, {faiss_index.name}")
    except Exception as exc:  # noqa: BLE001 - FAISS optional; numpy fallback works
        print(f"Wrote {emb_npy.name}, {emb_meta.name} (FAISS skipped: {exc})")


if __name__ == "__main__":
    main()
