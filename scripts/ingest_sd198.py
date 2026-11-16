"""Ingest SD-198 images into RuralDoc, keeping ONLY the mapped diseases.

SD-198 has no label CSV and no image IDs: the DISEASE IS THE FOLDER NAME, and
images inside are just numbered (e.g. 751.jpg). This script walks the folders,
maps each SD-198 subtype folder to one of our canonical diseases, generates a
unique image id (SD198_<folder>_<file>), and appends rows to the combined
image_index.csv. SD-198 provides images only -> age/sex/confirmation stay blank.
For Tinea, the folder encodes the body site, which we DO capture (body_site),
since site is a feature of one disease, not a separate disease.

The KG is untouched: SD-198 only adds image rows, joined to disease knowledge by
disease_name.

Usage:
    python scripts/ingest_sd198.py            # dry run: report only
    python scripts/ingest_sd198.py --write    # update image_index.csv
"""

from __future__ import annotations

import argparse
import csv
from collections import Counter
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_IMAGES_DIR = PROJECT_ROOT / "data" / "raw" / "sd198" / "images"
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

SEB_KERATOSIS = "Seborrheic keratosis / benign keratosis-like lesion"

# SD-198 folder name -> canonical disease. Reflects the confirmed decisions:
#   - Tinea: all dermatophyte sites collapse to one "Tinea" disease (site kept
#     separately as body_site); Tinea_Versicolor excluded (different organism).
#   - SCC: excluded from SD-198 (Bowen's not mapped); comes from ISIC.
#   - Eczema: + Infantile_Atopic_Dermatitis (atopic dermatitis = eczema).
#   - Melanocytic nevus: only true melanocytic nevi (+ Nevus_Incipiens);
#     epidermal/sebaceous/comedonicus nevi excluded.
FOLDER_MAP = {
    # Melanocytic nevus
    "Compound_Nevus": "Melanocytic nevus",
    "Junction_Nevus": "Melanocytic nevus",
    "Congenital_Nevus": "Melanocytic nevus",
    "Dysplastic_Nevus": "Melanocytic nevus",
    "Blue_Nevus": "Melanocytic nevus",
    "Halo_Nevus": "Melanocytic nevus",
    "Nevus_Spilus": "Melanocytic nevus",
    "Nevus_Incipiens": "Melanocytic nevus",
    # Melanoma
    "Malignant_Melanoma": "Melanoma",
    "Lentigo_Maligna_Melanoma": "Melanoma",
    # Basal cell carcinoma
    "Basal_Cell_Carcinoma": "Basal cell carcinoma",
    # Actinic keratosis
    "Actinic_solar_Damage(Actinic_Keratosis)": "Actinic keratosis",
    # Seborrheic / benign keratosis-like
    "Seborrheic_Keratosis": SEB_KERATOSIS,
    "Benign_Keratosis": SEB_KERATOSIS,
    # Dermatofibroma
    "Dermatofibroma": "Dermatofibroma",
    # Eczema
    "Eczema": "Eczema",
    "Acute_Eczema": "Eczema",
    "Dry_Skin_Eczema": "Eczema",
    "Dyshidrosiform_Eczema": "Eczema",
    "Nummular_Eczema": "Eczema",
    "Infantile_Atopic_Dermatitis": "Eczema",
    # Contact dermatitis
    "Allergic_Contact_Dermatitis": "Contact dermatitis",
    # Psoriasis
    "Psoriasis": "Psoriasis",
    "Guttate_Psoriasis": "Psoriasis",
    "Inverse_Psoriasis": "Psoriasis",
    "Nail_Psoriasis": "Psoriasis",
    "Pustular_Psoriasis": "Psoriasis",
    "Scalp_Psoriasis": "Psoriasis",
    "Mucous_Membrane_Psoriasis": "Psoriasis",
    # Tinea (all dermatophyte sites -> one disease; site captured below)
    "Tinea_Corporis": "Tinea",
    "Tinea_Cruris": "Tinea",
    "Tinea_Faciale": "Tinea",
    "Tinea_Manus": "Tinea",
    "Tinea_Pedis": "Tinea",
}

# Body site derived from the Tinea folder (site is a feature of one disease).
TINEA_SITE = {
    "Tinea_Corporis": "body/trunk",
    "Tinea_Cruris": "groin",
    "Tinea_Faciale": "face",
    "Tinea_Manus": "hand",
    "Tinea_Pedis": "foot",
}

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png"}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--images-dir", type=Path, default=DEFAULT_IMAGES_DIR)
    parser.add_argument("--write", action="store_true", help="Update image_index.csv")
    args = parser.parse_args()

    if not args.images_dir.is_dir():
        raise SystemExit(f"SD-198 images dir not found: {args.images_dir}")

    kept: list[dict] = []
    per_disease = Counter()
    skipped_folders = Counter()

    # The disease is the folder that directly contains the image files, so we
    # key off each image's parent folder name (robust to any wrapper nesting).
    for img in sorted(args.images_dir.rglob("*")):
        if img.suffix.lower() not in IMAGE_EXTENSIONS:
            continue
        folder = img.parent.name
        canonical = FOLDER_MAP.get(folder)
        if canonical is None:
            skipped_folders[folder] += 1
            continue
        kept.append(
            {
                "image_id": f"SD198_{folder}_{img.stem}",
                "disease_name": canonical,
                "source_label": folder,
                "image_path": str(img.relative_to(PROJECT_ROOT)),
                "dataset": "SD-198",
                "body_site": TINEA_SITE.get(folder, ""),
                "age_approx": "",
                "sex": "",
                "dx_confirmation": "",
            }
        )
        per_disease[canonical] += 1

    # ---- Report ----
    print(f"Kept {len(kept)} SD-198 images across {len(per_disease)} diseases:\n")
    for disease, count in sorted(per_disease.items(), key=lambda kv: -kv[1]):
        print(f"  {count:>5}  {disease}")
    print(f"\nSkipped {sum(skipped_folders.values())} images from "
          f"{len(skipped_folders)} unmapped folders (not in our 12).")

    if not args.write:
        print("\nDry run. Re-run with --write to update image_index.csv.")
        return

    # ---- Write: replace SD-198 rows, keep rows from other datasets ----
    existing: list[dict] = []
    if IMAGE_INDEX_CSV.is_file():
        with IMAGE_INDEX_CSV.open(newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                if (row.get("dataset") or "").strip().upper() != "SD-198":
                    existing.append(row)

    IMAGE_INDEX_CSV.parent.mkdir(parents=True, exist_ok=True)
    with IMAGE_INDEX_CSV.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=INDEX_FIELDS)
        writer.writeheader()
        for row in existing:
            writer.writerow({k: row.get(k, "") for k in INDEX_FIELDS})
        writer.writerows(kept)
    print(f"\nWrote {len(kept)} SD-198 rows (+{len(existing)} from other datasets) "
          f"to {IMAGE_INDEX_CSV}")


if __name__ == "__main__":
    main()
