"""Ingest ISIC 2019 images into RuralDoc, keeping ONLY the 12 chosen diseases.

Links three sources on the image ID and produces one combined bridge file
(data/processed/images/image_index.csv):

  1. ISIC_2019_Training_GroundTruth.csv  (one-hot: image id -> disease code)
  2. ISIC_2019_Training_Metadata.csv     (image id -> age / body site / sex)
  3. the image files on disk             (ISIC_xxxxxxx.jpg)

Everything whose disease is not one of our 12 canonical diseases is dropped.
Images stay as files on disk; the index only points at them. Disease knowledge
lives separately in the KG (kg_edges.csv + dermnet_knowledge.csv), joined by
disease_name.

Usage:
    python scripts/ingest_isic.py            # dry run: report only
    python scripts/ingest_isic.py --write    # update image_index.csv
"""

from __future__ import annotations

import argparse
import csv
from collections import Counter
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
ISIC_DIR = PROJECT_ROOT / "data" / "raw" / "isic"
DEFAULT_GROUNDTRUTH = ISIC_DIR / "source_csv" / "ISIC_2019_Training_GroundTruth.csv"
DEFAULT_METADATA = ISIC_DIR / "source_csv" / "ISIC_2019_Training_Metadata.csv"
DEFAULT_IMAGES_DIR = ISIC_DIR / "images"
# HAM10000 shares ISIC image IDs. We ignore its images (they duplicate ISIC) but
# use its dx_type column, which records how each diagnosis was confirmed
# (histo = biopsy-confirmed). ISIC's own files do not carry this signal.
DEFAULT_HAM_METADATA = (
    PROJECT_ROOT / "data" / "raw" / "ham10000" / "source_csv" / "HAM10000_metadata.csv"
)
IMAGE_INDEX_CSV = PROJECT_ROOT / "data" / "processed" / "images" / "image_index.csv"

SEB_KERATOSIS = "Seborrheic keratosis / benign keratosis-like lesion"

# ISIC 2019 one-hot disease codes -> our canonical disease name.
# VASC (vascular lesion) and UNK (unknown) are intentionally absent: not in our
# 12, so they get dropped and reported.
CODE_MAP = {
    "MEL": "Melanoma",
    "NV": "Melanocytic nevus",
    "BCC": "Basal cell carcinoma",
    "AK": "Actinic keratosis",
    "BKL": SEB_KERATOSIS,
    "DF": "Dermatofibroma",
    "SCC": "Squamous cell carcinoma",
}

# All label columns present in the ISIC one-hot file (used to find the "1.0").
KNOWN_LABEL_CODES = set(CODE_MAP) | {"VASC", "UNK"}

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png"}
INDEX_FIELDS = [
    "image_id",
    "disease_name",
    "source_label",
    "image_path",
    "dataset",
    "body_site",
    "age_approx",
    "sex",
    "dx_confirmation",
]


def _build_image_index(images_dir: Path) -> dict[str, str]:
    """Map image-id stem -> project-relative path, recursing into subfolders."""
    index: dict[str, str] = {}
    if not images_dir.is_dir():
        return index
    for path in images_dir.rglob("*"):
        if path.suffix.lower() in IMAGE_EXTENSIONS:
            index[path.stem] = str(path.relative_to(PROJECT_ROOT))
    return index


