"""Carve a held-out TEST split for the 5 non-neoplastic diseases.

The 7 neoplastic diseases already have a sealed test set (the ISIC test set, via
build_test_index.py). The 5 inflammatory/infectious diseases (Eczema, Psoriasis,
Tinea, Contact dermatitis, Scabies) have no official test set, so we hold out a
fraction of their reference images here and append them to test_index.csv.

Leakage rules honored:
  - Scabies is split BY PATIENT (patient id is in the image id, e.g.
    MENDELEY_PAT_001_IMG_001) so no patient appears in both train and test.
  - Held-out images are appended to test_index.csv; build_embeddings.py then
    EXCLUDES anything in test_index from the reference index.

Usage:
    python scripts/make_splits.py            # dry run
    python scripts/make_splits.py --write     # append to test_index.csv
"""

from __future__ import annotations

import argparse
import csv
import random
import re
from collections import defaultdict
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
IMAGE_INDEX = PROJECT_ROOT / "data" / "processed" / "images" / "image_index.csv"
TEST_INDEX = PROJECT_ROOT / "data" / "processed" / "images" / "test_index.csv"

NON_NEOPLASTIC = ["Eczema", "Psoriasis", "Tinea", "Contact dermatitis", "Scabies"]
INDEX_FIELDS = ["image_id", "disease_name", "source_label", "image_path",
                "dataset", "body_site", "age_approx", "sex", "dx_confirmation"]


def _patient(image_id: str) -> str:
    """Extract patient id from a Mendeley scabies image id, else the id itself."""
    m = re.search(r"(PAT_\d+)", image_id)
    return m.group(1) if m else image_id


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--test-frac", type=float, default=0.2)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args()

    with IMAGE_INDEX.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    by_disease = defaultdict(list)
    for r in rows:
        by_disease[r["disease_name"]].append(r)

    rng = random.Random(args.seed)
    held_out = []
    print(f"Held-out TEST split ({args.test_frac:.0%} per disease):\n")
    for disease in NON_NEOPLASTIC:
        items = by_disease.get(disease, [])
        if disease == "Scabies":
            # split by PATIENT to avoid leakage
            by_pat = defaultdict(list)
            for r in items:
                by_pat[_patient(r["image_id"])].append(r)
            pats = sorted(by_pat)
            rng.shuffle(pats)
            n_test = max(1, round(len(pats) * args.test_frac))
            test_pats = set(pats[:n_test])
            picked = [r for p in test_pats for r in by_pat[p]]
            print(f"  {disease:<20} {len(picked):>4} test imgs from "
                  f"{len(test_pats)}/{len(pats)} patients (train keeps the rest)")
        else:
            shuffled = items[:]
            rng.shuffle(shuffled)
            n_test = max(1, round(len(items) * args.test_frac))
            picked = shuffled[:n_test]
            print(f"  {disease:<20} {len(picked):>4} test imgs of {len(items)} total")
        held_out.extend(picked)

    print(f"\nTotal held-out test images: {len(held_out)}")

    if not args.write:
        print("\nDry run. Re-run with --write to append these to test_index.csv.")
        return

    # append to test_index.csv (keep existing ISIC-test rows + any prior non-neo rows)
    existing = []
    held_ids = {r["image_id"] for r in held_out}
    if TEST_INDEX.is_file():
        with TEST_INDEX.open(newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                # drop any previously-written non-neoplastic rows so this is idempotent
                if r["disease_name"] in NON_NEOPLASTIC:
                    continue
                existing.append(r)

    with TEST_INDEX.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=INDEX_FIELDS)
        w.writeheader()
        for r in existing:
            w.writerow({k: r.get(k, "") for k in INDEX_FIELDS})
        for r in held_out:
            w.writerow({k: r.get(k, "") for k in INDEX_FIELDS})
    print(f"\ntest_index.csv now has {len(existing) + len(held_out)} rows "
          f"({len(existing)} neoplastic + {len(held_out)} non-neoplastic).")


if __name__ == "__main__":
    main()
