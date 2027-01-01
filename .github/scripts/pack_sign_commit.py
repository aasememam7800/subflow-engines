"""Sign the measured OCR and TTS cuts and commit them with their archives.

Run only by the pack job, after the packers have printed their PACKED lines
from the bytes they produced on that runner. The signed status is written
here, from those measured lines, in the same commit as the archives - never
before the bytes exist. formats r69 is untouched: its archive and record
stay as they are.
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
    # Both cuts are re-cut under the same numbers because the signed bytes
    # were refused in review (Mohamed, changes requested at 6cb543de): ur
    # was excluded in the declaration only and still read, pt-BR was missing
    # from voices.by_language and accepts, hi/id/ms were proven with no
    # evidence in the package, and the OCR tests digest named 25 of 26 files.
    # The same re-cut the packages README records for r69 and r77.
    "tts-engine": ("r85", "tts-engine.zip"),
    "ocr-engine": ("r77", "ocr-engine.tar.gz"),
}
STATUS = {
    "tts-engine": (
        "signed: tts r85 re-cut after review refused the first signed bytes "
        "(pt-BR declared in languages but missing from voices.by_language "
        "and accepts[].text_languages, which carried one grouped pt row) - "
        "pt-BR and pt-PT now stand apart in both fields, each citing the "
        "split artefact measured 2026-12-31; the eleven declared languages "
        "stay proven:false, online opt-in only, quality unmeasured until "
        "human listening. Manifest and mutation baseline regenerated on "
        "the pack runner, packer checks passed on these bytes."
    ),
    "ocr-engine": (
        "signed: ocr r77 re-cut after review refused the first signed bytes "
        "(ur excluded in the declaration only and still readable, hi/id/ms "
        "proven with quality null and no cost or evidence in the package, "
        "tests digest naming 25 of 26 files) - ur, hi, id and ms are now "
        "declared proven:false with offered_for empty and the read path "
        "refuses them by tag, by model name and inside a set, on the "
        "contract door, the pipeline and the CLI; proven means quality and "
        "cost evidence ships in this package. Every optional download is "
        "pinned with size, sha256, Apache-2.0 licence and explicit "
        "consent; ara+eng ship in the archive. Tests digest rebuilt in "
        "the pack step and manifest regenerated on the pack runner, "
        "packer checks passed on these bytes."
    ),
}

CURRENT_CUT_NOTE_START = "<!-- current-cut-note:start -->"
CURRENT_CUT_NOTE_END = "<!-- current-cut-note:end -->"
# Paragraphs earlier pack runs inserted after the authority sentence without
# removing the paragraph they superseded. They are history now, and the
# marked block is the one current statement: a later pack replaces that
# block instead of adding another paragraph beside it. The starts are
# patterns, not one cut's numbers, so the cleanup does not go stale with
# the next cut either.
SUPERSEDED_NOTE_STARTS = (
    r"tts r\d+ and ocr r\d+ were re-cut under the same numbers after",
    r"ocr r\d+ was re-cut under the same number after CI refused",
    r"tts r\d+ and ocr r\d+ are signed cuts:",
)


def _cut_state(status: str) -> str:
    if status.startswith("signed:"):
        return "signed"
    if status.startswith("unsigned candidate:"):
        return "unsigned candidate"
    return "recorded in EXPECTED.json"


def _unproven_tags(manifest: dict, *, unoffered_only: bool = False) -> list[str]:
    tags = []
    for language in manifest.get("languages", []):
        if language.get("proven"):
            continue
        if unoffered_only and language.get("offered_for"):
            continue
        tags.append(str(language["tag"]))
    return tags


def current_cut_note(expected: dict, manifests: dict[str, dict]) -> str:
    """Derive the README note from the records and manifests being signed.

    The note used to be a constant naming one cut, so the next pack would
    have written that cut's numbers and reasons again until somebody
    remembered to edit the constant. Nothing here is remembered: the cut
    labels and states come from EXPECTED.json after this pack's records
    are written into it, and the unproven language lists come from the
    manifests regenerated on the pack runner. The reasons and limits for
    a cut stay in its EXPECTED.json status, which is written per cut.
    """
    engines = expected["engines"]
    cuts = ", ".join(
        f"{engine.removesuffix('-engine')} {engines[engine]['cut']} "
        f"({_cut_state(str(engines[engine].get('status', '')))})"
        for engine in ("formats-engine", "tts-engine", "ocr-engine")
    )
    ocr_unoffered = _unproven_tags(manifests["ocr-engine"], unoffered_only=True)
    tts_unproven = _unproven_tags(manifests["tts-engine"])
    return (
        f"Current cuts: {cuts}. "
        f"OCR languages declared unproven and not offered: "
        f"{', '.join(ocr_unoffered) or 'none'}. "
        f"TTS languages declared unproven: "
        f"{', '.join(tts_unproven) or 'none'}. "
        "This note is generated from EXPECTED.json and the engine "
        "manifests when a cut is signed; the per-cut status in "
        "EXPECTED.json carries the reasons and limits for each cut."
    )


def fail(message: str) -> int:
    print(f"REFUSED: {message}", file=sys.stderr)
    return 1


def replace_current_cut_note(readme: str, note: str) -> str | None:
    """Put the current-cut note in packages/README.md, replacing the old one.

    Returns None when the README has neither the marked block nor the
    authority sentence to anchor it to, so the caller can refuse by name
    rather than guess where the current record belongs.
    """
    block = f"{CURRENT_CUT_NOTE_START}\n{note}\n{CURRENT_CUT_NOTE_END}"
    marked = re.compile(
        re.escape(CURRENT_CUT_NOTE_START)
        + r".*?"
        + re.escape(CURRENT_CUT_NOTE_END),
        flags=re.DOTALL,
    )
    if marked.search(readme):
        # Replace every marked block with one: a duplicated block is the
        # same stale-paragraph failure wearing markers.
        readme = marked.sub(block, readme, count=1)
        return _drop_extra_blocks(readme, block)

    anchor = "are copied from EXPECTED.json, which is the authority."
    if anchor not in readme:
        return None
    for start in SUPERSEDED_NOTE_STARTS:
        # A superseded paragraph runs to the blank line after it, except
        # the signed-cuts one, which an earlier insertion glued to the
        # historical "They said ..." sentence that follows it.
        paragraph = re.compile(
            r"^" + start + r".*?(?:\n[ \t]*\n|(?=\n They said )|\Z)",
            flags=re.DOTALL | re.MULTILINE,
        )
        readme = paragraph.sub("", readme, count=1)
    readme = readme.replace(anchor, anchor + "\n" + block + "\n", 1)
    # The historical sentence the signed-cuts paragraph was glued to now
    # stands as its own paragraph again.
    readme = readme.replace("\n They said ", "\n\nThey said ", 1)
    readme = re.sub(
        "(" + re.escape(CURRENT_CUT_NOTE_END) + r")\n{3,}", r"\1\n\n", readme
    )
    return readme


def _drop_extra_blocks(readme: str, block: str) -> str:
    first = readme.find(block)
    head, tail = readme[: first + len(block)], readme[first + len(block) :]
    tail = re.sub(
        r"\n*"
        + re.escape(CURRENT_CUT_NOTE_START)
        + r".*?"
        + re.escape(CURRENT_CUT_NOTE_END)
        + r"\n*",
        "\n\n",
        tail,
        flags=re.DOTALL,
    )
    return head + tail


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
    try:
        manifests = {
            engine: json.loads(
                (ROOT / engine / "manifest.json").read_text(encoding="utf-8")
            )
            for engine in ("tts-engine", "ocr-engine")
        }
        note = current_cut_note(expected, manifests)
    except (KeyError, OSError, TypeError, ValueError) as error:
        return fail(f"the current-cut note cannot be derived: {error!r}")
    readme = replace_current_cut_note(readme, note)
    if readme is None:
        return fail("packages/README.md lost its authority paragraph")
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
        "packages/tts-engine.zip",
        "packages/ocr-engine.tar.gz",
        "packages/EXPECTED.json",
        "packages/README.md",
        "README.md",
        "tts-engine/manifest.json",
        "tts-engine/records/mutation-baseline.json",
        "ocr-engine/manifest.json",
        "ocr-engine/ocr_engine/tests_digest.json",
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
        "packages: re-cut and sign tts r85 and ocr r77, measured in this job\n\n"
        + "\n".join(records[engine]["line"] for engine in sorted(records))
        + "\n\nThe first signed bytes were refused in review: ur was "
        "readable despite being declared unoffered, hi/id/ms were proven "
        "with no evidence in the package, pt-BR was missing from "
        "voices.by_language and accepts, and the OCR tests digest named "
        "25 of 26 files. ur, hi, id and ms stay declared unproven, not "
        "offered, and refused by the read path; formats r69 is "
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
