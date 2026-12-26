"""The shipped matrix record, and the scripts that can re-measure it.

A published number has to be checkable from the archive alone, so the record the
bounds came from ships inside the archive and the scripts that produced it do
too. These tests hold the record to the code: a bound that moved without the
record, or a record that drifted from the bounds, fails here.
"""
import ast
import json
import os
import re

from tts_engine.dub import MAX_CPS, MIN_CPS, MIN_SPEECH_MS, MIN_SPOKEN_COVERAGE

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RECORD = os.path.join(ROOT, "records", "matrix-2026-12-26.json")


def record():
    with open(RECORD, encoding="utf-8") as fh:
        return json.load(fh)


def test_the_record_ships_and_holds_the_whole_matrix():
    data = record()
    assert len(data["languages"]) == 9
    assert len(data["samples"]) == 4
    cues = [c for e in data["languages"] for c in e["cues"]] + \
           [c for s in data["samples"] for c in s["cues"]]
    assert len(cues) == 48
    for cue in cues:
        for key in ("chars", "speech_ms", "cps", "coverage", "status", "would_fail"):
            assert key in cue, key


def test_the_record_agrees_with_the_bounds_in_the_code():
    data = record()
    assert data["bounds"] == {"max_cps": MAX_CPS, "min_cps": MIN_CPS,
                             "min_speech_ms": MIN_SPEECH_MS}
    summary = data["summary"]
    assert summary["fastest_cps"] < MAX_CPS, "the bound is not above the fastest real delivery"
    assert summary["min_coverage"] >= MIN_SPOKEN_COVERAGE
    assert summary["would_fail_on_these_bounds"] == 0
    assert summary["failed_in_the_runs"] == 0


def test_the_record_names_the_scripts_that_produce_it():
    data = record()
    assert "tools/matrix_run.py" in data["how_to_reproduce"]
    assert "tools/matrix_samples.py" in data["how_to_reproduce"]
    for name in ("matrix_run.py", "matrix_samples.py"):
        path = os.path.join(ROOT, "tools", name)
        assert os.path.exists(path), name
        source = open(path, encoding="utf-8").read()
        assert "records/matrix-2026-12-26.json" in source or "RECORD" in source
        assert "edge" in source and "ffmpeg" in source, name


def test_every_language_in_the_record_verified():
    data = record()
    for entry in data["languages"]:
        assert entry["verify_ok"] is True, entry["label"]
    # the one sample that does not verify is the tight one, and its reason is
    # the sample's own unfittable cues rather than a defect
    not_ok = [s for s in data["samples"] if not s["verify_ok"]]
    assert [s["sample"] for s in not_ok] == ["tight_ar"]
    assert any("overlap" in r for r in not_ok[0]["reasons"])


def test_the_mutation_record_names_no_path_of_this_machine():
    """The record ships, so it must not bake in where it ran.

    A path inside a shipped file makes the manifest's build value recompute only
    in the tree that wrote the record: a fresh extraction of the archive would
    refuse its own manifest as soon as the table was reproduced there, which is
    the check a reviewer is asked to run.
    """
    with open(os.path.join(ROOT, "records", "mutation-table.json"), encoding="utf-8") as fh:
        data = json.load(fh)
    assert data["ran_in"] == "<package root>"
    # Read the writer through the parser, not as text: the table's own entry for
    # this claim quotes the line, so a substring search would find that copy and
    # stay green while the real call wrote this machine's path again.
    with open(os.path.join(ROOT, "tools", "mutation_check.py"), encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    markers = [node for node in ast.walk(tree)
               if isinstance(node, ast.Call)
               and getattr(node.func, "attr", None) == "dump"
               and node.args and isinstance(node.args[0], ast.Dict)
               and any(isinstance(k, ast.Constant) and k.value == "ran_in"
                       for k in node.args[0].keys)]
    assert markers, "the record writer no longer declares ran_in"
    value = markers[0].args[0].values[
        [k.value for k in markers[0].args[0].keys].index("ran_in")]
    assert isinstance(value, ast.Constant) and value.value == "<package root>", \
        "the writer puts this machine's path back the next time the table runs"
    stack = [data]
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            stack.extend(item.values())
        elif isinstance(item, list):
            stack.extend(item)
        elif isinstance(item, str):
            assert not item.startswith("/"), item
            assert not re.match(r"^[A-Za-z]:[\\/]", item), item
