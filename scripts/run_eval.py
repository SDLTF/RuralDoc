"""Evaluate RuralDoc image retrieval on the SEALED test set.

For each held-out test image: encode it, retrieve the nearest reference images,
and check whether the true disease is the top-1 / top-3 candidate. Reports
per-disease and overall accuracy. This measures the visual model only (no LLM
calls, so it is cheap and can run over the full test set).

Usage:
    python scripts/run_eval.py --sample-per-class 100   # quick estimate
    python scripts/run_eval.py --full                    # every test image
    python scripts/run_eval.py --model facebook/dinov2-base   # benchmark an encoder
"""

from __future__ import annotations

import argparse
import csv
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from ruraldoc.image.image_retriever import ImageRetriever  # noqa: E402

TEST_INDEX = PROJECT_ROOT / "data" / "processed" / "images" / "test_index.csv"
OUT_CSV = PROJECT_ROOT / "outputs" / "eval_image_retrieval.csv"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--sample-per-class", type=int, default=100,
                    help="images per disease to evaluate (ignored with --full)")
    ap.add_argument("--full", action="store_true", help="evaluate every test image")
    ap.add_argument("--top-k", type=int, default=3)
    ap.add_argument("--neighbors", type=int, default=20)
    ap.add_argument("--model", default="facebook/dinov2-small")
    ap.add_argument("--emb-suffix", default="",
                    help="which index to load, e.g. _base -> embeddings_base.npy")
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    if not TEST_INDEX.is_file():
        raise SystemExit("test_index.csv not found — run build_test_index.py first.")

    with TEST_INDEX.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    by_disease: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_disease[r["disease_name"]].append(r)
    rng = random.Random(args.seed)
    selected = []
    for disease, items in by_disease.items():
        if not args.full and len(items) > args.sample_per_class:
            items = rng.sample(items, args.sample_per_class)
        selected.extend(items)
    print(f"Evaluating {len(selected)} test images "
          f"({'full set' if args.full else str(args.sample_per_class)+'/disease'}) "
          f"with {args.model}\n")

    images_dir = PROJECT_ROOT / "data" / "processed" / "images"
    retr = ImageRetriever(
        embeddings_path=images_dir / f"embeddings{args.emb_suffix}.npy",
        meta_path=images_dir / f"embeddings{args.emb_suffix}_meta.csv",
        model_name=args.model,
    )
    if not retr.is_ready:
        raise SystemExit("Embedding index not found — run build_embeddings.py first.")

    top1 = defaultdict(int)
    top3 = defaultdict(int)
    total = defaultdict(int)
    uncertain = 0
    confusion = Counter()  # (true, predicted) for top-1 misses

    for i, r in enumerate(selected, 1):
        truth = r["disease_name"]
        res = retr.retrieve_candidates(PROJECT_ROOT / r["image_path"],
                                       top_k=args.top_k, n_neighbors=args.neighbors)
        names = res["candidate_names"]
        total[truth] += 1
        if names and names[0] == truth:
            top1[truth] += 1
        elif names:
            confusion[(truth, names[0])] += 1
        if truth in names[:3]:
            top3[truth] += 1
        if res["uncertain"]:
            uncertain += 1
        if i % 200 == 0:
            print(f"  ...{i}/{len(selected)}")

    # ---- report ----
    n = sum(total.values())
    t1 = sum(top1.values())
    t3 = sum(top3.values())
    print(f"\n{'='*60}\nIMAGE RETRIEVAL — {args.model}")
    print(f"{'disease':<40}{'n':>5}{'top1':>8}{'top3':>8}")
    for d in sorted(total, key=lambda x: -total[x]):
        print(f"{d[:38]:<40}{total[d]:>5}{top1[d]/total[d]:>8.0%}{top3[d]/total[d]:>8.0%}")
    print(f"{'-'*61}")
    print(f"{'OVERALL':<40}{n:>5}{t1/n:>8.1%}{t3/n:>8.1%}")
    print(f"\nLow-confidence (flagged 'uncertain'): {uncertain}/{n} ({uncertain/n:.0%})")
    print("\nMost common top-1 confusions (true -> predicted):")
    for (tr, pr), c in confusion.most_common(6):
        print(f"  {c:>4}  {tr[:26]:<26} -> {pr[:26]}")

    OUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    with OUT_CSV.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["model", "disease", "n", "top1", "top3"])
        for d in sorted(total):
            w.writerow([args.model, d, total[d], top1[d], top3[d]])
        w.writerow([args.model, "OVERALL", n, t1, t3])
    print(f"\nSaved -> {OUT_CSV}")


if __name__ == "__main__":
    main()
