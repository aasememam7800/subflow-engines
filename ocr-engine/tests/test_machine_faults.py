"""Machine-fault codes, driven by their cause, and where every declared code stands.

The three lists below are machine-read by the test at the bottom of this file: it parses
them, checks each count against the list it labels, checks the counts sum to the declared
total, checks no code appears twice, and checks every declared code appears once. So the
paragraph a reader is told to trust instead of counting tests is itself checked, and a code
added to the manifest without saying where it stands fails there rather than leaving this
header quietly short. It was short by one (pdf_too_long) until that test existed.

IN THE UNION (33): bad_job, bad_option, cancelled, ffmpeg_missing, frames_missing, frames_short_by_one, image_too_large, input_damaged, input_unreadable, job_id_reserved, job_id_unsafe, language_detected, language_not_loaded, lines_below_confidence, low_confidence_reading, model_missing, no_text_found, no_text_read, numerals_unreliable, output_exists, output_would_overwrite_input, output_write_failed, pdf_renderer_missing, readback_failed, state_recreated, state_unwritable, tesseract_failed, tesseract_missing, tesseract_version_unsupported, unsupported_input, video_length_unknown, video_too_long, video_undecodable

HAND-DRIVEN OUTSIDE THE SUITE (7): input_too_large, unsupported_language, multi_frame_image, no_video_stream, missing_state, pdf_unreadable, dependency_missing

NOT DRIVEN ANYWHERE (7):
- engine_error: unreachable by construction - raised only in the live-probe network check, which never runs inside run()
- internal_error: needs a planted defect, which is what the code is for
- model_version_mismatch: reachable only through tesseract_error_code on a message no real tesseract here emits
- numerals_repaired: needs a reading the Latin-digit repair actually changes
- pdf_pages_failed: needs a PDF with one page that will not render
- pdf_too_long: needs a PDF of more than 2,000 pages, which no fixture here builds
- read_from_unprepared_page: needs a page that preparation makes worse

dependency_missing stands with the hand-driven codes because it is driven through
the CLI door (tests/test_cli.py, a subprocess with numpy/Pillow blocked), not
through run(), so the union never sees it. — سراج

Driven here, one test each: input_unreadable, ffmpeg_missing, pdf_renderer_missing,
tesseract_failed (with a declared language and with none), tesseract_missing.

Each test drives the CAUSE and reads the code back out of run(). A test that plants the
code it expects proves nothing; a test that plants the fault and then reads the code does.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from ocr_engine import create_engine


def _read(engine, path, out, **options):
    return engine.run({"job_id": "t", "operation": "read",
                       "inputs": [{"path": str(path)}],
                       "options": {"lang": "en", **options},
                       "outputs_dir": str(out)},
                      progress=lambda event: None, cancel=lambda: False)


def _codes(result):
    return [row.get("code") for row in (result.get("errors") or [])]


@pytest.mark.skipif(os.name == "nt", reason="on Windows chmod 000 sets the read-only attribute and does not deny reading, so the file is still readable and the engine correctly returns a reading: this test cannot create the condition it needs")
def test_a_file_the_process_cannot_read_names_the_machine(tmp_path, sample):
    """A chmod-000 input is a permissions fact, not "not an input this engine reads"."""
    item = sample("latin", "clean")
    locked = tmp_path / "locked.png"
    locked.write_bytes(Path(item["file"]).read_bytes())
    os.chmod(locked, 0o000)
    out = tmp_path / "out"
    out.mkdir()
    engine = create_engine(state_path=str(tmp_path / "state"))
    try:
        result = _read(engine, locked, out)
    finally:
        os.chmod(locked, 0o644)
    assert _codes(result) == ["input_unreadable"], _codes(result)
    assert "not about the file's format" in result["errors"][0]["detail"]


def test_a_video_read_with_no_ffmpeg_names_the_environment_variable(tmp_path, video_en,
                                                                   monkeypatch):
    """A missing binary is named where it is looked for, with the way to fix it."""
    monkeypatch.setenv("OCR_FFMPEG", str(tmp_path / "no-such-ffmpeg"))
    out = tmp_path / "out"
    out.mkdir()
    engine = create_engine(state_path=str(tmp_path / "state"))
    result = _read(engine, video_en, out)
    assert _codes(result) == ["ffmpeg_missing"], _codes(result)
    assert "OCR_FFMPEG" in result["errors"][0]["detail"]


def test_a_pdf_read_with_no_renderer_names_the_missing_renderer(tmp_path, monkeypatch):
    """pypdfium2 absent is pdf_renderer_missing, not pdf_unreadable blaming the file."""
    from tools.bench_pdf import gate_pdf

    pdf = gate_pdf(str(tmp_path))
    monkeypatch.setitem(sys.modules, "pypdfium2", None)
    out = tmp_path / "out"
    out.mkdir()
    engine = create_engine(state_path=str(tmp_path / "state"))
    result = _read(engine, pdf, out)
    assert _codes(result) == ["pdf_renderer_missing"], _codes(result)


@pytest.mark.skipif(os.name == "nt", reason="the broken tesseract is a #!/bin/sh script and Windows refuses to execute it (WinError 193), so the failure under test never happens and the code that comes back is about the launcher, not about a broken install")
def test_a_broken_tesseract_binary_is_a_failure_not_a_missing_binary(tmp_path, sample,
                                                                     monkeypatch):
    """The binary is there, it starts, and it exits non-zero: tesseract_failed.

    It came back as tesseract_missing, whose note reads "no tesseract binary was
    found", so a user with a half-copied install or a mangled tessdata path was told
    to install what they already had - the one action that cannot help. This is the
    shape of the Windows defect the listing check exists for.
    """
    broken = tmp_path / "tesseract"
    broken.write_text("#!/bin/sh\necho 'Error opening data file /nope' >&2\nexit 1\n",
                      encoding="utf-8")
    os.chmod(broken, 0o755)
    monkeypatch.setenv("OCR_TESSERACT", str(broken))
    item = sample("latin", "clean")
    out = tmp_path / "out"
    out.mkdir()
    engine = create_engine(state_path=str(tmp_path / "state"))
    result = _read(engine, item["file"], out)
    assert _codes(result) == ["tesseract_failed"], _codes(result)


@pytest.mark.skipif(os.name == "nt", reason="the broken tesseract is a #!/bin/sh script and Windows refuses to execute it (WinError 193), so the failure under test never happens and the code that comes back is about the launcher, not about a broken install")
def test_a_broken_tesseract_with_no_language_is_the_same_code(tmp_path, sample, monkeypatch):
    """The other half of the split: the same failing binary, a job that declares no
    language.

    This one already returns tesseract_failed on r52, which is what makes the pair a
    finding rather than a bug report: with a declared language the read goes through
    require_lang and asks the binary for its language list, and THAT message matches
    no clause in the string chooser, so it falls to tesseract_missing; with auto the
    failure happens in the recogniser and falls to tesseract_failed. Same broken
    install, two codes, decided by whether the caller named a language.
    """
    broken = tmp_path / "tesseract"
    broken.write_text("#!/bin/sh\necho 'Error opening data file /nope' >&2\nexit 1\n",
                      encoding="utf-8")
    os.chmod(broken, 0o755)
    monkeypatch.setenv("OCR_TESSERACT", str(broken))
    item = sample("latin", "clean")
    out = tmp_path / "out"
    out.mkdir()
    engine = create_engine(state_path=str(tmp_path / "state"))
    job = {"job_id": "t", "operation": "read",
           "inputs": [{"path": str(item["file"])}], "options": {},
           "outputs_dir": str(out)}
    result = engine.run(job, progress=lambda event: None, cancel=lambda: False)
    assert _codes(result) == ["tesseract_failed"], _codes(result)


def test_an_absent_tesseract_is_still_a_missing_binary(tmp_path, sample, monkeypatch):
    """The other direction, so the fix cannot simply rename every failure."""
    monkeypatch.setenv("OCR_TESSERACT", str(tmp_path / "no-such-tesseract"))
    item = sample("latin", "clean")
    out = tmp_path / "out"
    out.mkdir()
    engine = create_engine(state_path=str(tmp_path / "state"))
    result = _read(engine, item["file"], out)
    assert _codes(result) == ["tesseract_missing"], _codes(result)


def test_the_header_accounts_for_every_declared_code():
    """The header's three lists, parsed and checked against the manifest.

    Presence alone would catch an omission and miss a double count or a stale total, so
    this checks the label against the list it labels, the sum against the declared total,
    and the sets against each other.
    """
    import json
    import re
    from pathlib import Path

    header = __doc__ or ""
    root = Path(__file__).resolve().parents[1]
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    declared = {row["code"] for bucket in manifest["error_codes"].values()
                for row in bucket}

    def labelled(label):
        match = re.search(label + r"\s*\((\d+)\):\s*([^\n]+)", header)
        assert match, f"the header has no line labelled {label!r}"
        count, body = int(match.group(1)), match.group(2)
        names = {name.strip().rstrip(".") for name in body.split(",") if name.strip()}
        assert len(names) == count, (f"{label} says {count} and lists {len(names)}: "
                                     f"{sorted(names)}")
        return names

    union = labelled("IN THE UNION")
    hand = labelled("HAND-DRIVEN OUTSIDE THE SUITE")
    block = header[header.index("NOT DRIVEN ANYWHERE"):]
    not_driven = {m.group(1) for m in re.finditer(r"^- ([a-z0-9_]+):", block, re.M)}
    stated = int(re.search(r"NOT DRIVEN ANYWHERE \((\d+)\)", header).group(1))
    assert len(not_driven) == stated, f"NOT DRIVEN says {stated}, lists {len(not_driven)}"

    assert not (union & hand) and not (union & not_driven) and not (hand & not_driven), \
        "a code appears in two of the three lists"
    together = union | hand | not_driven
    assert len(together) == len(union) + len(hand) + len(not_driven) == len(declared), \
        f"the three lists hold {len(together)} codes and the manifest declares {len(declared)}"
    assert together == declared, \
        f"missing from the header: {sorted(declared - together)}; not declared: {sorted(together - declared)}"


def test_the_audit_points_at_the_dev_cut_without_carrying_a_digest():
    """The pointer in AUDIT, and the absence of a number in it.

    A digest in the shipped AUDIT would describe the dev cut, which contains AUDIT, so it
    would change the artefact it describes. The pointer says where the evidence is and
    names no number; the number lives in the dev cut's PROOF.md. This test keeps both
    halves true: the sentence must be there, and no sha256 may appear in its section.
    """
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    audit = (root / "AUDIT.md").read_text(encoding="utf-8")
    marker = "## 16. Where the evidence for this build lives"
    assert marker in audit, "AUDIT has no section pointing at the dev cut"
    section = audit[audit.index(marker):]
    assert "dev cut" in section, "the section does not name the dev cut"
    assert "PROOF.md" in section, "the section does not say where the number lives"
    assert not re.search(r"\b[0-9a-f]{32,}\b", section), \
        "a digest appears in the shipped pointer, where it would describe another artefact"


def test_a_machine_that_cannot_name_its_binary_does_not_rewrite_the_record(tmp_path, monkeypatch):
    """A process that cannot identify its own tesseract must not write that into the record.

    measurement_table describes the RECORD: it ships inside the package and names the
    installation that took its numbers. When the process in front of it has no binary,
    the old behaviour put binary_missing into measurement_table.build_identity_reason,
    which is a field of the record - so a consumer comparing its own machine against the
    record read a record that had stopped describing itself, and the gate's c26 went red
    on a runner whose only fault was a missing binary.

    Withholding is for a record that names no machine. A process that cannot name its own
    binary has not lost the record's identity: capability may drop, and the process fact
    belongs where a consumer reads the answer's own identity.

    Mutation: put the reason back into measurement_table and this fails on the first
    assertion, which is the behaviour that was there before this test."""
    from ocr_engine import docs, identity as ident

    ident.installation.cache_clear()
    monkeypatch.setenv("OCR_TESSERACT", str(tmp_path / "no-such-tesseract"))
    monkeypatch.setenv("PATH", "")
    try:
        record = docs.manifest()["measurement_table"]
        assert "build_identity_reason" not in record, record
        assert record["path"] == "ocr_engine/measurements.json", record
        assert record["build_pointer"] == "/build/identity", record

        engine = create_engine(state_path=str(tmp_path / "state"))
        answer = docs.capabilities(state=engine.state)
        process = answer["build_identity"]
        assert process["build_identity_reason"] == "binary_missing", process
        assert process["identity"] in (None, ""), process
    finally:
        ident.installation.cache_clear()
