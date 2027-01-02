"""Final adversarial round: package declaration and interface surfaces.

Each case tries to break the declaration the way a reviewer would:
tamper the shipped manifest, smuggle a file into the archive, escape
outputs_dir through a symlink, overwrite an existing output, feed the
contract a job it would silently reinterpret, and hand the panel/CLI a
finite-but-huge timing. — سراج
"""
import importlib.util
import json
import os
import pathlib
import shutil

from line_quality_engine.contract import capabilities, create_engine, run
from line_quality_engine.line_quality import LineCue, analyze
from line_quality_engine.line_quality_io import (SubtitleIOError,
    format_subtitles, parse_subtitles, read_subtitles)
from line_quality_engine.line_quality_ui import format_time

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _pack_module():
    spec = importlib.util.spec_from_file_location(
        "lqe_pack", ROOT / "tools" / "pack.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _copy_tree(tmp_path):
    copy = tmp_path / "lqe"
    shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(
        "__pycache__", "dist", "tests", "tools", ".pytest_cache"))
    return copy


def _src(tmp_path, text="Hello world this is fine", end="00:00:03,000"):
    src = tmp_path / "in.srt"
    src.write_text(f"1\n00:00:01,000 --> {end}\n{text}\n", encoding="utf-8")
    return src


def _job(src, out, tmp_path, operation="check", options=None, inputs=None):
    return {"job_id": "j", "operation": operation,
            "inputs": inputs if inputs is not None else
            [{"kind": "subtitles", "path": str(src)}],
            "state_dir": str(tmp_path / "state"),
            "outputs_dir": str(out),
            "options": options if options is not None else {"language": "en"}}


# --- package declaration -------------------------------------------------

def test_tampered_manifest_is_refused_not_just_build_and_languages(tmp_path):
    pack = _pack_module()
    copy = _copy_tree(tmp_path)
    manifest = json.loads((copy / "manifest.json").read_text(encoding="utf-8"))
    manifest["resources"]["network"] = True
    manifest["name"] = "Something Else"
    manifest["error_codes"] = []
    manifest["operations"] = manifest["operations"][:1]
    (copy / "manifest.json").write_text(json.dumps(manifest),
                                        encoding="utf-8")
    try:
        pack.check_manifest(copy)
    except SystemExit as e:
        assert "manifest_mismatch" in str(e), e
    else:
        raise AssertionError("tampered manifest passed check_manifest")


def test_symlink_or_extra_file_cannot_smuggle_into_archive(tmp_path):
    pack = _pack_module()
    copy = _copy_tree(tmp_path)
    secret = tmp_path / "secret.txt"
    secret.write_text("TOPSECRET", encoding="utf-8")
    os.symlink(secret, copy / "line_quality_engine" / "leak.txt")
    try:
        pack.check_manifest(copy)
    except SystemExit as e:
        assert "symlink_shipped" in str(e) or "unexpected_shipped" in str(e), e
    else:
        raise AssertionError("symlink leak passed check_manifest")
    (copy / "line_quality_engine" / "leak.txt").unlink()
    (copy / "line_quality_engine" / "notes.txt").write_text(
        "hi", encoding="utf-8")
    try:
        pack.check_manifest(copy)
    except SystemExit as e:
        assert "unexpected_shipped" in str(e), e
    else:
        raise AssertionError("extra shipped file passed check_manifest")


# --- contract run surface ------------------------------------------------

