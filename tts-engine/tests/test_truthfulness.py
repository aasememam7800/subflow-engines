"""Every number names its basis, every absent member is named, every reason is true.

A reason string and a number are both factual claims: they are checked by running
the engine, not by reasoning about what the engine is for.
"""
import json
import os
import subprocess
import sys
import zipfile

import pytest

from tts_engine import contract

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ALLOWED = {"measured", "derived", "policy"}


def _envelopes(node):
    if isinstance(node, dict):
        if "value" in node and "basis" in node:
            yield node
            return
        for value in node.values():
            yield from _envelopes(value)
    elif isinstance(node, list):
        for value in node:
            yield from _envelopes(value)


def test_basis_is_one_of_the_three_allowed_values():
    engine = contract.Engine(state_path="/tmp/never-written.json")
    for document in (engine.manifest(), engine.capabilities(live=False)):
        for env in _envelopes(document):
            assert env["basis"] in ALLOWED, env


def test_a_policy_number_names_the_rule_it_comes_from():
    engine = contract.Engine(state_path="/tmp/never-written.json")
    policies = [env for doc in (engine.manifest(), engine.capabilities(live=False))
                for env in _envelopes(doc) if env["basis"] == "policy"]
    assert policies, "this engine has policy numbers; they must be labelled"
    for env in policies:
        assert env["derived_from"] and all(isinstance(r, str) and r for r in env["derived_from"]), env


def test_the_numbers_that_were_mislabelled_are_policy_now():
    engine = contract.Engine(state_path="/tmp/never-written.json")
    manifest = engine.manifest()
    # 4 concurrent requests is the configured default, not a measured probe
    assert manifest["limits"]["max_parallel"]["basis"] == "policy"
    assert "max_parallel" in manifest["limits"]["max_parallel"]["derived_from"][0]
    assert manifest["resources"]["cpu_cores"]["basis"] == "policy"
    caps = engine.capabilities(live=False)
    assert caps["refresh_after"]["basis"] == "policy"
    # r3: the cancel bounds are measured now, and each case names its condition
    # r3: the worst case is a stated detection bound plus a measured return
    assert caps["cancellation"]["worst_case_ms"]["basis"] == "derived"
    assert caps["cancellation"]["in_flight_request_ms"]["basis"] == "measured"
    assert caps["cancellation"]["external_tool_step_ms"]["basis"] == "measured"
    assert caps["min_samples"]["basis"] == "policy"
    assert isinstance(caps["cost_rule"], str) and "tolerance" in caps["cost_rule"]


def test_every_audio_format_is_measured_or_named_as_unmeasured(tmp_path):
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    caps = engine.capabilities(live=False)
    manifest = engine.manifest()
    measured = {(c["operation"], c["format"]) for c in caps["costs"]}
    named = {(r["operation"], r["format"]) for r in caps["costs_not_measured"]
             if r["kind"] == "format"}
    for produced in manifest["produces"]:
        if produced["kind"] != "audio":
            continue
        for fmt in produced["formats"]:
            assert ("dub", fmt) in measured | named, fmt
    assert all(r.get("reason") for r in caps["costs_not_measured"])


def test_unmeasured_members_are_named_with_reasons(tmp_path):
    from tts_engine.state import StateStore
    state = str(tmp_path / "state.json")
    StateStore(state, "tts").update({
        "catalog": [{"id": "v1", "locale": "ar-EG", "gender": "Female", "provider": "edge"},
                    {"id": "v2", "locale": "it-IT", "gender": "Female", "provider": "edge"}],
        "cost_samples": [
            {"operation": "dub", "format": "mp3", "wall": 100.0, "size": 20.0,
             "at": "2026-12-26", "version": contract.VERSION} for _ in range(3)]})
    caps = contract.Engine(state_path=state).capabilities(live=False)
    rows = caps["costs_not_measured"]
    assert {r["kind"] for r in rows} == {"format", "provider", "language"}
    assert [r["format"] for r in rows if r["kind"] == "format"] == ["wav"]
    assert [r["provider"] for r in rows if r["kind"] == "provider"] == ["tone"]
    languages = {r["language"] for r in rows if r["kind"] == "language"}
    proven = {tag for tag, _ in contract.PROVEN_LANGUAGES}
    assert not (languages & proven)
    assert all(r["reason"] for r in rows)


