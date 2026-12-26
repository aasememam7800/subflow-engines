"""The job's `inputs`: one object that the three engines' two shapes both read.

The contract does not settle this field. One engine reads a mapping keyed by
kind, another a list of `{kind, path}`, and the third reads either. The layer
passes one object; these tests prove it answers both readings, and the real
engines' own tests prove the engines read it.
"""

from __future__ import annotations

from engine_link.jobs import EngineInputs, build_job
from engine_link.router import Request
from engine_link.router import route


def test_it_is_a_mapping_keyed_by_kind():
    inputs = EngineInputs([("subtitles", "/tmp/in.srt")])
    assert inputs["subtitles"] == "/tmp/in.srt"
    assert inputs.get("subtitles") == "/tmp/in.srt"
    assert isinstance(inputs, dict)


def test_it_iterates_as_the_contracts_list_of_pairs():
    inputs = EngineInputs([("media", "/tmp/in.mp4")])
    assert list(inputs) == [{"kind": "media", "path": "/tmp/in.mp4"}]


def test_a_single_input_also_answers_to_path():
    inputs = EngineInputs([("image", "/tmp/in.png")])
    assert inputs.get("path") == "/tmp/in.png"


def test_two_inputs_do_not_claim_one_path():
    inputs = EngineInputs([("image", "/tmp/a.png"), ("mask", "/tmp/b.png")])
    assert inputs.get("path") is None
    assert len(list(inputs)) == 2


def test_len_counts_the_inputs_not_the_convenience_key():
    assert len(EngineInputs([("image", "/tmp/in.png")])) == 1
    assert len(EngineInputs([("a", "/tmp/a"), ("b", "/tmp/b")])) == 2


def test_the_three_readings_the_engines_use_all_work():
    inputs = EngineInputs([("subtitles", "/tmp/in.srt")])
    # formats: list(job["inputs"]) then inputs[0].get("path")
    as_list = list(inputs)
    assert len(as_list) == 1 and as_list[0].get("path") == "/tmp/in.srt"
    # tts: (job["inputs"] or {}).get("subtitles")
    assert (inputs or {}).get("subtitles") == "/tmp/in.srt"
    # ocr: isinstance(dict) then .get("path") or .get("subtitles")
    assert isinstance(inputs, dict)
    assert inputs.get("path") or inputs.get("subtitles")


def test_a_job_is_built_from_the_plan(stub_dir, state_root, brand):
    from conftest import make_engine
    from engine_link import EngineLink

    directory = make_engine(stub_dir, "a", id="alpha")
    link = EngineLink([directory], state_root, brand)
    link.discover()
    plan = link.route(Request("echo", {"text": "/tmp/in.txt"}))
    job = build_job(plan, "/tmp/work")
    assert job["engine"] == "alpha"
    assert job["operation"] == "echo"
    assert job["outputs_dir"] == "/tmp/work"
    assert job["inputs"]["text"] == "/tmp/in.txt"
    assert job["job_id"] == plan.job_id
