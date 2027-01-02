"""Contract interface: manifest/capabilities/run for the gate."""
import json

from line_quality_engine.contract import capabilities, create_engine, manifest, run


def test_three_calls_exist_and_answer_offline():
    m = manifest()
    assert m["contract_version"] == "1.5"
    assert m["entry"] == {"module": "line_quality_engine.contract",
                          "factory": "create_engine"}
    assert len(m["languages"]) == 20
    caps = capabilities(live=False)
    assert caps["live"] is False
    assert caps["state"]["key"] == "line-quality-engine"
    assert capabilities(live=False) == caps  # deterministic


def test_no_bare_numbers_in_manifest_or_capabilities():
    def walk(node, path=""):
        if isinstance(node, bool):
            return
        if isinstance(node, (int, float)):
            raise AssertionError(f"bare number at {path}: {node}")
        if isinstance(node, dict):
            if "value" in node and "unit" in node:
                return  # envelope; its value is the measured figure
            for k, v in node.items():
                walk(v, f"{path}.{k}")
        elif isinstance(node, list):
            for i, v in enumerate(node):
                walk(v, f"{path}[{i}]")
    walk(manifest())
    walk(capabilities(live=False))


def test_run_check_writes_verified_report(tmp_path):
    src = tmp_path / "in.srt"
    src.write_text("1\n00:00:00,000 --> 00:00:02,000\nHello world\n",
                   encoding="utf-8")
    out = tmp_path / "out"
    result = run({"job_id": "j1", "operation": "check",
                  "inputs": [{"kind": "subtitles", "path": str(src)}],
                  "state_dir": str(tmp_path / "state"),
                  "outputs_dir": str(out),
                  "options": {"language": "en"}})
    assert result["status"] == "ok", result["errors"]
    assert result["outputs"][0]["verified"] is True
    assert result["outputs"][0]["primary"] is True
    assert json.loads((out / "report.json").read_text(
        encoding="utf-8"))["cue_count"] == 1


def test_run_refuses_mapping_inputs_and_missing_state(tmp_path):
    bad = run({"operation": "check",
               "inputs": {"subtitles": "x.srt"},
               "state_dir": str(tmp_path), "outputs_dir": str(tmp_path)})
    assert bad["status"] == "failed"
    assert "inputs" in bad["errors"][0]["detail"]
    nostate = run({"operation": "check",
                   "inputs": [{"kind": "subtitles", "path": "x.srt"}],
                   "outputs_dir": str(tmp_path)})
    assert nostate["errors"][0]["code"] == "state_location_missing"


def test_apply_without_approval_refuses(tmp_path):
    src = tmp_path / "in.srt"
    src.write_text("1\n00:00:00,000 --> 00:00:02,000\nHello\n",
                   encoding="utf-8")
    result = create_engine(str(tmp_path)).run(
        {"operation": "apply",
         "inputs": [{"kind": "subtitles", "path": str(src)}],
         "outputs_dir": str(tmp_path / "out"), "options": {}})
    assert result["errors"][0]["code"] == "approval_missing"
