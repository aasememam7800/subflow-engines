"""Build the two archives: the self-testing one and the shipped package.

    python3 tools/make_dist.py

Three artefacts, and their names say which is which:
  -shipped  the product: the package, its manifest, the two models the product
            needs, the licence and the audit. This is what an installer takes.
  -dev      a build input, never shipped: -shipped plus fonts, tests, tools,
            reports and the corpus builder, so every number can be re-measured
            from a clean extract.
  -review   -shipped minus fonts and models, for a reader who only needs the code.
"""
from __future__ import annotations

import shutil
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


def _measurements_match_the_measurement() -> None:
    """Refuse to pack a memory record the measurement does not support.

    The records carried 95.7 MB for a run that measured 109.9 MB, and nothing
    compared them, so the archive published a number no file backed."""
    import json

    memory_path = ROOT / "reports" / "memory.json"
    records_path = ROOT / "ocr_engine" / "measurements.json"
    if not memory_path.exists() or not records_path.exists():
        raise SystemExit("the memory measurement or the records are missing, so this "
                         "archive would carry memory figures nobody checked")
    memory = json.loads(memory_path.read_text(encoding="utf-8"))
    records = json.loads(records_path.read_text(encoding="utf-8"))["records"]
    wanted = memory.get("peak_rss_mb")
    for rid in ("cost.memory", "cost.memory.peak"):
        got = (records.get(rid) or {}).get("values") or [None]
        if got[0] != wanted:
            raise SystemExit(f"{rid} says {got[0]} and the measurement says {wanted}: "
                             f"run tools/build_quality_records.py before packing")
    print(f"memory: the records match the measurement ({wanted} MB)")


def _manifest_matches_code() -> None:
    """Refuse to pack a manifest the code does not generate.

    A committed manifest can go stale, and a tar carrying a stale one is a tar whose
    own documentation disagrees with its code. The comparison is against a freshly
    generated manifest, not against a re-parse of the committed file: a re-parse
    passes happily when both sides are equally out of date."""
    import difflib
    import tempfile

    sys.path.insert(0, str(ROOT / "tools"))
    import build_manifest

    fresh = build_manifest.build(Path(tempfile.mkdtemp(prefix="manifest-check-"))
                                 / "manifest.json")
    committed = ROOT / "manifest.json"
    if fresh.read_bytes() == committed.read_bytes():
        print("manifest: the committed file is what the code generates")
        return
    diff = "".join(difflib.unified_diff(
        committed.read_text(encoding="utf-8").splitlines(keepends=True),
        fresh.read_text(encoding="utf-8").splitlines(keepends=True),
        fromfile="committed manifest.json", tofile="generated from the code", n=2))
    raise SystemExit("manifest.json does not match the code, so this archive is not "
                     "self-consistent and will not be built:\n" + diff[:4000])


def _stage_corpus() -> None:
    """The built corpus travels in the dev archive under a visible name.

    .cache is excluded from every archive by the build's own skip list, and rightly
    so, so the pages are copied to corpus/ for the length of the build. The tests
    need pages, not fonts, and a reviewer holding the pages can re-run the matrix
    without a rendering step."""
    source = ROOT / ".cache" / "corpus"
    target = ROOT / "corpus"
    if not (source / "manifest.json").exists():
        raise SystemExit("the built corpus is missing: run tools/make_corpus.py, the "
                         "dev archive carries the pages the tests read")
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(source, target)
    # the manifest records each page's path relative to the checkout; the archive
    # carries the pages at corpus/, so the paths are rewritten to match rather than
    # leaving the tests to look in .cache, which no archive carries
    manifest = target / "manifest.json"
    manifest.write_text(manifest.read_text(encoding="utf-8")
                        .replace(".cache/corpus", "corpus"), encoding="utf-8")


def main() -> int:
    _manifest_matches_code()
    _measurements_match_the_measurement()
    _provenance()
    _stage_corpus()
    # the two models the product needs travel inside the package; the other seven
    # are optional downloads and are never in it
    # the models, and the output configs tesseract resolves from the same
    # directory: without configs/tsv and configs/txt it writes nothing at all
    models = ["tessdata/ara.traineddata", "tessdata/eng.traineddata",
              "tessdata/configs"]
    # the dev archive is a build input: it carries fonts, tests, tools, reports and
    # the corpus builder so every number can be re-measured. Nothing ships it.
    # the built corpus travels in the dev archive: the tests need pages, not fonts,
    # and a reviewer who has the pages can re-run the matrix without a rendering step
    full = _tar(f"ocr-engine-{VERSION}-dev.tar.gz",
                ["ocr_engine", *models, "tests", "tools", "reports", "corpus",
                 "manifest.json", "AUDIT.md", "docs", "requirements.txt"])
    # written under a temporary name and renamed only once the smoke test passes: a
    # failed smoke used to leave an unshippable archive on disk under the name
    # somebody would pick up next
    pending = _tar(f".ocr-engine-{VERSION}-shipped.tar.gz.pending",
                   ["ocr_engine", *models, "manifest.json", "requirements.txt",
                    "DESIGN.md", "AUDIT.md", "docs", "LICENSE",
                    "THIRD_PARTY_NOTICES.md"])
    smoke = subprocess.run([sys.executable, str(ROOT / "tools" / "smoke_clean_extract.py"),
                            str(pending)], cwd=ROOT, capture_output=True, text=True)
    print("smoke:", (smoke.stdout or "").strip().splitlines()[-1] if smoke.stdout else "")
    if smoke.returncode != 0:
        pending.unlink(missing_ok=True)
        raise SystemExit("the smoke test on a clean extract failed, so this archive is "
                         "not shippable, and it was deleted rather than left on disk "
                         "under the shipped name:\n" + (smoke.stdout or "")
                         + (smoke.stderr or ""))
    shipped = pending.with_name(f"ocr-engine-{VERSION}-shipped.tar.gz")
    pending.rename(shipped)
    shutil.rmtree(ROOT / "corpus", ignore_errors=True)
    for path in (full, shipped):
        print(f"{path}  {path.stat().st_size/1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
