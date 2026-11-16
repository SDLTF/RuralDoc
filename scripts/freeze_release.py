"""Export a committed source snapshot with per-file SHA-256 verification."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def git(*args: str) -> bytes:
    return subprocess.check_output(
        ["git", "-c", f"safe.directory={ROOT.as_posix()}", *args], cwd=ROOT
    )


def export(ref: str, destination: Path) -> dict:
    commit = git("rev-parse", "--verify", f"{ref}^{{commit}}").decode().strip()
    version = ref.replace("/", "-")
    if any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-_" for c in version):
        raise ValueError("Use a simple tag name or commit SHA as the release ref.")
    prefix = f"RuralDoc-{version}/"
    archive = git("archive", "--format=zip", f"--prefix={prefix}", commit)
    files = []
    forbidden_dirs = {".git", ".venv", "venv", "var", "__pycache__", ".pytest_cache"}
    with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
        for item in bundle.infolist():
            if item.is_dir():
                continue
            path = PurePosixPath(item.filename.removeprefix(prefix))
            if (forbidden_dirs.intersection(path.parts) or path.parts[0] == "releases"
                or (path.name.startswith(".env") and path.name != ".env.example")
                or path.suffix in {".db", ".sqlite", ".sqlite3", ".log", ".pem", ".key", ".pfx", ".p12"}
                or (path.parts[0] == "outputs" and path.name != ".gitkeep")
                or (path.parts[:2] == ("data", "raw") and path.name != ".gitkeep")):
                raise ValueError(f"Release contains a local-only file: {path}")
            payload = bundle.read(item)
            files.append({"path": str(path), "bytes": len(payload), "sha256": hashlib.sha256(payload).hexdigest()})
    name = f"RuralDoc-{version}-source.zip"
    manifest = {
        "version": ref,
        "commit": commit,
        "commit_time": git("show", "-s", "--format=%cI", commit).decode().strip(),
        "archive": name,
        "archive_sha256": hashlib.sha256(archive).hexdigest(),
        "file_count": len(files),
        "files": files,
    }
    manifest_bytes = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode()
    destination.mkdir(parents=True, exist_ok=True)
    artifacts = {
        name: archive,
        "manifest.json": manifest_bytes,
        "SHA256SUMS.txt": (f"{manifest['archive_sha256']}  {name}\n"
            f"{hashlib.sha256(manifest_bytes).hexdigest()}  manifest.json\n").encode(),
    }
    if any((destination / filename).exists() for filename in artifacts):
        raise FileExistsError("Frozen files already exist. Choose a new output directory; do not overwrite a release.")
    for filename, content in artifacts.items():
        with (destination / filename).open("xb") as handle:
            handle.write(content)
    return {"commit": commit, "archive": str(destination / name), "files": len(files), "sha256": manifest["archive_sha256"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ref", default="HEAD")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = export(args.ref, args.output or ROOT / "releases" / args.ref.replace("/", "-"))
    print(json.dumps(result, ensure_ascii=False, indent=2))
