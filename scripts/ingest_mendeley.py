"""Ingest the Mendeley SCAB scabies dataset into RuralDoc.

Indexes ONLY the original Scabies images (data/raw/mendeley/images/...) into the
combined image_index.csv. Deliberately excluded:
  - healthy/  images  -> not one of our 12 diseases (kept on disk as an optional
                         "normal skin" negative reference for confidence gating)
  - augmented/ images -> training only; they are x3 copies of the originals, so
                         they must never enter the retrieval index or eval set.

Patient id is preserved inside each image id (e.g. MENDELEY_PAT_001_IMG_001) so a
later eval split can be done per-PATIENT, not per-image, to avoid leakage.

Usage:
    python scripts/ingest_mendeley.py            # dry run: report only
    python scripts/ingest_mendeley.py --write    # update image_index.csv
"""

from __future__ import annotations

import argparse
import csv
from collections import Counter
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
# Only the ORIGINAL images dir is scanned; augmented/ lives outside it by design.
DEFAULT_IMAGES_DIR = PROJECT_ROOT / "data" / "raw" / "mendeley" / "images"
IMAGE_INDEX_CSV = PROJECT_ROOT / "data" / "processed" / "images" / "image_index.csv"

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

# Class folder -> canonical disease. Only Scabies maps; healthy is not a disease.
FOLDER_MAP = {"Scabies": "Scabies"}

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png"}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--images-dir", type=Path, default=DEFAULT_IMAGES_DIR)
    parser.add_argument("--write", action="store_true", help="Update image_index.csv")
    args = parser.parse_args()

    if not args.images_dir.is_dir():
        raise SystemExit(f"Mendeley images dir not found: {args.images_dir}")

    kept: list[dict] = []
    per_disease = Counter()
    skipped = Counter()

    for img in sorted(args.images_dir.rglob("*")):
        if img.suffix.lower() not in IMAGE_EXTENSIONS:
            continue
        folder = img.parent.name  # "Scabies" or "healthy"
        canonical = FOLDER_MAP.get(folder)
        if canonical is None:
            skipped[folder] += 1
            continue
        kept.append(
            {
                "image_id": f"MENDELEY_{img.stem}",
                "disease_name": canonical,
                "source_label": folder,
                "image_path": str(img.relative_to(PROJECT_ROOT)),
                "dataset": "Mendeley-SCAB",
                "body_site": "",
                "age_approx": "",
                "sex": "",
                "dx_confirmation": "",
            }
        )
        per_disease[canonical] += 1

    # ---- Report ----
    print(f"Kept {len(kept)} original images:")
    for disease, count in per_disease.most_common():
        print(f"  {count:>5}  {disease}")
    for folder, count in skipped.most_common():
        print(f"  (excluded {count} '{folder}' images — not one of the 12 diseases)")

    if not args.write:
        print("\nDry run. Re-run with --write to update image_index.csv.")
        return

    # ---- Write: replace Mendeley-SCAB rows, keep other datasets ----
    existing: list[dict] = []
    if IMAGE_INDEX_CSV.is_file():
        with IMAGE_INDEX_CSV.open(newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                if (row.get("dataset") or "").strip().upper() != "MENDELEY-SCAB":
                    existing.append(row)

    IMAGE_INDEX_CSV.parent.mkdir(parents=True, exist_ok=True)
    with IMAGE_INDEX_CSV.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=INDEX_FIELDS)
        writer.writeheader()
        for row in existing:
            writer.writerow({k: row.get(k, "") for k in INDEX_FIELDS})
        writer.writerows(kept)
    print(f"\nWrote {len(kept)} Mendeley-SCAB rows (+{len(existing)} from other "
          f"datasets) to {IMAGE_INDEX_CSV}")


if __name__ == "__main__":
    main()
