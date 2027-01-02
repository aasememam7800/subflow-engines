"""Write ocr_engine/tests_digest.json: the tests the suite ran, as a digest.

The archive ships no tests, so a suite result cannot be checked against the archive's
bytes. What can be checked is whether the tests that produced the number are the tests
this record names - so the digest, the file set, the format and the sort are recorded
here at build time and published in the manifest.

It is written by the builder and read by the engine: a shipped package cannot compute
it, because the tests are not in the package. That is the limitation the record states,
not a defect to paper over.
"""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests"
TARGET = ROOT / "ocr_engine" / "tests_digest.json"


def digest() -> dict:
    lines = []
    for path in sorted(TESTS.rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts:
            lines.append(f"{hashlib.sha256(path.read_bytes()).hexdigest()}  "
                         f"{path.relative_to(ROOT).as_posix()}")
    lines.sort()
    return {
        "value": hashlib.sha256("\n".join(lines).encode()).hexdigest(),
        # PER-FILE LINES, because a single digest a reader cannot decompose is a number
        # they can only admire: with these they can hash their own copy and find which
        # file differs. A few dozen lines is cheap; the difference between a verifiable
        # number and an unverifiable one is not. This is rebuilt by
        # tools/build_manifest.py in the pack step, so the signed cut cannot
        # name a suite smaller than the one it carries.
        "files": [{"sha256": line.split("  ", 1)[0], "path": line.split("  ", 1)[1]}
                  for line in lines],
        "file_count": len(lines),
        "file_set": "every file under tests/, __pycache__ excluded",
        "format": 'sha256 over newline-joined "<sha256>  <path>" lines, two spaces',
        "sort": "whole lines, so the order is by content hash first and path second",
        "hashed_from": "tests/ in the tree this record was built in",
        "note": ("THE TESTS ARE NOT IN THIS ARCHIVE and this digest cannot make them so: they "
                 "read the dev corpus (.cache/corpus9, .cache/pages, .cache/video_en.mp4) and "
                 "need a tesseract binary with the models, so a holder of the archive can "
                 "identify the tests but cannot run them. A suite result is a fact about the "
                 "tree this digest names, not about the archive's bytes."),
    }


def main() -> int:
    record = digest()
    TARGET.write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {TARGET.relative_to(ROOT)}: {record['file_count']} files, {record['value']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
