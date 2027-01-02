"""Pack Line Quality Engine: manifest from the code, deterministic archive.

The manifest is generated from the engine's own declarations
(supported_languages, error codes in the source), never hand-copied, so it
cannot describe different code. The archive is byte-deterministic: sorted
paths, mtime 0, uid/gid 0, gzip header with no timestamp — the same tree
packs to the same sha256. The cut is an UNSIGNED candidate until Aasem
approves signing; this tool never signs. — سراج
"""
import gzip
import hashlib
import io
import json
import pathlib
import re
import sys
import tarfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

VERSION = "0.1.0"
SHIPPED = [
    "LICENSE",
    "README.md",
    "calibration-2027-01-02.json",
    "cost-measurement.json",
    "manifest.json",
    "line-quality-io-2027-01-02.json",
    "line-quality-languages-2027-01-02.json",
    "line_quality_engine",
]
# tests/ and tools/ stay in the repository tree, never in the shipped
# archive: the conformance gate judges a package, not a dev tree.
# Refusal codes the CLI/API raise by name; checked against the source below.
ERROR_CODES = [
    "unsupported_language", "invalid_config", "invalid_cue",
    "unwritable_cue", "unknown_suggestion_id",
    "unknown_suggestion_ids", "conflicting_suggestions",
    "review_only_not_applyable", "suggestion_conflict", "stale_report",
    "bad_decision", "bad_severity", "bad_sort", "unsupported_format",
    "missing_webvtt_header", "parse_error", "missing_cue_separator",
    "cancelled", "empty_subtitle_file",
    "unreadable_file", "invalid_encoding", "source_cue_count_mismatch",
    "output_equals_input", "output_equals_source", "output_exists",
    "output_unwritable", "unknown_operation", "job_shape",
    "inputs_shape", "inputs_kind", "inputs_missing", "options_shape",
    "approval_shape", "approval_missing", "state_location_missing",
    "outputs_dir_missing", "cancel_check_failed",
    "progress_callback_failed", "run_failed",
]
FORBIDDEN = ("ai_engine", "core.py", "adapters.py", "additions.py",
             "sardoon_path.py", "__pycache__")
# The package directory ships exactly these modules. Anything else
# dropped into it — a note, a data file, a symlink to a file outside
# the tree — refuses the pack by name instead of riding the archive.
PACKAGE_FILES = {
    "line_quality_engine/__init__.py",
    "line_quality_engine/__main__.py",
    "line_quality_engine/contract.py",
    "line_quality_engine/line_quality.py",
    "line_quality_engine/line_quality_io.py",
    "line_quality_engine/line_quality_ui.py",
}


def shipped_files(root=ROOT):
    files = []
    for rel in SHIPPED:
        path = root / rel
        if path.is_dir():
            files += [p for p in sorted(path.rglob("*"))
                      if p.is_file() and "__pycache__" not in p.parts
                      and p.suffix != ".pyc"]
        elif path.is_file():
            files.append(path)
    return sorted(files, key=lambda p: p.relative_to(root).as_posix())


def build_digest(root=ROOT):
    """Gate tree_build digest: sha256 lines "<file-sha256>  <rel>\n"
    sorted by POSIX path, over shipped bytes except manifest.json."""
    lines = []
    for path in shipped_files(root):
        rel = path.relative_to(root).as_posix()
        if rel == "manifest.json":
            continue
        lines.append((rel, hashlib.sha256(path.read_bytes()).hexdigest()))
    lines.sort(key=lambda row: row[0])
    blob = "".join(f"{digest}  {rel}\n" for rel, digest in lines)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def build_manifest(root=ROOT):
    """One manifest, two doors: the file is the contract manifest()
    with the pack digest as its build and the refusal codes beside it,
    so the gate and the file can never describe different engines."""
    sys.path.insert(0, str(root))
    from line_quality_engine.contract import build_manifest as contract_manifest
    manifest = contract_manifest()
    manifest["build"] = f"{VERSION}+{build_digest(root)[:12]}"
    manifest["shipped_paths"] = sorted(
        p for p in SHIPPED if p != "manifest.json")
    manifest["error_codes"] = [{"code": c} for c in ERROR_CODES]
    manifest["entry"] = {"module": "line_quality_engine.contract",
                         "factory": "create_engine",
                         "cli": "python -m line_quality_engine"}
    manifest["resources"]["python_dependencies"] = []
    manifest["resources"]["note"] = (
        "pure standard library; no model, no network, no external binary")
    manifest["licence"]["copyright"] = (
        "Copyright (c) 2026 Aasem Emam. All rights reserved.")
    for op in manifest["operations"]:
        if op["id"] == "apply":
            op["note"] = ("explicit approval of suggestion ids only; "
                          "input file never overwritten")
    return manifest

