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
import shutil
import subprocess
import sys

from tts_engine import contract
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
            # A UNC path begins \\server\share and matched neither pattern above, so it
            # passed the guard that exists to keep machine paths out of a shipped record.
            assert not item.startswith("\\\\"), item


def _mutation_module():
    import importlib.util
    path = os.path.join(ROOT, "tools", "mutation_check.py")
    spec = importlib.util.spec_from_file_location("mutation_check_for_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_shipped_mutation_record_describes_the_whole_table():
    """One row per entry, same ids, no extras.

    The record is shipped and read as the proof that every claim was tried. A subset run
    once rewrote it with two rows and the next archive was 11 KB short; the row count is
    the thing that caught it, so it is asserted here rather than left to a size check.
    """
    table = _mutation_module().TABLE
    with open(os.path.join(ROOT, "records", "mutation-table.json"), encoding="utf-8") as fh:
        record = json.load(fh)
    assert len(record["rows"]) == len(table), (len(record["rows"]), len(table))
    assert [row["id"] for row in record["rows"]] == [entry["id"] for entry in table]


def test_a_subset_run_refuses_to_write_the_shipped_record(tmp_path):
    """The guard, run rather than read: a copy of the tree, one entry, no --partial-record.

    Run against a copy so a killed test cannot leave this tree mutated.
    """
    tree = tmp_path / "tree"
    shutil.copytree(ROOT, tree, ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc"))
    before = (tree / "records" / "mutation-table.json").read_bytes()
    environment = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    run = subprocess.run([sys.executable, os.path.join("tools", "mutation_check.py"),
                          "--only", "M01"],
                         cwd=str(tree), env=environment, capture_output=True, text=True,
                         timeout=300)
    assert run.returncode == 3, (run.returncode, run.stdout[-2000:], run.stderr[-2000:])
    assert "REFUSED" in run.stdout, run.stdout[-2000:]
    assert (tree / "records" / "mutation-table.json").read_bytes() == before
    assert not (tree / "records" / ".mutation-table.partial.json").exists()


def test_the_machine_identity_is_the_bytes_not_the_tree(tmp_path, monkeypatch):
    """Who measured, as the digest of what ran - not the digest of what shipped.

    A build value travels inside the package, so it says the same thing on every machine
    that unpacks it. Two builds of one ffmpeg version can return different durations, so a
    version is not an identity either. This pins the identity to the binaries' content: two
    different binaries give two different identities, and the tree hash is not involved.
    """
    import hashlib

    from tts_engine import contract

    ffmpeg = tmp_path / "ffmpeg"
    ffmpeg.write_bytes(b"one build of ffmpeg")
    ffprobe = tmp_path / "ffprobe"
    ffprobe.write_bytes(b"one build of ffprobe")
    monkeypatch.setenv("TTS_FFMPEG", str(ffmpeg))
    monkeypatch.setenv("TTS_FFPROBE", str(ffprobe))

    first = contract.machine_identity()
    assert first["current"] is True and first["identity"], first
    expected = hashlib.sha256(
        ("ffmpeg %s\nffprobe %s\n" % (
            hashlib.sha256(ffmpeg.read_bytes()).hexdigest(),
            hashlib.sha256(ffprobe.read_bytes()).hexdigest())).encode("utf-8")
    ).hexdigest()[:16]
    assert first["identity"] == expected, (first["identity"], expected)
    build = contract.build_identity()
    assert first["identity"] != build.split("+")[1], "the identity is the tree hash again"

    ffmpeg.write_bytes(b"a different build of ffmpeg, with different bytes")
    second = contract.machine_identity()
    assert second["identity"] != first["identity"], "a changed binary kept the same identity"
    # a machine path is true on one machine: it is not published
    published = json.dumps(second)
    assert str(tmp_path) not in published, published


def test_a_cost_record_that_cannot_name_its_machine_is_not_current():
    """The 26 December record names a date, not a machine, so it must not claim current.

    A row stamped with a guess is worse than a row that says it does not know: the guess
    passes the check the stamp exists for.
    """
    with open(os.path.join(ROOT, "records", "matrix-2026-12-26.json"), encoding="utf-8") as fh:
        record = json.load(fh)
    if record.get("measured_current"):
        assert re.fullmatch(r"[0-9a-f]{16}", record.get("measured_on") or ""), record.get("measured_on")
    else:
        assert record.get("measured_on") is None, record.get("measured_on")
        assert record.get("measured_on_reason"), "not current, and nothing says why"
    for row in record.get("languages", []) + record.get("samples", []):
        assert row.get("measured_on") in (None, record.get("measured_on")), row.get("measured_on")

    manifest = contract.Engine(state_path="/tmp/never-written.json").build_manifest()
    block = manifest["build_identity"]
    if block["current"]:
        assert re.fullmatch(r"[0-9a-f]{16}", block["identity"]), block
        assert block["binaries"] and all(b["sha256"] for b in block["binaries"]), block
    else:
        assert block["identity"] is None and block["reason"], block
    assert "sha256" in json.dumps(block)
    for binary in block["binaries"]:
        assert "path" not in binary, binary


def test_the_verification_sentence_quotes_the_tolerances_the_code_compares():
    """250 ms is the aggregate check; the per-output tolerance is 1 ms for a wav, 48 for mp3.

    The sentence described outputs[].checks and quoted the aggregate number, two keys away
    from the right ones, so a reader would predict a pass for a file 200 ms short and get a
    failed verification. Both numbers are named now, and this holds the sentence to the
    values the manifest publishes and to the threshold verify.py actually compares.
    """
    from tts_engine import verify

    manifest = contract.Engine(state_path="/tmp/never-written.json").build_manifest()
    sentence = manifest["verification_rule"]
    tolerance = manifest["audio_length_tolerance"]
    assert tolerance["wav_ms"]["value"] == contract.AUDIO_LENGTH_TOLERANCE_MS["wav"]
    assert tolerance["mp3_ms"]["value"] == contract.AUDIO_LENGTH_TOLERANCE_MS["mp3"]
    assert ("%d ms for a wav" % tolerance["wav_ms"]["value"]) in sentence, sentence
    assert ("%d ms for an mp3" % tolerance["mp3_ms"]["value"]) in sentence, sentence
    aggregate = verify.THRESHOLDS["max_duration_error_ms"]
    assert contract.AGGREGATE_DURATION_ERROR_MS == aggregate, (
        contract.AGGREGATE_DURATION_ERROR_MS, aggregate)
    assert ("within %d ms" % aggregate) in sentence, sentence
    assert "audio_length_tolerance" in sentence, sentence


def test_the_machine_identity_block_holds_its_shape(monkeypatch):
    """The block's shape, held without depending on which binaries this box happens to have."""
    from tts_engine import audio

    real = contract.machine_identity()
    assert set(real) <= {"identity", "current", "binaries", "reason"}, real
    assert isinstance(real["binaries"], list) and real["binaries"], real
    for binary in real["binaries"]:
        assert set(binary) <= {"name", "sha256", "reason"}, binary
        assert "path" not in binary, "a machine path is not published"
    if real["current"]:
        assert re.fullmatch(r"[0-9a-f]{16}", real["identity"]), real
        assert all(b["sha256"] for b in real["binaries"]), real
    else:
        assert real["identity"] is None and real["reason"], real

    # neither binary locatable: not current, no invented identity, and a reason
    monkeypatch.setattr(audio, "resolve_tool", lambda name: "")
    missing = contract.machine_identity()
    assert missing["identity"] is None, missing
    assert missing["current"] is False, missing
    assert missing["reason"], missing
    assert all(b["sha256"] is None and b["reason"] for b in missing["binaries"]), missing
