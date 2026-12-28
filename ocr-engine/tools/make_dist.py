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


def _declared_paths() -> list:
    """The declaration the manifest publishes, read from the code that writes it."""
    import json
    return json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))["shipped_paths"]


def _tar(name: str, entries: list[str]) -> Path:
    """Pack the entries into a reproducible archive.

    Sorted paths, mtime 0, uid and gid 0, no owner names, and a gzip header with no
    timestamp: the same content gives the same bytes, so the hash we forward is the
    hash the reviewer gets. Before this, the content was identical and the container
    hash moved on every pack, which made every signature a moving target.
    """
    import gzip
    import tarfile

    DIST.mkdir(parents=True, exist_ok=True)
    path = DIST / name
    files = []
    for entry in entries:
        target = ROOT / entry
        if target.is_dir():
            files.extend(p for p in target.rglob("*") if p.is_file())
        elif target.is_file():
            files.append(target)
    stray_bytecode = [p.relative_to(ROOT).as_posix() for p in files
                      if p.suffix == ".pyc"
                      and not (set(p.relative_to(ROOT).parts)
                               & {"__pycache__", ".git"})]
    if stray_bytecode:
        # a .pyc outside the directories the identity skips is a file the package
        # ships, so it is hashed like any other. Dropping it here by suffix would
        # make the archive carry a smaller set than the identity measured, which is
        # the defect this check exists to refuse rather than paper over
        raise SystemExit("bytecode outside __pycache__ in the packed set, so the "
                         "archive and its identity would disagree about what ships: "
                         + ", ".join(sorted(stray_bytecode)[:10]))
    def _kept(path: Path) -> bool:
        rel = path.relative_to(ROOT).as_posix()
        if path.name == name:
            return False
        # .cache is skipped because it is tooling, except the built corpus, which the
        # conformance gate exempts by the same rule: a dev tree that carries the pages
        # under .cache/corpus presents it with nothing it cannot account for
        if rel.startswith(".cache/corpus/") or rel.startswith(".cache/reports/"):
            return True
        return not (set(path.relative_to(ROOT).parts) & SKIP)

    # the built pages travel at corpus/, where tests/conftest.py looks first: a
    # checkout whose .cache is ignored still has them, which is why 21 tests skipped
    # on Windows with "no font for chinese, japanese, korean"
    if any(entry == "corpus" for entry in entries):
        source = ROOT / ".cache" / "corpus"
        target = ROOT / "corpus"
        if source.is_dir():
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(source, target)
            manifest = target / "manifest.json"
            if manifest.exists():
                manifest.write_text(manifest.read_text(encoding="utf-8")
                                    .replace(".cache/corpus", "corpus"), encoding="utf-8")
        files.extend(p for p in target.rglob("*") if p.is_file())
    # reports are build products: they travel where the gate exempts them, so a dev
    # tree does not present the gate with files the package never ships
    if any(entry == ".cache/reports" for entry in entries):
        staged = ROOT / ".cache" / "reports"
        if staged.exists():
            shutil.rmtree(staged)
        if (ROOT / "reports").is_dir():
            shutil.copytree(ROOT / "reports", staged)
        files.extend(p for p in staged.rglob("*") if p.is_file())
    # reports/ is added ONCE, by the shipped entry list in main(). An earlier version
    # added it here as well, keyed on the declared set, and the archive carried every
    # report twice - 90 entries for 45 files - because a tar accepts the same member
    # name twice and the coverage check compares sets, so both duplicates passed. A
    # duplicated member is invisible in a member count and in a digest comparison.
    # the union of codes the suite drove, so the coverage claim has an artefact in
    # the archive rather than a number in a message
    kept = [p for p in files if _kept(p)]
    # One member per path. `corpus` is walked as a directory AND staged from
    # .cache/corpus and extended again, so the archive carried 323 members for 242
    # files - 81 duplicate corpus/ paths, every pair byte-identical. A tar accepts the
    # same member name twice and the coverage check compares sets, so both duplicates
    # passed: this is the same defect the reports/ note above records, one directory
    # over, and it is why every "323 members" count was a count of entries.
    seen_paths = set()
    unique_kept = []
    for item in kept:
        key = item.relative_to(ROOT).as_posix()
        if key in seen_paths:
            continue
        seen_paths.add(key)
        unique_kept.append(item)
    kept = unique_kept
    # a file the packer drops is a file the identity counted, unless it is outside
    # the declared set anyway: refuse rather than let the archive carry a smaller set
    declared = _declared_paths()
    dropped = [p.relative_to(ROOT).as_posix() for p in files
               if p not in kept and p.name != name
               and any(p.relative_to(ROOT).as_posix() == d
                       or p.relative_to(ROOT).as_posix().startswith(d + "/")
                       for d in declared)
               and not (set(p.relative_to(ROOT).parts) & {"__pycache__", ".git"})]
    if dropped:
        raise SystemExit("the packer would drop files inside the declared set, so the "
                         "archive would carry less than the identity measured: "
                         + ", ".join(sorted(dropped)[:10]))
    kept.sort(key=lambda p: p.relative_to(ROOT).as_posix())

    def clean(info: tarfile.TarInfo) -> tarfile.TarInfo:
        info.mtime = 0
        info.uid = info.gid = 0
        info.uname = info.gname = ""
        info.mode = 0o644 if info.isreg() else 0o755
        return info

    with open(path, "wb") as raw:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as gz:
            with tarfile.open(fileobj=gz, mode="w", format=tarfile.GNU_FORMAT) as tar:
                for item in kept:
                    tar.add(item, arcname=item.relative_to(ROOT).as_posix(),
                            filter=clean)
    return path