def _load_metadata(metadata_path: Path) -> dict[str, dict]:
    """Map image id -> {body_site, age_approx, sex}."""
    meta: dict[str, dict] = {}
    if not metadata_path.is_file():
        return meta
    with metadata_path.open(newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            image_id = (row.get("image") or "").strip()
            if not image_id:
                continue
            meta[image_id] = {
                "body_site": (row.get("anatom_site_general") or "").strip(),
                "age_approx": (row.get("age_approx") or "").strip(),
                "sex": (row.get("sex") or "").strip(),
            }
    return meta


def _load_ham_confirmation(ham_metadata_path: Path) -> dict[str, str]:
    """Map ISIC image id -> HAM dx_type (diagnosis-confirmation method)."""
    confirmation: dict[str, str] = {}
    if not ham_metadata_path.is_file():
        return confirmation
    with ham_metadata_path.open(newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            image_id = (row.get("image_id") or "").strip()
            dx_type = (row.get("dx_type") or "").strip()
            if image_id and dx_type:
                confirmation[image_id] = dx_type
    return confirmation


def _iter_groundtruth(groundtruth_path: Path):
    """Yield (image_id, disease_code) from the one-hot ground-truth file."""
    with groundtruth_path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        header = reader.fieldnames or []
        label_cols = [c for c in header if c.strip().upper() in KNOWN_LABEL_CODES]
        for row in reader:
            image_id = (row.get("image") or row.get(header[0]) or "").strip()
            if not image_id:
                continue
            for col in label_cols:
                val = (row.get(col) or "").strip()
                try:
                    is_set = float(val) == 1.0
                except ValueError:
                    is_set = False
                if is_set:
                    yield image_id, col.strip().upper()
                    break
            else:
                yield image_id, ""  # no positive label -> reported as unmapped


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--groundtruth", type=Path, default=DEFAULT_GROUNDTRUTH)
    parser.add_argument("--metadata", type=Path, default=DEFAULT_METADATA)
    parser.add_argument("--ham-metadata", type=Path, default=DEFAULT_HAM_METADATA)
    parser.add_argument("--images-dir", type=Path, default=DEFAULT_IMAGES_DIR)
    parser.add_argument("--write", action="store_true", help="Update image_index.csv")
    args = parser.parse_args()

    if not args.groundtruth.is_file():
        raise SystemExit(f"Ground-truth CSV not found: {args.groundtruth}")

    stem_to_path = _build_image_index(args.images_dir)
    metadata = _load_metadata(args.metadata)
    ham_confirmation = _load_ham_confirmation(args.ham_metadata)
    images_present = len(stem_to_path) > 0
    print(f"Found {len(stem_to_path)} image files, {len(metadata)} metadata rows, "
          f"{len(ham_confirmation)} HAM confirmation labels.\n")

    kept: list[dict] = []
    per_disease = Counter()
    dropped_codes = Counter()
    missing_files = 0
    total = 0

    for image_id, code in _iter_groundtruth(args.groundtruth):
        total += 1
        canonical = CODE_MAP.get(code)
        if canonical is None:
            dropped_codes[code or "(no label)"] += 1
            continue

        if images_present:
            rel_path = stem_to_path.get(image_id)
            if not rel_path:
                missing_files += 1
                continue
        else:
            rel_path = f"data/raw/isic/images/ISIC_2019_Training_Input/{image_id}.jpg"

        meta = metadata.get(image_id, {})
        kept.append(
            {
                "image_id": image_id,
                "disease_name": canonical,
                "source_label": code,
                "image_path": rel_path,
                "dataset": "ISIC",
                "body_site": meta.get("body_site", ""),
                "age_approx": meta.get("age_approx", ""),
                "sex": meta.get("sex", ""),
                "dx_confirmation": ham_confirmation.get(image_id, ""),
            }
        )
        per_disease[canonical] += 1

    # ---- Report ----
    print(f"Scanned {total} labelled images.")
    print(f"Kept {len(kept)} across our 12 diseases:\n")
    for disease, count in sorted(per_disease.items(), key=lambda kv: -kv[1]):
        print(f"  {count:>6}  {disease}")
    if missing_files:
        print(f"\n  {missing_files} rows skipped (label present but no image file found)")
    confirmed = sum(1 for r in kept if r["dx_confirmation"])
    biopsy = sum(1 for r in kept if r["dx_confirmation"] == "histo")
    print(f"\n  {confirmed} kept images carry a HAM confirmation label "
          f"({biopsy} biopsy-confirmed 'histo')")
    if dropped_codes:
        print("\nDropped (not in our 12):")
        for code, count in dropped_codes.most_common():
            print(f"  {count:>6}  {code}")

    if not args.write:
        print("\nDry run. Re-run with --write to update image_index.csv.")
        return

    # ---- Write: replace ISIC rows, keep rows from other datasets ----
    existing: list[dict] = []
    if IMAGE_INDEX_CSV.is_file():
        with IMAGE_INDEX_CSV.open(newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                if (row.get("dataset") or "").strip().upper() != "ISIC":
                    existing.append(row)

    IMAGE_INDEX_CSV.parent.mkdir(parents=True, exist_ok=True)
    with IMAGE_INDEX_CSV.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=INDEX_FIELDS)
        writer.writeheader()
        for row in existing:
            writer.writerow({k: row.get(k, "") for k in INDEX_FIELDS})
        writer.writerows(kept)
    print(f"\nWrote {len(kept)} ISIC rows (+{len(existing)} from other datasets) "
          f"to {IMAGE_INDEX_CSV}")


if __name__ == "__main__":
    main()
