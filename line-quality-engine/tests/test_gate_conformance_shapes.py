"""Gate 1.5.1 shapes: the local gate run failed 9 checks on the
unsigned candidate; these pin the fixes so CI catches a regression
before the gate does. — سراج"""
import json
import re
from pathlib import Path

from line_quality_engine.contract import (capabilities, create_engine,
                                          manifest)

ROOT = Path(__file__).resolve().parents[1]


def test_name_is_identifier_and_units_are_tokens():
    m = manifest()
    assert re.fullmatch(r"[a-z][a-z0-9]*(-[a-z0-9]+)*", m["name"])
    for lang in m["languages"]:
        assert lang["max_cps"]["unit"] == "characters per seconds"
        if "max_wpm" in lang:
            assert lang["max_wpm"]["unit"] == "words per minutes"
    assert m["shipped_paths"] == sorted(m["shipped_paths"])
    assert "manifest.json" not in m["shipped_paths"]


def test_capabilities_live_state_and_costs(tmp_path):
    caps = create_engine(state_dir=str(tmp_path)).capabilities(live=True)
    assert caps["live"] is False
    assert "generated_at" not in caps
    assert caps["state"]["files"] == [
        str(tmp_path / "line-quality-state.json")]
    assert {c["operation"] for c in caps["costs"]} == {
        "check", "apply", "languages"}
    assert caps["refresh_after"]["value"] == 90
    assert caps["refresh_after"]["unit"] == "days"
    cost = json.loads((ROOT / "cost-measurement.json").read_text("utf-8"))
    for op in ("check", "apply", "languages"):
        rec = cost[op]
        assert rec["recorded_at"] and rec["evidence"]
        assert rec["how_to_reproduce"]


def test_gate_job_shape_runs_and_writes_state(tmp_path):
    src = tmp_path / "input.srt"
    src.write_text("1\n00:00:00,000 --> 00:00:02,000\nhello world\n\n"
                   "2\n00:00:02,000 --> 00:00:04,000\nsecond line\n",
                   encoding="utf-8")
    events = []
    result = create_engine(state_dir=str(tmp_path / "state")).run(
        {"job_id": "gate", "operation": "check",
         "inputs": [{"kind": "subtitles", "path": str(src)}],
         "options": {"languages": [{"tag": "en"}]},
         "outputs_dir": str(tmp_path / "out")},
        progress=events.append, cancel=lambda: False)
    assert result["status"] == "ok", result["errors"]
    assert result["metrics"]["cue_count"]["value"] == 2
    out = result["outputs"][0]
    assert re.fullmatch(r"\d+ bytes sha256:[0-9a-f]{64}",
                        out["readback"])
    assert (tmp_path / "state" / "line-quality-state.json").is_file()
    assert events and events[0]["stage"] == "done"
    assert events[0]["fraction"] == 1.0 and events[0]["detail"]
