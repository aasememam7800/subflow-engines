"""Deterministic unsigned candidate pack. — سراج

Ships the declared paths only; refuses symlinks and unexpected
files by name; same tree -> same bytes -> same sha256. The manifest
is generated from contract.manifest() so it cannot drift from code.
"""
from __future__ import annotations

import hashlib
import io
import json
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from media_player_engine.contract import manifest  # noqa: E402

SHIPPED = ["LICENSE", "README.md", "THIRD_PARTY_NOTICES.md",
           "formats-measurement-2027-01-02.json",
           "device-trial-2027-01-02.json", "media_player_engine"]
EXCLUDE_DIRS = {"__pycache__", "build", "dist"}
EXCLUDE_SUFFIXES = {".pyc"}


def collect():
    files = []
    for rel in SHIPPED:
        path = ROOT / rel
        if path.is_symlink():
            raise SystemExit(f"symlink_shipped: {rel}")
        if path.is_file():
            files.append(path)
            continue
        for child in sorted(path.rglob("*")):
            if child.is_symlink():
                raise SystemExit(f"symlink_shipped: {child}")
            if any(part in EXCLUDE_DIRS for part in child.parts):
                continue
            if child.is_file() and child.suffix not in EXCLUDE_SUFFIXES:
                files.append(child)
    return sorted(files, key=lambda p: p.relative_to(ROOT).as_posix())


def build_id(files):
    # Gate tree_build digest lines sorted by path,
    # over shipped bytes except manifest.json.
    lines = []
    for path in files:
        rel = path.relative_to(ROOT).as_posix()
        if rel == "manifest.json":
            continue
        lines.append((rel, hashlib.sha256(path.read_bytes()).hexdigest()))
    lines.sort(key=lambda row: row[0])
    blob = "".join(f"{digest}  {rel}\n" for rel, digest in lines)
    return f"0.1.0+{hashlib.sha256(blob.encode()).hexdigest()[:12]}"


def main():
    files = collect()
    build = build_id(files)
    doc = manifest()
    doc["build"] = build
    manifest_bytes = (json.dumps(doc, indent=1, ensure_ascii=False)
                      + "\n").encode("utf-8")
    (ROOT / "manifest.json").write_bytes(manifest_bytes)

    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz",
                      format=tarfile.PAX_FORMAT) as tar:
        entries = [(p.relative_to(ROOT).as_posix(), p.read_bytes())
                   for p in files]
        entries.append(("manifest.json", manifest_bytes))
        for name, data in sorted(entries):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mtime = 0
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            info.mode = 0o644
            tar.addfile(info, io.BytesIO(data))
    # gzip header mtime: tarfile w:gz stamps current time; rewrite
    # deterministically via gzip with mtime=0.
    import gzip
    raw = buffer.getvalue()
    # Decompress and recompress with fixed mtime for byte identity.
    payload = gzip.decompress(raw)
    out_buffer = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=out_buffer,
                       mtime=0) as gz:
        gz.write(payload)
    archive = out_buffer.getvalue()

    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    (dist / "media-player-engine.tar.gz").write_bytes(archive)
    record = {"build": build, "size_bytes": len(archive),
              "sha256": hashlib.sha256(archive).hexdigest(),
              "files": len(files) + 1, "status": "unsigned candidate"}
    (dist / "candidate-record.json").write_text(
        json.dumps(record, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(record))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
