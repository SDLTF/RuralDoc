"""Build the SEALED test index from the ISIC 2019 official test set.

The ISIC test images (data/raw/isic/test_images/) were never ingested into the
reference index or the embeddings, so they are a genuinely held-out benchmark.
This writes data/processed/images/test_index.csv, filtered to our 7 neoplastic
diseases. This file is for EVALUATION ONLY — it never feeds the retrieval index.

Covers the 7 neoplastic diseases only (ISIC's classes). The 5 inflammatory /
infectious diseases get their held-out test split separately (make_splits.py).

Usage:
    python scripts/build_test_index.py            # dry run
    python scripts/build_test_index.py --write     # write test_index.csv
"""

from __future__ import annotations

import argparse
import csv
from collections import Counter
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
TEST_DIR = PROJECT_ROOT / "data" / "raw" / "isic"
GROUNDTRUTH = TEST_DIR / "test_csv" / "ISIC_2019_Test_GroundTruth.csv"
METADATA = TEST_DIR / "test_csv" / "ISIC_2019_Test_Metadata.csv"
IMAGES_DIR = TEST_DIR / "test_images"
TEST_INDEX_CSV = PROJECT_ROOT / "data" / "processed" / "images" / "test_index.csv"

SEB = "Seborrheic keratosis / benign keratosis-like lesion"
CODE_MAP = {
    "MEL": "Melanoma", "NV": "Melanocytic nevus", "BCC": "Basal cell carcinoma",
    "AK": "Actinic keratosis", "BKL": SEB, "DF": "Dermatofibroma",
    "SCC": "Squamous cell carcinoma",
}
KNOWN_CODES = set(CODE_MAP) | {"VASC", "UNK"}
INDEX_FIELDS = ["image_id", "disease_name", "source_label", "image_path",
                "dataset", "body_site", "age_approx", "sex", "dx_confirmation"]
IMG_EXT = {".jpg", ".jpeg", ".png"}


def _image_paths(images_dir: Path) -> dict[str, str]:
    out = {}
    for p in images_dir.rglob("*"):
        if p.suffix.lower() in IMG_EXT:
            out[p.stem] = str(p.relative_to(PROJECT_ROOT))
    return out


def _metadata(path: Path) -> dict[str, dict]:
    meta = {}
    if path.is_file():
        with path.open(newline="", encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                meta[(r.get("image") or "").strip()] = {
                    "body_site": (r.get("anatom_site_general") or "").strip(),
                    "age_approx": (r.get("age_approx") or "").strip(),
                    "sex": (r.get("sex") or "").strip(),
                }
    return meta


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args()

    if not GROUNDTRUTH.is_file():
        raise SystemExit(f"Test ground truth not found: {GROUNDTRUTH}")

    stem_to_path = _image_paths(IMAGES_DIR)
    meta = _metadata(METADATA)
    print(f"Found {len(stem_to_path)} test images, {len(meta)} metadata rows.\n")

    rows, per_disease, dropped, missing = [], Counter(), Counter(), 0
    with GROUNDTRUTH.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        label_cols = [c for c in reader.fieldnames if c.strip().upper() in KNOWN_CODES]
        for r in reader:
            image_id = (r.get("image") or "").strip()
            code = next((c.upper() for c in label_cols
                         if (r.get(c) or "").strip() not in ("", "0", "0.0")), "")
            disease = CODE_MAP.get(code)
            if disease is None:
                dropped[code or "(none)"] += 1
                continue
            path = stem_to_path.get(image_id)
            if not path:
                missing += 1
                continue
            m = meta.get(image_id, {})
            rows.append({"image_id": image_id, "disease_name": disease, "source_label": code,
                         "image_path": path, "dataset": "ISIC-test",
                         "body_site": m.get("body_site", ""), "age_approx": m.get("age_approx", ""),
                         "sex": m.get("sex", ""), "dx_confirmation": ""})
            per_disease[disease] += 1

    print(f"Test images mapped to our diseases: {len(rows)}")
    for d, c in per_disease.most_common():
        print(f"  {c:>5}  {d}")
    if missing:
        print(f"\n  {missing} labelled rows had no image file")
    if dropped:
        print("\nDropped (not in our 12):", dict(dropped))

    if not args.write:
        print("\nDry run. Re-run with --write to write test_index.csv.")
        return

    TEST_INDEX_CSV.parent.mkdir(parents=True, exist_ok=True)
    with TEST_INDEX_CSV.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=INDEX_FIELDS)
        w.writeheader()
        w.writerows(rows)
    print(f"\nWrote {len(rows)} rows to {TEST_INDEX_CSV}")


if __name__ == "__main__":
    main()
