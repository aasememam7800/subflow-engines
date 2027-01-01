"""Sign the measured OCR/TTS cuts and commit them with their archives.

Run only by the pack job, after the packers have printed their PACKED lines
from the bytes they produced on that runner. The signed status is written
here, from those measured lines, in the same commit as the archives - never
before the bytes exist. formats is untouched: this change declares OCR/TTS
languages only, so its archive and record stay as they are.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CUTS = {
    # ocr only: tts r85 is signed and green and does not move. ocr r77 is
    # re-cut under the same number because the signed bytes were refused
    # by CI (a bare size_bytes in the manifest, and the
    # language_cost_not_measured record undeclared in the suite's
    # exemption list), the same re-cut the packages README records for r69.
    "ocr-engine": ("r77", "ocr-engine.tar.gz"),
}
STATUS = {
    "ocr-engine": (
        "signed: ocr r77 re-cut after CI refused the first signed bytes "
        "(bare size_bytes in the manifest; language_cost_not_measured "
        "undeclared in the suite exemption list) - declares hi/id/ms "
        "proven candidates and ur "
        "proven:false with offered_for empty - ur is not offered, its "
        "Nastaliq CER failed every measurement, and it stays unoffered until "
        "a real Nastaliq corpus or a better model passes. Every optional "
        "download is pinned with size, sha256, Apache-2.0 licence and "
        "explicit consent; ara+eng ship in the archive. Manifest "
        "regenerated on the pack runner, packer checks passed on these "
        "bytes."
    ),
}


def fail(message: str) -> int:
    print(f"REFUSED: {message}", file=sys.stderr)
    return 1


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--staged", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--head", required=True)
    args = parser.parse_args()
    staged = Path(args.staged)

    lines = {}
    for raw in (ROOT / "pack-lines.txt").read_text(encoding="utf-8").splitlines():
        match = re.fullmatch(
            r"(r\d+) (\S+) sha256 ([0-9a-f]{64}) build (\S+)", raw.strip()
        )
        if match:
            lines[match.group(2)] = (raw.strip(), match.groups())
    records = {}
    for engine, (cut, filename) in CUTS.items():
        if filename not in lines:
            return fail(f"pack-lines.txt quotes no line for {filename}")
        line, (line_cut, _file, digest, build) = lines[filename]
        if line_cut != cut:
            return fail(f"{filename} was packed as {line_cut}, not {cut}")
        archive = staged / filename
        if not archive.is_file():
            return fail(f"the staged archive {archive} is missing")
        measured = hashlib.sha256(archive.read_bytes()).hexdigest()
        if measured != digest:
            return fail(
                f"{filename} on disk is {measured}, the line quotes {digest}"
            )
        shutil.copyfile(archive, ROOT / "packages" / filename)
        records[engine] = {
            "file": filename,
            "cut": cut,
            "build": build,
            "sha256": digest,
            "job": (
                f"pack job in run {args.run_id} "
                f"(.github/workflows/windows.yml, pull_request, "
                f"head {args.head[:7]})"
            ),
            "line": f"PACKED: {line}",
            "status": STATUS[engine],
        }

    expected_path = ROOT / "packages" / "EXPECTED.json"
    expected = json.loads(expected_path.read_text(encoding="utf-8"))
    for engine, record in records.items():
        expected["engines"][engine] = record
    expected_path.write_text(
        json.dumps(expected, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    readme_path = ROOT / "packages" / "README.md"
    readme = readme_path.read_text(encoding="utf-8")
    for engine, record in records.items():
        row = (
            f"| {record['file']} | {record['cut']}, {record['build']} "
            f"(signed) | {record['sha256']} |"
        )
        readme, count = re.subn(
            rf"^\| {re.escape(record['file'])} \|.*$",
            row,
            readme,
            count=1,
            flags=re.MULTILINE,
        )
        if count != 1:
            return fail(f"packages/README.md has no row for {record['file']}")
    note = (
        "\nocr r77 was re-cut under the same number after CI refused the "
        "first signed bytes (a bare size_bytes in the manifest and the "
        "language_cost_not_measured record undeclared in the suite's "
        "exemption list); tts r85 did not move. ur stays declared "
        "unproven and not offered.\n"
    )
    if "ocr r77 was re-cut under the same number" not in readme:
        anchor = "are copied from EXPECTED.json, which is the authority."
        if anchor not in readme:
            return fail("packages/README.md lost its authority paragraph")
        readme = readme.replace(anchor, anchor + note, 1)
    readme_path.write_text(readme, encoding="utf-8")

    root_readme_path = ROOT / "README.md"
    root_readme = root_readme_path.read_text(encoding="utf-8")
    root_readme = root_readme.replace(
        "formats r69, tts r84 and ocr r76, all unsigned candidates",
        "formats r69 (unsigned candidate), tts r85 and ocr r77 (signed)",
        1,
    )
    root_readme_path.write_text(root_readme, encoding="utf-8")

    marker = ROOT / ".github" / "pack-request.json"
    if marker.exists():
        marker.unlink()

    paths = [
        "packages/ocr-engine.tar.gz",
        "packages/EXPECTED.json",
        "packages/README.md",
        "README.md",
        "ocr-engine/manifest.json",
        ".github/pack-request.json",
    ]
    subprocess.run(["git", "config", "user.name", "aasememam7800"], cwd=ROOT, check=True)
    subprocess.run(
        ["git", "config", "user.email", "aasememam7800@gmail.com"],
        cwd=ROOT,
        check=True,
    )
    subprocess.run(["git", "add", "-A", "--", *paths], cwd=ROOT, check=True)
    status = subprocess.run(
        ["git", "status", "--porcelain", "--", *paths],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    print(status)
    if not status.strip():
        return fail("nothing changed, so there is no cut to sign")
    message = (
        "packages: re-cut and sign ocr r77, measured in this job\n\n"
        + "\n".join(records[engine]["line"] for engine in sorted(records))
        + "\n\nThe first signed r77 bytes were refused by CI: a bare "
        "size_bytes in the manifest and language_cost_not_measured "
        "undeclared in the suite exemption list. ur stays declared "
        "unproven and not offered; tts r85 and formats r69 are "
        "untouched.\n\n— سراج\n"
    )
    subprocess.run(["git", "commit", "-m", message], cwd=ROOT, check=True)
    subprocess.run(
        ["git", "push", "origin", "HEAD:feat/language-declaration-2026-12-31"],
        cwd=ROOT,
        check=True,
    )
    print("signed cuts committed and pushed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
