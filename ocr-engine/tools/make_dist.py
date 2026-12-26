"""Build the two archives: the self-testing one and the shipped package.

    python3 tools/make_dist.py

The self-testing archive carries the tests, the bench tools, the reports and the
page corpus builder, so every number in the manifest can be re-measured from a
clean extract. The shipped archive carries the package and its manifest only.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT.parent / "dist"
VERSION = "1.0.0"
SKIP = {"__pycache__", ".cache", ".pytest_cache", ".git", "build", "dist"}


def _tar(name: str, entries: list[str]) -> Path:
    DIST.mkdir(parents=True, exist_ok=True)
    path = DIST / name
    excludes = [arg for item in SKIP for arg in ("--exclude", item)]
    subprocess.run(["tar", "czf", str(path), *excludes, *entries], cwd=ROOT, check=True)
    return path


def _provenance() -> None:
    """Run before every archive: a tool that cannot run on the package it certifies
    is worse than no tool, and it rotted once already."""
    proc = subprocess.run([sys.executable, str(ROOT / "tools" / "check_provenance.py")],
                          cwd=ROOT, capture_output=True, text=True)
    if proc.returncode != 0:
        raise SystemExit("check_provenance failed, so no archive was built:\n"
                         + (proc.stdout or "") + (proc.stderr or ""))
    print("provenance:", (proc.stdout or "").strip().splitlines()[-1])


def main() -> int:
    _provenance()
    # the two models the product needs travel inside the package; the other seven
    # are optional downloads and are never in it
    models = ["tessdata/ara.traineddata", "tessdata/eng.traineddata"]
    full = _tar(f"ocr-engine-{VERSION}.tar.gz",
                ["ocr_engine", *models, "tests", "tools", "reports", "fonts",
                 "AUDIT.md", "docs"])
    shipped = _tar(f"ocr-engine-{VERSION}-shipped.tar.gz",
                   ["ocr_engine", *models, "manifest.json", "DESIGN.md", "AUDIT.md",
                    "docs", "LICENSE", "THIRD_PARTY_NOTICES.md"])
    for path in (full, shipped):
        print(f"{path}  {path.stat().st_size/1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