def _shipped_problems(root):
    """Symlinks and unlisted files in the shipped tree, by name.

    Checked before any shipped byte is read, so a symlink to a file
    outside the tree is refused without its target ever being read
    into a digest or an archive."""
    problems = []
    for rel in SHIPPED:
        path = root / rel
        if path.is_symlink():
            problems.append(f"symlink_shipped:{rel}")
            continue
        if path.is_dir():
            for p in sorted(path.rglob("*")):
                prel = p.relative_to(root).as_posix()
                if p.is_symlink():
                    problems.append(f"symlink_shipped:{prel}")
                elif p.is_file() and "__pycache__" not in p.parts \
                        and p.suffix != ".pyc" \
                        and prel not in PACKAGE_FILES:
                    problems.append(f"unexpected_shipped:{prel}")
    return problems


def check_manifest(root=ROOT):
    """Refuse by name if the manifest describes different code.

    The whole file is compared with the manifest generated from the
    code, not just build/languages: the build digest excludes
    manifest.json itself, so a tampered resources/operations/name
    would otherwise ship under a matching build."""
    shipped_problems = _shipped_problems(root)
    if shipped_problems:
        raise SystemExit("pack_refused:" + ";".join(shipped_problems))
    manifest_path = root / "manifest.json"
    if not manifest_path.is_file():
        raise SystemExit("manifest_missing: run tools/pack.py --manifest")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except ValueError:
        raise SystemExit("pack_refused:manifest_invalid_json")
    expected = build_manifest(root)
    problems = []
    if manifest != expected:
        differing = sorted(
            k for k in set(manifest) | set(expected)
            if manifest.get(k) != expected.get(k))
        problems.append("manifest_mismatch:" + ",".join(differing))
    if manifest.get("build") != expected["build"]:
        problems.append(
            f"build_mismatch:{manifest.get('build')}!={expected['build']}")
    if [r["tag"] for r in manifest.get("languages", [])] != \
            [r["tag"] for r in expected["languages"]]:
        problems.append("languages_mismatch:manifest_vs_code")
    if manifest.get("shipped_paths") != sorted(
            p for p in SHIPPED if p != "manifest.json"):
        problems.append("shipped_paths_mismatch")
    for rel in SHIPPED:
        if not (root / rel).exists():
            problems.append(f"shipped_path_missing:{rel}")
    source = "\n".join(
        p.read_text(encoding="utf-8")
        for p in sorted((root / "line_quality_engine").glob("*.py")))
    for code in ERROR_CODES:
        if code not in source:
            problems.append(f"error_code_not_in_source:{code}")
    for path in shipped_files(root):
        rel = path.relative_to(root).as_posix()
        if any(bad in rel for bad in FORBIDDEN):
            problems.append(f"forbidden_shipped:{rel}")
    if problems:
        raise SystemExit("pack_refused:" + ";".join(problems))
    return manifest


def pack(out_path, root=ROOT):
    manifest = check_manifest(root)
    buffer = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=buffer,
                       mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode="w",
                          format=tarfile.GNU_FORMAT) as tar:
            for path in shipped_files(root):
                rel = path.relative_to(root).as_posix()
                data = path.read_bytes()
                info = tarfile.TarInfo(f"line-quality-engine/{rel}")
                info.size = len(data)
                info.mtime = 0
                info.uid = info.gid = 0
                info.uname = info.gname = ""
                info.mode = 0o644
                tar.addfile(info, io.BytesIO(data))
    blob = buffer.getvalue()
    out_path = pathlib.Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(blob)
    return {
        "file": out_path.name,
        "build": manifest["build"],
        "sha256": hashlib.sha256(blob).hexdigest(),
        "bytes": len(blob),
        "files": len(shipped_files(root)),
        "status": "unsigned candidate: not signed, not merged into "
                  "any host application, signing only with Aasem's approval",
    }


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--manifest" in argv:
        manifest = build_manifest()
        (ROOT / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8")
        print(f"manifest build {manifest['build']} "
              f"languages {len(manifest['languages'])}")
        return 0
    out = ROOT / "dist" / "line-quality-engine.tar.gz"
    if argv:
        out = pathlib.Path(argv[0])
    record = pack(out)
    (out.parent / "candidate-record.json").write_text(
        json.dumps(record, ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8")
    print(json.dumps(record, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