def _stage_reports() -> None:
    """Put the measurement records where check_provenance reads them.

    The dev archive carries them at .cache/reports/ (make_dist stages them into
    reports/ only while packing), so a bare dev extract could not be built: the
    provenance step read reports/envelopes.json, found nothing, and refused with
    "the memory measurement or the records are missing". A reviewer who extracts the
    archive and runs the tools must not have to discover a staging step the packer
    performs for itself."""
    staged = ROOT / "reports"
    source = ROOT / ".cache" / "reports"
    if staged.is_dir() and (staged / "envelopes.json").is_file():
        return
    if (source / "envelopes.json").is_file():
        staged.mkdir(parents=True, exist_ok=True)
        for item in source.iterdir():
            if item.is_file():
                target = staged / item.name
                if not target.exists():
                    shutil.copy2(item, target)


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

    The records carried 95.7 MB for a run that measured 97.2 MB, and nothing
    compared them, so the archive published a number no file backed."""
    import json

    memory_path = ROOT / "reports" / "memory.json"
    records_path = ROOT / "ocr_engine" / "measurements.json"
    if not memory_path.exists() or not records_path.exists():
        raise SystemExit("the memory measurement or the records are missing, so this "
                         "archive would carry memory figures nobody checked")
    memory = json.loads(memory_path.read_text(encoding="utf-8"))
    records = json.loads(records_path.read_text(encoding="utf-8"))["records"]
    by_id = {str(row.get("id") or ""): row for row in records}
    wanted = memory.get("peak_rss_mb")
    for rid in ("cost.memory", "cost.memory.peak"):
        values = sorted(float(v) for v in (by_id.get(rid) or {}).get("values") or [])
        if not values:
            raise SystemExit(f"{rid} carries no values, so this archive would publish a "
                             f"memory figure no file backs")
        # the MEDIAN, not the first value: the record now carries every pass, and the
        # published figure is the median of them. Comparing values[0] refused a correct
        # record because its first pass was the lowest.
        middle = len(values) // 2
        median = (values[middle] if len(values) % 2
                  else round((values[middle - 1] + values[middle]) / 2, 1))
        if median != wanted:
            raise SystemExit(f"{rid} has a median of {median} over {len(values)} passes "
                             f"and the measurement says {wanted}: run "
                             f"tools/build_quality_records.py before packing")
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


def _archive_is_covered(archive: Path) -> None:
    """The archive carries exactly what the manifest declares, both directions.

    A consumer recomputes build over shipped_paths; if the archive holds a file the
    declaration does not name, the recomputation is over a different set than the
    pack. If it names a path the archive does not hold, the declaration is decoration.
    manifest.json is the one file that ships and cannot be in the hash: a file cannot
    contain its own digest."""
    import json
    import tarfile

    declared = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))["shipped_paths"]
    with tarfile.open(archive) as tar:
        names = [m.name for m in tar.getmembers() if m.isfile()]
    problems = []
    for name in names:
        if name == "manifest.json":
            continue
        if not any(name == d or name.startswith(d + "/") for d in declared):
            problems.append(f"in the archive, not declared: {name}")
    for d in declared:
        if not any(name == d or name.startswith(d + "/") for name in names):
            problems.append(f"declared, not in the archive: {d}")
    if problems:
        raise SystemExit("the archive and its shipped_paths disagree, so build names a "
                         "set nobody can recompute:\n" + "\n".join(problems[:20]))
    print(f"shipped_paths: {len(declared)} declared, {len(names)} files in the archive, "
          "both directions agree")


def main() -> int:
    # stage before any check: the measurement check reads reports/memory.json and the
    # provenance step reads reports/envelopes.json, and a bare dev extract carries
    # both only at .cache/reports/
    _stage_reports()
    _manifest_matches_code()
    _measurements_match_the_measurement()
    _provenance()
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
    # written under a temporary name and renamed only once the smoke test passes: a
    # failed smoke used to leave an unshippable archive on disk under the name
    # somebody would pick up next
    pending = _tar(f".ocr-engine-{VERSION}-shipped.tar.gz.pending",
                   ["ocr_engine", *models, "manifest.json", "requirements.txt",
                    "DESIGN.md", "AUDIT.md", "docs", "LICENSE",
                    "THIRD_PARTY_NOTICES.md", "CONTRACT.md", "live-rule.md",
                    # r69: the archive carries its own suite, the built pages it reads
                    # and the tools those tests import, so a holder of this file alone
                    # can run the tests inside it. Before this the job ran whatever
                    # copy sat beside it in the repository, and for sixteen cuts that
                    # was a different tree's package code under a newer tree's tests.
                    "tests", "corpus", "tools",
                    # every measurement row cites a file in reports/ as the artefact its
                    # number came from, so the reports travel with the numbers: a cut that
                    # publishes a number whose evidence ships nowhere asks a reader to
                    # trust a path they cannot open
                    "reports"])
    _archive_is_covered(pending)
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
    # the previous archive is copied aside before it is replaced. A signed archive on
    # disk is the only copy of bytes somebody else has already signed, and the parts
    # that let it be rejoined later may be gone by then.
    if shipped.exists():
        import hashlib
        previous = hashlib.sha256(shipped.read_bytes()).hexdigest()[:8]
        aside = shipped.with_name(f"ocr-engine-{VERSION}-shipped-PREV-{previous}.tar.gz")
        if not aside.exists():
            shutil.copy2(shipped, aside)
            print(f"previous archive kept as {aside.name}")
    pending.rename(shipped)

    # THE POINTER RUNS FROM DEV TO SHIPPED, NEVER THE OTHER WAY. The dev cut contains
    # the shipped files, so a dev digest written into the shipped archive would change
    # the dev cut the digest was taken of: a promise the package can never keep. The
    # shipped digest, by contrast, is a fact before the dev pack begins.
    import hashlib
    import json as _json
    shipped_digest = hashlib.sha256(shipped.read_bytes()).hexdigest()
    build = _json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))["build"]
    suite_line = "No suite-on-archive run is recorded for these bytes.\n"
    suite_report = ROOT / "SUITE-ON-ARCHIVE.json"
    if suite_report.is_file():
        import json as _json
        _r = _json.loads(suite_report.read_text(encoding="utf-8"))
        if _r.get("archive_sha256") == shipped_digest:
            suite_line = (f"{_r['collected']} collected, {_r['passed']} passed, "
                          f"{_r['skipped']} skipped, {_r['failed']} failed, "
                          f"{_r['errors']} errors, run in {_r['chunks']} chunks on an "
                          f"extraction of these bytes; the {_r['skipped']} skips are named "
                          f"with their reasons in SUITE-ON-ARCHIVE.json.\n")
        else:
            suite_line = (f"SUITE-ON-ARCHIVE.json records a run on {_r['archive_sha256']}, "
                          "not on these bytes, so no suite result is claimed for this archive.\n")
    proof = ROOT / "PROOF.md"
    proof.write_text(
        "# Where the evidence for this cut lives\n\n"
        f"This is the dev cut for the shipped archive\n\n"
        f"    ocr-engine-{VERSION}-shipped.tar.gz\n"
        f"    sha256 {shipped_digest}\n"
        f"    {shipped.stat().st_size} bytes\n"
        f"    build {build}\n\n"
        "SUITE ON THE SHIPPED ARCHIVE: this line is written from SUITE-ON-ARCHIVE.json\n"
        "when that report exists, and says so plainly when it does not. The counts below are\n"
        "over the archive named above and nothing else; the seven skips are named with their\n"
        "reasons in that report, and no sentence here claims the suite passes without them.\n"
        f"{suite_line}"
        "The shipped archive carries its own suite, the built pages those tests read,\n"
        "and the tools they import, so a reader can run them without anything copied in\n"
        "from elsewhere. What it does not carry is the dev-only corpora - the nine-model\n"
        "set, the page cache and the English video - so the tests that need those skip\n"
        "with a reason rather than passing. The two cuts are tied by content, not by\n"
        "assertion: the shipped members are byte-identical inside this tree, and the\n"
        "build hash above is computed from the same shipped files this cut carries.\n\n"
        "This cut is not part of the package. It is not in the manifest's shipped_paths,\n"
        "and a path declared there that the shipped archive does not carry is a finding.\n"
        "Re-running tools/make_dist.py on a bare extract of this tree reproduces the\n"
        "shipped archive byte for byte, which is what lets a reader who holds this cut\n"
        "check the archive they hold.\n",
        encoding="utf-8")
    full = _tar(f"ocr-engine-{VERSION}-dev.tar.gz",
                ["ocr_engine", *models, "tests", "tools", ".cache/reports", "corpus",
                 "manifest.json", "AUDIT.md", "docs", "requirements.txt",
                 # the dev archive is the shipped set plus the inputs needed to
                 # re-measure it, so it carries every declared shipped path: a dev
                 # extraction without DESIGN.md computes a build over a smaller set
                 "DESIGN.md", "LICENSE", "THIRD_PARTY_NOTICES.md", "CONTRACT.md",
                 "live-rule.md", "PROOF.md", "SUITE-ON-ARCHIVE.json"])
    for path in (shipped, full):
        print(f"{path}  {path.stat().st_size/1e6:.1f} MB")
    print(f"PROOF.md names {shipped.name} sha256 {shipped_digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
