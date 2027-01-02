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
    "missing_webvtt_header", "parse_error", "empty_subtitle_file",
    "unreadable_file", "invalid_encoding", "source_cue_count_mismatch",
    "output_equals_input", "output_equals_source", "output_exists",
    "output_unwritable", "unknown_operation", "job_shape",
    "inputs_shape", "inputs_kind", "inputs_missing", "options_shape",
    "approval_shape", "approval_missing", "state_location_missing",
    "outputs_dir_missing", "cancel_check_failed",
]
FORBIDDEN = ("ai_engine", "core.py", "adapters.py", "additions.py",
             "sardoon_path.py", "__pycache__")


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
    """Digest of shipped bytes except manifest.json (it carries the build)."""
    h = hashlib.sha256()
    for path in shipped_files(root):
        rel = path.relative_to(root).as_posix()
        if rel == "manifest.json":
            continue
        h.update(rel.encode())
        h.update(b"\0")
        h.update(path.read_bytes())
        h.update(b"\0")
    return h.hexdigest()


def build_manifest(root=ROOT):
    """One manifest, two doors: the file is the contract manifest()
    with the pack digest as its build and the refusal codes beside it,
    so the gate and the file can never describe different engines."""
    sys.path.insert(0, str(root))
    from line_quality_engine.contract import build_manifest as contract_manifest
    manifest = contract_manifest()
    manifest["build"] = f"{VERSION}+{build_digest(root)[:12]}"
    manifest["shipped_paths"] = SHIPPED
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

def check_manifest(root=ROOT):
    """Refuse by name if the manifest describes different code."""
    manifest_path = root / "manifest.json"
    if not manifest_path.is_file():
        raise SystemExit("manifest_missing: run tools/pack.py --manifest")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    expected = build_manifest(root)
    problems = []
    if manifest.get("build") != expected["build"]:
        problems.append(
            f"build_mismatch:{manifest.get('build')}!={expected['build']}")
    if [r["tag"] for r in manifest.get("languages", [])] != \
            [r["tag"] for r in expected["languages"]]:
        problems.append("languages_mismatch:manifest_vs_code")
    if manifest.get("shipped_paths") != SHIPPED:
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
                  "Sardoon, signing only with Aasem's approval",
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