@pytest.mark.parametrize("name,builder", [
    ("a.docx", "docx"), ("a.xlsx", "xlsx"), ("a.png", "png"), ("a.txt", "txt"),
])
def test_the_not_applicable_reasons_hold_when_the_engine_is_actually_run(tmp_path, name, builder):
    """documents, spreadsheets, images and free text are refused, not parsed."""
    path = tmp_path / name
    if builder == "docx":
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("word/document.xml", "<w:document/>")
    elif builder == "xlsx":
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("xl/worksheets/sheet1.xml", "<sheetData/>")
    elif builder == "png":
        path.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 40)
    else:
        path.write_text("just prose with no timestamps at all\n", encoding="utf-8")
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    result = engine.run({"job_id": "na", "operation": "dub",
                         "inputs": [{"kind": "subtitles", "path": str(path)}],
                         "options": {"provider": "tone",
                                     "languages": [{"tag": "en", "voice": "tone-en"}]},
                         "outputs_dir": str(tmp_path / "out")})
    assert result["status"] == "failed"
    assert any("no cues parsed" in e["detail"] for e in result["errors"]), result["errors"]


def test_a_vtt_input_is_accepted_so_accepts_formats_is_true(tmp_path):
    src = tmp_path / "in.vtt"
    src.write_text("WEBVTT\n\n00:00:00.300 --> 00:00:02.000\nhello there\n\n"
                   "00:00:02.300 --> 00:00:04.000\nsecond line\n", encoding="utf-8")
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    result = engine.run({"job_id": "vtt", "operation": "dub",
                         "inputs": [{"kind": "subtitles", "path": str(src)}],
                         "options": {"provider": "tone",
                                     "languages": [{"tag": "en", "voice": "tone-en"}]},
                         "outputs_dir": str(tmp_path / "out")})
    assert result["status"] == "ok", result
    assert result["metrics"]["cues"]["value"] == 2


