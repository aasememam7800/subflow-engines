"""Pack ميزان السطور: manifest from the code, deterministic archive.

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
from mizan_lines.line_quality import supported_languages  # noqa: E402

VERSION = "0.1.0"
SHIPPED = [
    "LICENSE",
    "README.md",
    "calibration-2027-01-02.json",
    "cost-measurement.json",
    "manifest.json",
    "mizan-io-2027-01-02.json",
    "mizan-languages-2027-01-02.json",
    "mizan_lines",
    "tests",
    "tools",
]
# Refusal codes the CLI/API raise by name; checked against the source below.
ERROR_CODES = [
    "unsupported_language", "invalid_config", "unknown_suggestion_id",
    "unknown_suggestion_ids", "conflicting_suggestions",
    "review_only_not_applyable", "suggestion_conflict", "stale_report",
    "bad_decision", "bad_severity", "bad_sort", "unsupported_format",
    "missing_webvtt_header", "parse_error", "empty_subtitle_file",
    "unreadable_file", "invalid_encoding", "source_cue_count_mismatch",
    "output_equals_input",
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
    languages = []
    for lang in supported_languages():
        row = dict(lang)
        row["proven"] = True
        row["offered_for"] = ["check", "apply"]
        row["evidence"] = [
            "file:mizan-languages-2027-01-02.json",
            "file:calibration-2027-01-02.json",
            "file:cost-measurement.json",
        ]
        if lang["tag"] in ("fa", "bn"):
            row["limits_note"] = (
                "corpus rows partly untranslated Latin; percentiles "
                "contaminated, recorded in the measurement file")
        languages.append(row)
    tags = [lang["tag"] for lang in languages]
    return {
        "contract_version": "1.5",
        "id": "line-quality-engine",
        "name": "line-quality",
        "name_ar": "ميزان السطور",
        "version": VERSION,
        "build": f"{VERSION}+{build_digest(root)[:12]}",
        "shipped_paths": SHIPPED,
        "live_volatile": [],
        "kind": "line-quality",
        "operations": [
            {"id": "check", "accepts": ["subtitles"],
             "produces": ["report"]},
            {"id": "apply", "accepts": ["subtitles"],
             "produces": ["subtitles", "report"],
             "note": "explicit approval of suggestion ids only; "
                     "input file never overwritten"},
            {"id": "languages", "accepts": [], "produces": ["report"]},
        ],
        "accepts": [{
            "kind": "subtitles", "formats": ["srt", "vtt"],
            "encodings": ["utf-8"],
            "text_languages": tags,
        }],
        "produces": [
            {"kind": "report", "formats": ["json"]},
            {"kind": "subtitles", "formats": ["srt", "vtt"]},
        ],
        "languages": languages,
        "translates": False,
        "streaming": False,
        "resources": {
            "network": False, "gpu": False, "external_binaries": [],
            "python_dependencies": [],
            "note": "pure standard library; no model, no network, "
                    "no external binary",
        },
        "licence": {"id": "proprietary", "path": "LICENSE",
                    "copyright": "Copyright (c) 2026 Aasem Emam. "
                                 "All rights reserved."},
        "providers": None,
        "limits": {
            "max_chars_per_line_columns": 42,
            "max_lines": 2,
            "min_duration_seconds": 0.8,
            "max_duration_seconds": 7.0,
            "note": "per-language reading-speed and translation-ratio "
                    "limits ride on each language row",
        },
        "error_codes": [{"code": c} for c in ERROR_CODES],
        "cost_rule": "median of 5 ok runs over 1,000 cues per "
                     "representative script (ar/en/zh/ja) in "
                     "cost-measurement.json; an expired figure is "
                     "unknown, never used as a number",
        "expiry_rule": "measured numbers expire 2027-04-02 or on an "
                       "engine version change, whichever comes first",
        "min_samples": {"value": 3, "unit": "ok runs", "basis": "policy"},
        "verification_rule": "apply writes a new file only, re-analyzes "
                             "it, and reports what remains; check exits "
                             "0 with no errors, 1 with errors, 2 on a "
                             "named refusal",
        "does_not_establish": [
            "that a translation is correct: checks are form, timing, "
            "script, numbers and protected tokens, not meaning",
            "that a suggestion improves the line: every suggestion "
            "requires explicit human review approval",
            "that fa/bn limits are clean: their corpus rows are partly "
            "untranslated Latin and the percentiles are contaminated",
            "that this package is signed or merged into Sardoon: it is "
            "an unsigned candidate until Aasem approves",
        ],
        "not_applicable": [
            {"field": "providers",
             "reason": "no provider, model or network; deterministic "
                       "local rules only"},
            {"field": "resources.gpu",
             "reason": "no GPU work exists in this engine"},
        ],
        "entry": {"module": "mizan_lines.line_quality_io",
                  "factory": "main", "cli": "python -m mizan_lines"},
        "cancellation": {"granularity": "whole_run",
                         "note": "a check is one deterministic pass; "
                                 "the caller cancels the process"},
    }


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
        for p in sorted((root / "mizan_lines").glob("*.py")))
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
