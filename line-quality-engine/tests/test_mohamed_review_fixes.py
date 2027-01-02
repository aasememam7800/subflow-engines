"""Mohamed's changes-requested review on PR #27 (head b4b40ec).

Three defects: an apply report describing the input instead of the
output, a cancellation bound contradicted by the package's own cost
measurement with cancel polled only before work starts, and a missing
blank separator silently folding two cues into one. — سراج
"""
import json
import math
import pathlib

from line_quality_engine import contract
from line_quality_engine.contract import capabilities, manifest, run
from line_quality_engine.line_quality import analyze
from line_quality_engine.line_quality_io import (SubtitleIOError,
    parse_subtitles, read_subtitles)

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _job(src, out, tmp_path, operation="apply", options=None):
    return {"job_id": "j", "operation": operation,
            "inputs": [{"kind": "subtitles", "path": str(src)}],
            "state_dir": str(tmp_path / "state"),
            "outputs_dir": str(out),
            "options": options or {"language": "en"}}


def test_apply_report_describes_the_output_not_the_input(tmp_path):
    # Mohamed's repro: one long cue, approve its split, two cues out.
    src = tmp_path / "in.srt"
    src.write_text("1\n00:00:01,000 --> 00:00:09,000\n"
                   + " ".join(["word"] * 30) + "\n", encoding="utf-8")
    cues = read_subtitles(src)
    sid = [s.id for s in analyze(cues, language="en").suggestions
           if s.code == "split_cue"][0]
    out = tmp_path / "out"
    result = run(_job(src, out, tmp_path,
                      options={"language": "en", "approve": [sid]}))
    assert result["status"] == "ok", result
    assert len(read_subtitles(out / "fixed.srt")) == 2
    # Every surface describes the resulting state, like the CLI door.
    assert result["metrics"]["cue_count"]["value"] == 2
    assert result["report"]["cue_count"] == 2
    on_disk = json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert on_disk["cue_count"] == 2
    # The just-applied suggestion is not still offered as pending.
    assert sid not in [s["id"] for s in result["report"]["suggestions"]]


def test_cancel_arriving_mid_run_is_observed_and_writes_nothing(tmp_path):
    src = tmp_path / "in.srt"
    blocks = []
    for i in range(300):
        blocks.append(f"{i + 1}\n00:{i // 60:02d}:{i % 60:02d},000 --> "
                      f"00:{i // 60:02d}:{i % 60:02d},900\n"
                      f"line number {i} is fine\n")
    src.write_text("\n".join(blocks), encoding="utf-8")
    calls = {"n": 0}

    def cancel():
        calls["n"] += 1
        return calls["n"] > 6  # only reachable via in-analyze polling

    out = tmp_path / "out"
    result = run(_job(src, out, tmp_path, operation="check"),
                 cancel=cancel)
    assert result["status"] == "cancelled", result
    assert calls["n"] > 6  # polled inside analyze, not once up front
    assert not (out / "report.json").exists()


def test_cancellation_bound_is_derived_from_measured_cost():
    caps = capabilities(live=False)
    cancel = caps["cancellation"]
    assert cancel["granularity"] != "whole_run"
    worst = cancel["worst_case_ms"]
    # The envelope's source must be the file that actually holds the
    # cancel-relevant measurement, not the language percentiles.
    assert "cost-measurement" in worst["source"]
    # The bound must cover one poll interval at the slowest measured
    # apply rate, and the interval itself must stay small.
    interval = contract.CANCEL_POLL_EVERY_CUES
    assert interval <= 64
    slowest_ms_per_cue = max(contract._COST_VALUES["apply"]) / 1000
    assert worst["value"] >= math.ceil(interval * slowest_ms_per_cue)
    assert manifest()["cancellation"] == cancel


def test_missing_blank_separator_refuses_by_name_not_folds():
    text = ("1\n00:00:01,000 --> 00:00:02,000\nfirst\n"
            "2\n00:00:03,000 --> 00:00:04,000\nsecond\n")
    try:
        parse_subtitles(text, "srt")
    except SubtitleIOError as e:
        assert str(e).startswith("missing_cue_separator"), e
        assert "line 4" in str(e), e
    else:
        raise AssertionError("missing separator folded cues silently")


def test_missing_blank_separator_without_index_refuses_by_name():
    text = ("00:00:01,000 --> 00:00:02,000\nfirst\n"
            "00:00:03,000 --> 00:00:04,000\nsecond\n")
    try:
        parse_subtitles(text, "srt")
    except SubtitleIOError as e:
        assert str(e).startswith("missing_cue_separator"), e
    else:
        raise AssertionError("missing separator folded cues silently")


def test_normal_two_line_cue_still_parses():
    text = ("1\n00:00:01,000 --> 00:00:02,000\nfirst line\nsecond line\n\n"
            "2\n00:00:03,000 --> 00:00:04,000\nother\n")
    cues = parse_subtitles(text, "srt")
    assert [c.text for c in cues] == ["first line\nsecond line", "other"]


def test_shipped_manifest_and_docs_do_not_name_the_host_app():
    shipped = [ROOT / "manifest.json", ROOT / "README.md",
               *sorted((ROOT / "line_quality_engine").glob("*.py"))]
    for path in shipped:
        assert "Sardoon" not in path.read_text(encoding="utf-8"), path
    assert "Sardoon" not in json.dumps(manifest())


def test_apply_cost_measurement_includes_output_reanalysis():
    # Mohamed, approving 1b4fcf3: the apply fix added a full second
    # analyze to the shipped path, so the published apply cost must be
    # measured on that path, not on analyze+apply alone.
    script = (ROOT / "tools" / "measure_cost.py").read_text(encoding="utf-8")
    assert "analyze(fixed" in script
    cost = json.loads((ROOT / "cost-measurement.json").read_text("utf-8"))
    assert "re-analyze" in cost["apply"]["sample"]
    caps = capabilities(live=False)
    by_op = {c["operation"]: c for c in caps["costs"]}
    for op, rows in (("check", cost["rows"]),
                     ("apply", cost["apply"]["rows"])):
        assert by_op[op]["samples"]["values"] == [
            rows[t]["median_ms_per_1000_cues"]
            for t in ("ar", "en", "zh", "ja")], op
