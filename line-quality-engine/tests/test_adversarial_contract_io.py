"""Adversarial: break the declaration before Mohamed sees it.

Unknown operation must not succeed as check; malformed job shapes refuse
by name instead of crashing; apply never overwrites input or source;
an approval id from changed text is unknown, never applied to new text;
malformed timing fields refuse; apply cost is its own measurement.
— سراج
"""
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from line_quality_engine.contract import capabilities, run  # noqa: E402
from line_quality_engine.line_quality import LineCue, analyze  # noqa: E402
from line_quality_engine.line_quality_io import main, parse_subtitles  # noqa: E402

LONG = " ".join(["word"] * 30)


def _job(tmp_path, **kw):
    srt = tmp_path / "in.srt"
    srt.write_text("1\n00:00:01,000 --> 00:00:03,000\nHello world\n",
                   encoding="utf-8")
    job = {"job_id": "j", "operation": "check",
           "inputs": [{"kind": "subtitles", "path": str(srt)}],
           "state_dir": str(tmp_path / "state"),
           "outputs_dir": str(tmp_path / "out"),
           "options": {"language": "en"}}
    job.update(kw)
    return job


def test_unknown_operation_refused_not_run_as_check(tmp_path):
    r = run(_job(tmp_path, operation="delete_everything"))
    assert r["status"] == "failed"
    assert r["errors"][0]["code"] == "unknown_operation"
    assert r["outputs"] == []


def test_malformed_job_shapes_refuse_by_name(tmp_path):
    for job, code in [
            ("job", "job_shape"),
            (_job(tmp_path, inputs=["x"]), "inputs_shape"),
            (_job(tmp_path, inputs=[{"kind": "audio", "path": "x"}]),
             "inputs_kind"),
            (_job(tmp_path, inputs=[{"kind": "subtitles", "path": "a"}] * 3),
             "inputs_shape"),
            (_job(tmp_path, options="en"), "options_shape"),
            (_job(tmp_path, operation="apply",
                  options={"language": "en", "approve": "0:rewrap"}),
             "approval_shape")]:
        r = run(job)
        assert r["status"] == "failed" and r["errors"][0]["code"] == code, r


def test_contract_apply_never_overwrites_input(tmp_path):
    fixed = tmp_path / "fixed.srt"
    original = f"1\n00:00:01,000 --> 00:00:09,000\n{LONG}\n"
    fixed.write_text(original, encoding="utf-8")
    rep = analyze(parse_subtitles(original, "srt"), language="en")
    ids = [s.id for s in rep.suggestions if s.proposed_cues]
    r = run({"job_id": "j", "operation": "apply",
             "inputs": [{"kind": "subtitles", "path": str(fixed)}],
             "state_dir": str(tmp_path), "outputs_dir": str(tmp_path),
             "options": {"language": "en", "approve": ids[:1]}})
    assert r["status"] == "failed"
    assert r["errors"][0]["code"] == "output_equals_input"
    assert fixed.read_text(encoding="utf-8") == original


def test_progress_and_cancel_hooks_cannot_crash_run(tmp_path):
    r = run(_job(tmp_path), progress=lambda e: 1 / 0)
    assert r["status"] == "ok"
    assert r["warnings"][0]["code"] == "progress_callback_failed"
    r = run(_job(tmp_path), cancel=lambda: 1 / 0)
    assert r["status"] == "failed"
    assert r["errors"][0]["code"] == "cancel_check_failed"


def test_cli_apply_never_overwrites_source_or_existing(tmp_path, capsys):
    src = tmp_path / "src.srt"
    src.write_text("1\n00:00:01,000 --> 00:00:03,000\nSource line\n",
                   encoding="utf-8")
    tgt = tmp_path / "tgt.srt"
    tgt.write_text(f"1\n00:00:01,000 --> 00:00:09,000\n{LONG}\n",
                   encoding="utf-8")
    rep = analyze(parse_subtitles(tgt.read_text(), "srt"), language="en")
    rid = [s.id for s in rep.suggestions if s.proposed_cues][0]
    assert main(["apply", str(tgt), "--lang", "en", "--source", str(src),
                 "--approve", rid, "--out", str(src)]) == 2
    assert "output_equals_source" in capsys.readouterr().err
    assert "Source line" in src.read_text(encoding="utf-8")
    existing = tmp_path / "existing.srt"
    existing.write_text("keep me", encoding="utf-8")
    assert main(["apply", str(tgt), "--lang", "en", "--approve", rid,
                 "--out", str(existing)]) == 2
    assert "output_exists" in capsys.readouterr().err
    assert existing.read_text(encoding="utf-8") == "keep me"
    assert main(["apply", str(tgt), "--lang", "en", "--approve", rid,
                 "--out", str(tmp_path / "nope" / "x.srt")]) == 2
    assert "output_unwritable" in capsys.readouterr().err


def test_stale_approval_id_refused_on_changed_text(tmp_path, capsys):
    f = tmp_path / "stale.srt"
    f.write_text(f"1\n00:00:01,000 --> 00:00:09,000\n{LONG}\n",
                 encoding="utf-8")
    rep = analyze(parse_subtitles(f.read_text(), "srt"), language="en")
    sid = [s.id for s in rep.suggestions if s.proposed_cues][0]
    f.write_text("1\n00:00:01,000 --> 00:00:09,000\n"
                 + " ".join(["different"] * 25) + "\n", encoding="utf-8")
    out = tmp_path / "out.srt"
    assert main(["apply", str(f), "--lang", "en", "--approve", sid,
                 "--out", str(out)]) == 2
    assert "unknown_suggestion_ids" in capsys.readouterr().err
    assert not out.exists()


def test_malformed_timing_fields_refused():
    for text in ("1\n00:99:99,000 --> 01:99:99,000\nHi\n",
                 "1\n00:00:60,000 --> 00:01:00,000\nHi\n"):
        try:
            parse_subtitles(text, "srt")
        except ValueError as e:
            assert "parse_error" in str(e)
        else:
            raise AssertionError("malformed timing accepted")


def test_apply_cost_is_its_own_measurement_and_evidence_scoped():
    caps = capabilities()
    by_op = {c["operation"]: c for c in caps["costs"]}
    assert by_op["check"]["cost"]["sample_ref"].endswith("#check")
    assert by_op["apply"]["cost"]["sample_ref"].endswith("#apply")
    assert by_op["apply"]["samples"]["values"] != \
        by_op["check"]["samples"]["values"]
    cost = json.loads((ROOT / "cost-measurement.json").read_text("utf-8"))
    assert by_op["apply"]["samples"]["values"] == [
        cost["apply"]["rows"][t]["median_ms_per_1000_cues"]
        for t in ("ar", "en", "zh", "ja")]
    for row in caps["languages"]:
        if row["tag"] not in ("ar", "en", "zh", "ja"):
            assert "file:cost-measurement.json" not in row["evidence"]