def test_the_cli_actually_runs_when_called_as_a_module():
    out = subprocess.run([sys.executable, "-m", "tts_engine.cli", "dub", "--help"],
                         cwd=ROOT, capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    assert "usage: tts_engine dub" in out.stdout


def test_every_measured_number_names_an_artefact_that_resolves():
    engine = contract.Engine(state_path="/tmp/never-written.json")
    documents = [engine.manifest(), engine.capabilities(live=False)]
    problems = contract.sample_ref_problems(engine.state.get(), documents)
    assert not problems, problems


def test_a_fabricated_sample_reference_does_not_resolve(tmp_path):
    stored = {"cost_samples": [{"operation": "dub", "format": "mp3", "wall": 100.0,
                                "at": "2026-12-26", "version": contract.VERSION}],
              "catalog": [{"id": "v1", "locale": "ar-EG"}], "catalog_at": "2026-12-26",
              "resources": {"ram_mb": 70.7, "ram_at": "2026-12-26"}}
    assert contract.resolve_sample_ref(stored, "state/cost_samples/dub/mp3") == ""
    assert "no rows" in contract.resolve_sample_ref(stored, "state/cost_samples/dub/ogg")
    assert "no artefact" in contract.resolve_sample_ref(
        stored, "file:measurements.json#made-up-artefact")
    assert "not shipped" in contract.resolve_sample_ref(stored, "file:nope.json#x")
    assert "must name a stored artefact" in contract.resolve_sample_ref(stored, None)
    assert contract.resolve_sample_ref(stored, "state/resources/ram_mb") == ""
    assert "no measurement date" in contract.resolve_sample_ref(
        {"resources": {"ram_mb": 1.0}}, "state/resources/ram_mb")


def test_the_measurement_record_ships_and_covers_the_manifest():
    import json
    path = os.path.join(ROOT, "measurements.json")
    assert os.path.exists(path), "the record behind the measured numbers must ship"
    with open(path, encoding="utf-8") as fh:
        record = json.load(fh)
    assert record["artefacts"]
    for artefact_id, artefact in record["artefacts"].items():
        for key in ("recorded_at", "evidence", "how_to_reproduce", "values"):
            assert artefact.get(key), (artefact_id, key)
    manifest = contract.Engine(state_path="/tmp/never-written.json").manifest()
    refs = {env["sample_ref"] for env in _envelopes(manifest) if env["basis"] == "measured"}
    for ref in refs:
        name, _, artefact_id = ref[len("file:"):].partition("#")
        assert name == "measurements.json"
        # a reference names its record by its dotted path in the document, which
        # is what a resolver needs to find it unambiguously
        assert artefact_id.startswith("artefacts."), artefact_id
        assert artefact_id.split(".", 1)[1] in record["artefacts"], artefact_id


def test_no_bundled_path_fallback_for_ffmpeg(monkeypatch):
    from tts_engine import audio
    source = open(os.path.join(ROOT, "tts_engine", "audio.py"), encoding="utf-8").read()
    assert "/opt/" not in source, "a bundled-path fallback masks a missing binary"
    monkeypatch.setenv("PATH", "/nonexistent")
    monkeypatch.delenv("TTS_FFMPEG", raising=False)
    with pytest.raises(RuntimeError) as excinfo:
        audio.ffmpeg_bin()
    message = str(excinfo.value)
    assert "ffmpeg not found on PATH" in message and "TTS_FFMPEG" in message


def test_the_state_path_is_named_when_it_cannot_be_used(tmp_path, monkeypatch):
    from tts_engine.state import StateStore
    monkeypatch.delenv("ENGINE_STATE_DIR", raising=False)
    blocker = tmp_path / "afile"
    blocker.write_text("not a directory", encoding="utf-8")
    monkeypatch.setenv("INSTINCT_ENGINE_STATE", str(blocker / "state.json"))
    store = StateStore()
    assert "INSTINCT_ENGINE_STATE" in store.problem()
    engine = contract.Engine()
    result = engine.run({"job_id": "badstate", "operation": "dub",
                         "inputs": [{"kind": "subtitles", "path": str(tmp_path / "in.srt")}],
                         "options": {"provider": "tone"},
                         "outputs_dir": str(tmp_path / "out")})
    assert result["status"] == "failed"
    assert "INSTINCT_ENGINE_STATE" in result["errors"][0]["detail"]


def test_with_no_path_supplied_the_engine_refuses_and_creates_nothing(tmp_path, monkeypatch):
    from tts_engine.state import NO_PATH, StateStore, default_path
    monkeypatch.delenv("INSTINCT_ENGINE_STATE", raising=False)
    monkeypatch.delenv("ENGINE_STATE_DIR", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    assert default_path() == ""
    assert StateStore().problem() == NO_PATH
    engine = contract.Engine(state_path=None)
    src = tmp_path / "in.srt"
    src.write_text("1\n00:00:00,300 --> 00:00:02,000\nhello there\n", encoding="utf-8")
    result = engine.run({"job_id": "nostate", "operation": "dub",
                         "inputs": [{"kind": "subtitles", "path": str(src)}],
                         "options": {"provider": "tone",
                                     "languages": [{"tag": "en", "voice": "tone-en"}]},
                         "outputs_dir": str(tmp_path / "out")})
    assert result["status"] == "failed"
    assert "no state path supplied" in result["errors"][0]["detail"]
    assert "ENGINE_STATE_DIR" in result["errors"][0]["detail"]
    # nothing was created anywhere in the home directory
    assert os.listdir(str(tmp_path)) == ["in.srt"] or not any(
        name.startswith(".") for name in os.listdir(str(tmp_path)))


def test_the_cli_takes_an_explicit_state_dir(tmp_path, monkeypatch):
    monkeypatch.delenv("INSTINCT_ENGINE_STATE", raising=False)
    monkeypatch.delenv("ENGINE_STATE_DIR", raising=False)
    home = os.path.expanduser("~")
    hidden_before = os.path.exists(os.path.join(home, ".instinct"))
    refused = subprocess.run([sys.executable, "-m", "tts_engine.cli", "capabilities"],
                             cwd=ROOT, capture_output=True, text=True)
    assert refused.returncode != 0
    assert "no state path supplied" in refused.stderr
    # the refusal must not have created a directory in the user's home
    assert os.path.exists(os.path.join(home, ".instinct")) == hidden_before

    state_dir = tmp_path / "state"
    ok = subprocess.run([sys.executable, "-m", "tts_engine.cli", "capabilities",
                         "--state-dir", str(state_dir)],
                        cwd=ROOT, capture_output=True, text=True)
    assert ok.returncode == 0, ok.stderr
    assert json.loads(ok.stdout)["engine"] == "tts"
    # reading the capability answer writes nothing; it only reads the state file
    assert (not os.path.exists(str(state_dir))
            or sorted(os.listdir(str(state_dir))) == ["engine-state.json"])


def test_the_state_path_order_is_argument_then_neutral_then_build_environment(tmp_path, monkeypatch):
    from tts_engine.state import BUILD_ENV_VAR, STATE_VAR, StateStore
    monkeypatch.delenv(STATE_VAR, raising=False)
    monkeypatch.delenv(BUILD_ENV_VAR, raising=False)
    assert StateStore().path == ""
    monkeypatch.setenv(BUILD_ENV_VAR, str(tmp_path / "build.json"))
    assert StateStore().path == str(tmp_path / "build.json")
    assert StateStore().source == BUILD_ENV_VAR
    monkeypatch.setenv(STATE_VAR, str(tmp_path / "neutral.json"))
    assert StateStore().path == str(tmp_path / "neutral.json")
    assert StateStore().source == STATE_VAR
    assert StateStore(str(tmp_path / "explicit.json")).path == str(tmp_path / "explicit.json")
    # the refusal names the neutral variable, the one an app or a person should use
    monkeypatch.delenv(STATE_VAR, raising=False)
    monkeypatch.delenv(BUILD_ENV_VAR, raising=False)
    assert STATE_VAR in StateStore().problem()


def test_the_contract_version_is_the_string_in_force():
    """Contract 1.4 in the manifest, in the capability answer and in every run result.

    Literal rather than the constant, because a test that reads the constant passes
    whatever the constant says and the bump is the thing being checked. 1.4 moves
    forward and never back: a 1.4 package calling itself 1.3 would claim a shape it
    does not have - an identifier name, live_volatile, build, a closed free-text list.
    """
    engine = contract.Engine(state_path="/tmp/never-written.json")
    assert engine.manifest()["contract_version"] == "1.4"
    assert engine.capabilities(live=False)["contract_version"] == "1.4"
    assert contract.contract_version_pair("1.1") == (1, 1)
    assert contract.contract_version_pair("1.10") > contract.contract_version_pair("1.9")


def test_the_licence_has_an_id_and_a_path():
    licence = contract.Engine(state_path="/tmp/never-written.json").manifest()["licence"]
    assert licence["id"] == "proprietary"
    assert licence["path"] == "LICENSE"
    assert os.path.exists(os.path.join(ROOT, licence["path"]))
    assert licence["voices"][0]["commercial"] is False


def test_state_answers_where_the_store_is_and_settings_are_separate(tmp_path):
    state_path = str(tmp_path / "state.json")
    engine = contract.Engine(state_path=state_path)
    caps = engine.capabilities(live=False)
    assert caps["state"] == {"store": state_path, "key": "tts",
                             "files": {"state.json": os.path.abspath(state_path)}}
    assert "defaults" in caps["settings_state"]
    assert "defaults" not in caps["state"]


def test_a_state_directory_is_written_inside_and_nothing_else(tmp_path):
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    engine = contract.Engine(state_path=str(state_dir))
    caps = engine.capabilities(live=False)
    assert caps["state"]["store"] == os.path.join(str(state_dir), "engine-state.json")
    src = tmp_path / "in.srt"
    src.write_text("1\n00:00:00,300 --> 00:00:02,000\nhello there\n", encoding="utf-8")
    result = engine.run({"job_id": "sd", "operation": "dub",
                         "inputs": [{"kind": "subtitles", "path": str(src)}],
                         "options": {"provider": "tone",
                                     "languages": [{"tag": "en", "voice": "tone-en"}]},
                         "outputs_dir": str(tmp_path / "out")})
    assert result["status"] == "ok", result
    inside = sorted(os.listdir(str(state_dir)))
    # The engine writes its state file and, beside it, the lock file every
    # process takes around a read-modify-write. Nothing else may appear.
    assert inside == ["engine-state.json", "engine-state.json.lock"], inside
    files = engine.capabilities(live=False)["state"]["files"]
    assert isinstance(files, dict) and files
    for name, path in files.items():
        assert name == os.path.basename(path)
        assert os.path.commonpath([path, str(state_dir)]) == str(state_dir)


def test_every_cost_entry_has_the_contract_shape():
    caps = contract.Engine(state_path="/tmp/never-written.json").capabilities(live=False)
    assert caps["costs"], "the shipped record carries the measured cost"
    for entry in caps["costs"]:
        for key in ("operation", "format", "intent", "codecs", "cost", "expired",
                    "usable", "cost_state", "note", "tolerance", "samples"):
            assert key in entry, key
        cost = entry["cost"]
        assert cost["basis"] == "measured"
        assert set(cost["range"]) == {"low", "high"}
        assert cost["expires_at"] and cost["sample_ref"]


def test_every_null_in_the_documents_is_explained():
    engine = contract.Engine(state_path="/tmp/never-written.json")
    documents = {"manifest": engine.manifest(), "capabilities": engine.capabilities(live=False)}

    def walk(node, path):
        if isinstance(node, dict):
            if "value" in node and "basis" in node:
                return                      # envelope internals are allowed nulls
            for key, value in node.items():
                if key == "not_applicable":
                    continue
                yield from walk(value, f"{path}.{key}")
        elif isinstance(node, list):
            for item in node:
                yield from walk(item, f"{path}[]")
        elif node is None:
            yield path.lstrip(".")

    for name, document in documents.items():
        explained = document["not_applicable"]
        for path in walk(document, ""):
            # A null at the top level is a path with no dot in it, and the old
            # expression indexed a one-element split and raised instead of asserting.
            tail = path.split(".", 1)[1] if path.startswith(f"{name}.") else path
            # A null at the top level is a path with no dot in it: the second form
            # used to index a one-element split and raise instead of asserting.
            assert tail in explained or ("." in path and path.split(".", 1)[1] in explained), \
                (name, path)


def test_a_damaged_output_comes_back_as_a_result_not_an_exception(tmp_path, monkeypatch):
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    src = tmp_path / "in.srt"
    src.write_text("1\n00:00:00,300 --> 00:00:02,000\nhello there\n", encoding="utf-8")

    def broken(_dir):
        raise RuntimeError("ffmpeg failed (1): invalid data found")

    monkeypatch.setattr(contract, "verify_dir", broken)
    result = engine.run({"job_id": "damaged", "operation": "dub",
                         "inputs": [{"kind": "subtitles", "path": str(src)}],
                         "options": {"provider": "tone",
                                     "languages": [{"tag": "en", "voice": "tone-en"}]},
                         "outputs_dir": str(tmp_path / "out")})
    assert result["status"] == "failed"
    assert any("could not be verified" in e["detail"] for e in result["errors"]), result["errors"]
    assert result["contract_version"] == "1.4"


def test_the_run_result_carries_version_not_applicable_and_routing(tmp_path):
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    src = tmp_path / "in.srt"
    src.write_text("1\n00:00:00,300 --> 00:00:02,000\nhello there\n", encoding="utf-8")
    result = engine.run({"job_id": "shape", "operation": "dub",
                         "inputs": [{"kind": "subtitles", "path": str(src)}],
                         "options": {"provider": "tone",
                                     "languages": [{"tag": "en", "voice": "tone-en"}]},
                         "outputs_dir": str(tmp_path / "out")})
    assert result["contract_version"] == "1.4"
    assert result["not_applicable"] == contract.not_applicable()
    routing = result["routing"]
    assert routing["engine"] == "tts" and routing["provider"] == "tone"
    assert routing["languages"] == ["en"]
    assert routing["cost_state"] in ("current", "unknown")
    for output in result["outputs"]:
        assert isinstance(output["size_bytes"], int)
        assert isinstance(output["readback"], str) and output["readback"]


def test_the_shipped_manifest_equals_what_the_code_generates_from_a_cold_state(tmp_path):
    """R11: the app reads the file, so a first run must get the code's answer.

    Every field but `build_identity`, which names the machine and so differs on any box whose
    ffmpeg is not the one that packed the archive - a distro build, a static build, the Windows
    binary the app ships. Comparing it here would make this test red for a CORRECT manifest on
    almost every reader's machine, and a red whose normal case is "you have a different ffmpeg"
    teaches people to ignore the one red that matters. The block is held by its own test,
    test_the_machine_identity_is_the_bytes_not_the_tree and the shape test beside it.
    """
    import json
    with open(os.path.join(ROOT, "manifest.json"), encoding="utf-8") as fh:
        shipped = json.load(fh)
    cold = str(tmp_path / "cold" / "state.json")
    generated = contract.Engine(state_path=cold).build_manifest()
    differing = [k for k in shipped if k != "build_identity" and shipped[k] != generated.get(k)]
    assert not differing, differing
    assert generated["build_identity"] == contract.machine_identity(), "the block is not the code's answer"
    assert not os.path.exists(cold), "generating the manifest must not write state"
