"""Fetch the pinned public datasets used by run_public_case_pilot.py.

Public research sources only; no MIMIC request or clinical demo DB writes.
"""
from pathlib import Path
import hashlib
import json
import shutil
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "data/raw/public_case_pilot"
IMCS = "836048f491704011dba229a5bd04db5f7f4d2bbe"
PMC = "28d8836518f86d4f1e6358ea8ec09977023e5766"
FILES = [
    ("imcs21/train.json", f"https://raw.githubusercontent.com/lemuria-wchen/imcs21/{IMCS}/dataset/train.json", "2760c987d0f438785992ed7e7a622ea1a45ad9231506f4f926e8dce840d3d117"),
    ("imcs21/dev.json", f"https://raw.githubusercontent.com/lemuria-wchen/imcs21/{IMCS}/dataset/dev.json", "e1c354383a9b3769015411651ad362ce4bd8fb4944cf46fe1114b474ab9bee80"),
    ("imcs21/README.upstream.md", f"https://raw.githubusercontent.com/lemuria-wchen/imcs21/{IMCS}/README.md", "7d3673646116edb23f9ed6c5671959ec2c679ec46d266bdbe70640d4dfb1c579"),
    ("pmc/PMC-Patients.csv", f"https://huggingface.co/datasets/zhengyun21/PMC-Patients/resolve/{PMC}/PMC-Patients.csv?download=true", "97f41501c8fb05e1c5e0ec35b6509d0f354cca86777ae8db9ff2f204ce2eef20"),
    ("pmc/LICENSE.txt", "https://raw.githubusercontent.com/zhao-zy15/PMC-Patients/master/LICENSE", "1349a4b6148492b44f629e64eed676612e234fe9a839e4f3b277c1482c8849f1"),
    ("pmc/README.upstream.md", "https://raw.githubusercontent.com/zhao-zy15/PMC-Patients/master/datasets/README.md", "be906dae57438e6129e33fb5cffc76706491d09f8d92b80edaac60ba67ae9a7c"),
]


def file_hash(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    manifest = {"collected_date": "2026-11-16", "files": [], "licenses": {
        "PMC-Patients": "CC BY-NC-SA 4.0; retain authors and per-article attribution",
        "IMCS-21": "Author-published research benchmark; no standalone license found in inspected repository; local research pilot only, redistribution/commercial use requires separate verification",
    }}
    for name, url, expected in FILES:
        path = DEST / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            part = path.with_suffix(path.suffix + ".part")
            with urllib.request.urlopen(url, timeout=180) as response, part.open("wb") as stream:
                shutil.copyfileobj(response, stream)
            part.replace(path)
        actual = file_hash(path)
        if expected and actual != expected:
            raise ValueError("Source checksum mismatch: " + name)
        manifest["files"].append({"path": name, "url": url, "bytes": path.stat().st_size, "sha256": actual})
        print(name, path.stat().st_size, flush=True)
    (DEST / "sources.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