def test_output_symlink_cannot_escape_outputs_dir(tmp_path):
    src = _src(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    victim = tmp_path / "victim.txt"
    victim.write_text("ORIGINAL", encoding="utf-8")
    os.symlink(victim, out / "report.json")
    result = run(_job(src, out, tmp_path))
    assert result["status"] == "failed", result
    assert result["errors"][0]["code"] in ("output_exists",
                                           "output_unwritable")
    assert victim.read_text(encoding="utf-8") == "ORIGINAL"


def test_no_partial_output_when_second_output_is_blocked(tmp_path):
    src = _src(tmp_path, text="word " * 12, end="00:00:06,000")
    cues = read_subtitles(src)
    sid = [s.id for s in analyze(cues, language="en").suggestions
           if s.proposed_text][0]
    out = tmp_path / "out"
    out.mkdir()
    (out / "report.json").mkdir()
    # A previous run's output sits at fixed.srt. Preflight must leave
    # it untouched; cleanup-after-write would overwrite then delete
    # it, so the sentinel distinguishes the two mechanisms.
    (out / "fixed.srt").write_text("PREVIOUS OUTPUT", encoding="utf-8")
    result = run(_job(src, out, tmp_path, operation="apply",
                      options={"language": "en", "approve": [sid]}))
    assert result["status"] == "failed", result
    assert result["errors"][0]["code"] == "output_unwritable"
    assert (out / "fixed.srt").read_text(
        encoding="utf-8") == "PREVIOUS OUTPUT"


def test_languages_operation_does_not_silently_ignore_inputs(tmp_path):
    # Only the inputs guard can trip here: no language option given.
    out = tmp_path / "out"
    result = run(_job(None, out, tmp_path, operation="languages",
                      options={},
                      inputs=[{"kind": "subtitles",
                               "path": "/nonexistent/nope.srt"}]))
    assert result["status"] == "failed", result
    assert result["errors"][0]["code"] == "inputs_shape"


def test_languages_operation_does_not_silently_ignore_language(tmp_path):
    # Only the language-option guard can trip here: no inputs given.
    out = tmp_path / "out"
    result = run(_job(None, out, tmp_path, operation="languages",
                      options={"language": "en"}, inputs=[]))
    assert result["status"] == "failed", result
    assert result["errors"][0]["code"] == "options_shape"


def test_missing_operation_is_not_silently_a_check(tmp_path):
    src = _src(tmp_path)
    job = _job(src, tmp_path / "out", tmp_path)
    del job["operation"]
    result = run(job)
    assert result["status"] == "failed", result
    assert result["errors"][0]["code"] == "unknown_operation"


def test_os_error_gets_a_named_code_not_errno_text(tmp_path):
    src = _src(tmp_path)
    result = run(_job(src, src, tmp_path))  # outputs_dir is a file
    assert result["status"] == "failed", result
    assert result["errors"][0]["code"] == "output_unwritable"


def test_cost_expiry_is_computed_not_hardcoded_current():
    import datetime

    from line_quality_engine import contract
    today = datetime.date.today()
    assert "generated_at" not in capabilities(live=False)
    assert capabilities(live=True)["live"] is False
    original = contract.EXPIRES_AT
    try:
        # Expiry in the past: a hardcoded expired=False reds here,
        # whatever today's date is.
        contract.EXPIRES_AT = (today - datetime.timedelta(days=1)).isoformat()
        row = [c for c in capabilities(live=False)["costs"]
               if c["operation"] == "apply"][0]
        assert row["intent"] == "apply"
        assert row["expired"] is True
        assert row["usable"] is False
        assert row["cost_state"] == "expired"
        # Expiry in the future: a hardcoded expired=True reds here.
        contract.EXPIRES_AT = (today + datetime.timedelta(days=1)).isoformat()
        row = [c for c in capabilities(live=False)["costs"]
               if c["operation"] == "apply"][0]
        assert row["expired"] is False
        assert row["usable"] is True
        assert row["cost_state"] == "current"
    finally:
        contract.EXPIRES_AT = original


# --- huge finite timings ---------------------------------------------------

def test_huge_finite_timing_neither_crashes_panel_nor_writer():
    label = format_time(1e308)
    assert label.endswith(".000") and ":" in label
    text = format_subtitles([LineCue(0, 1e308, "hi")], "srt")
    assert "-->" in text and "hi" in text


def test_absurd_hour_field_is_named_parse_error_not_overflow():
    huge = "9" * 400
    try:
        parse_subtitles(
            f"1\n{huge}:00:01,000 --> {huge}:00:03,000\nhi\n", "srt")
    except SubtitleIOError as e:
        assert str(e).startswith("parse_error"), e
    else:
        raise AssertionError("absurd hour field parsed")
