"""Contract v1.1 rulings that touch this engine, items 1 to 5.

1. `inputs` is one list of {kind, path}.
2. A malformed `inputs` is a failed job with a named code, never an exception.
3. `live` means this answer was probed now, not read from stored state.
4. `state.files` is a mapping from name to path.
5. `manifest.json` is shipped.
"""
import json
import os

import pytest

from tts_engine import contract
from tts_engine.models import Voice
from tts_engine.providers.base import TTSProvider
from tts_engine.providers.tone import ToneProvider

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRT = "1\n00:00:00,300 --> 00:00:02,000\nhello there\n"


def engine(tmp_path):
    return contract.Engine(state_path=str(tmp_path / "state" / "engine-state.json"))


def job_for(src, inputs, **options):
    options.setdefault("provider", "tone")
    options.setdefault("languages", [{"tag": "en", "voice": "tone-en"}])
    return {"job_id": "v11", "operation": "dub", "inputs": inputs,
            "options": options, "outputs_dir": str(src.parent / "out")}


def write_srt(tmp_path):
    src = tmp_path / "in.srt"
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_text(SRT, encoding="utf-8")
    return src


def test_inputs_is_a_list_of_kind_and_path(tmp_path):
    src = write_srt(tmp_path)
    result = engine(tmp_path).run(job_for(src, [{"kind": "subtitles", "path": str(src)}]))
    assert result["status"] == "ok", result["errors"]
    assert result["outputs"], "no files came back"


@pytest.mark.parametrize("inputs,code", [
    ("/tmp/in.srt", "inputs_malformed"),                      # a bare string
    ([{"kind": "subtitles"}], "inputs_malformed"),            # no path
    ([{"path": "/tmp/in.srt"}], "inputs_malformed"),          # no kind
    (["/tmp/in.srt"], "inputs_malformed"),                    # not an object
    ({"subtitles": "/tmp/in.srt"}, "inputs_malformed"),       # the pre-1.1 mapping
    ({"subtitles": ""}, "inputs_malformed"),                  # mapping, no usable path
    ({"page": "/tmp/in.pdf"}, "inputs_malformed"),            # mapping, wrong key
    (None, "inputs_malformed"),                               # nothing at all
    ([{"kind": "pdf", "path": "/tmp/in.pdf"}], "input_missing"),  # a kind it cannot read
    ([], "input_missing"),
])
def test_a_malformed_inputs_is_a_failed_job_with_a_named_code(tmp_path, inputs, code):
    src = write_srt(tmp_path)
    result = engine(tmp_path).run(job_for(src, inputs))
    assert result["status"] == "failed"
    assert result["errors"][0]["code"] == code, result["errors"]
    assert result["outputs"] == []
    assert "Traceback" not in json.dumps(result)


def test_the_pre_1_1_mapping_is_refused_by_name(tmp_path):
    """One shape, not two: a mapping is a named failure, not a tolerated input."""
    src = write_srt(tmp_path)
    result = engine(tmp_path).run(job_for(src, {"subtitles": str(src)}))
    assert result["status"] == "failed"
    assert result["errors"][0]["code"] == "inputs_malformed", result["errors"]
    assert "mapping" in result["errors"][0]["detail"]
    assert "list of {kind, path}" in result["errors"][0]["detail"]
    assert result["outputs"] == []
    assert not os.path.exists(tmp_path / "out" / "dub.mp3")


@pytest.mark.parametrize("options", [
    "not an object",
    {"languages": "ar"},
    {"languages": ["ar"]},
    {"languages": [{"tag": "en"}], "provider": "tone", "max_parallel": "four"},
])
def test_malformed_options_are_a_failed_job_too(tmp_path, options):
    src = write_srt(tmp_path)
    job = {"job_id": "bad", "operation": "dub",
           "inputs": [{"kind": "subtitles", "path": str(src)}],
           "options": options, "outputs_dir": str(tmp_path / "out")}
    result = engine(tmp_path).run(job)
    assert result["status"] == "failed", result
    assert result["errors"][0]["code"] in ("options_malformed", "job_malformed"), result["errors"]


def test_a_job_that_is_not_an_object_is_a_failed_job():
    result = contract.Engine(state_path="/tmp/never-written.json").run("not a job")
    assert result["status"] == "failed"
    assert result["errors"][0]["code"] == "job_malformed"


def test_state_files_is_a_mapping_from_name_to_path(tmp_path):
    state_path = tmp_path / "state" / "engine-state.json"
    caps = contract.Engine(state_path=str(state_path)).capabilities(live=False)
    files = caps["state"]["files"]
    assert isinstance(files, dict), files
    assert files == {"engine-state.json": os.path.abspath(str(state_path))}
    for name, path in files.items():
        assert os.path.basename(path) == name
        assert os.path.isabs(path)


def test_state_files_names_the_store_before_it_is_written(tmp_path):
    # the store's own absolute path, so the expectation is the same shape on any
    # platform: /tmp/... is not a Windows path and abspath rewrites it there
    never = str(tmp_path / "never-written.json")
    caps = contract.Engine(state_path=never).capabilities(live=False)
    assert caps["state"]["files"] == {"never-written.json": os.path.abspath(never)}


def test_state_files_is_empty_when_no_store_is_named():
    eng = contract.Engine(state_path="/tmp/never-written.json")
    eng.state.path = None
    assert eng.capabilities(live=False)["state"]["files"] == {}


class _Counting(ToneProvider):
    """A provider that says whether it was asked for the catalogue."""

    def __init__(self):
        super().__init__()
        self.asked = 0

    async def list_voices(self):
        self.asked += 1
        return [Voice("tone-en", "en-US", "Male", "Tone", self.name)]


def test_after_a_successful_run_the_declared_state_files_exist(tmp_path):
    """A declared file is a promise: the engine must have written it.

    The gate checks exactly this, and it fails when a run declares a state file
    and writes nothing, which is what happens when the job itself is refused.
    """
    src = write_srt(tmp_path)
    eng = engine(tmp_path)
    result = eng.run(job_for(src, [{"kind": "subtitles", "path": str(src)}]))
    assert result["status"] == "ok", result["errors"]
    files = eng.capabilities(live=False)["state"]["files"]
    assert files, "a run wrote state but declares no files"
    for name, path in files.items():
        assert os.path.exists(path), f"declared {name} but nothing was written at {path}"
        assert os.path.basename(path) == name


def test_live_means_probed_now_not_read_from_state(tmp_path):
    provider = _Counting()
    eng = contract.Engine(state_path=str(tmp_path / "state" / "engine-state.json"),
                          provider_name="tone")
    stored = eng.capabilities(live=False, provider=provider)
    assert stored["live"] is False
    assert provider.asked == 0, "live=False went to the provider"
    probed = eng.capabilities(live=True, provider=provider)
    assert probed["live"] is True
    assert provider.asked == 1, "live=True did not ask the provider"
    # The probe fills `voices` for the proven languages and the catalogue field; it
    # does not add rows to `languages`, which is the proven set in both modes.
    assert [v["id"] for v in probed["voice_catalogue"][0]["voices"]] == ["tone-en"]
    assert [row["tag"] for row in probed["languages"]] == \
        [row["tag"] for row in stored["languages"]]


def test_the_manifest_is_shipped_and_reads_from_the_package():
    path = os.path.join(ROOT, "manifest.json")
    assert os.path.exists(path)
    with open(path, encoding="utf-8") as fh:
        shipped = json.load(fh)
    assert shipped["id"] == "tts"
    assert shipped["contract_version"] == "1.5"
    assert shipped["operations"] and shipped["licence"]["id"] == "proprietary"


def test_the_retired_display_name_is_not_in_anything_a_person_is_shown():
    """Contract 1.4 retires the engine display name, so nobody may be shown it.

    The CLI description was the last place it survived: a person running --help saw a
    product name where the contract says a description of the work belongs. Asked of
    the running program rather than of a source file, because the output is what a
    person reads, and of every shipped document, because the next place it appears
    will not be the place it was found.

    The phrase does appear in `tools/mutation_check.py` and in
    `records/mutation-table.json`, as the replacement text of the mutation that
    proves this test and as the record of that mutation. Those are the instrument,
    not output: the mutation's whole job is to put the phrase back, so a scan that
    forbade it there would forbid the check itself.
    """
    import os
    import subprocess
    import sys

    retired = "Voices and subtitle " + "synchronisation"
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    shown = subprocess.run([sys.executable, "-m", "tts_engine.cli", "--help"],
                           cwd=root, capture_output=True, text=True)
    assert shown.returncode == 0, shown.stderr
    assert "usage:" in shown.stdout
    assert retired not in shown.stdout, "the CLI still shows the retired display name"
    found = []
    for base, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in {"__pycache__", ".pytest_cache", ".git", "out"}]
        for name in files:
            if not name.endswith(".md"):
                continue
            path = os.path.join(base, name)
            with open(path, encoding="utf-8", errors="replace") as fh:
                if retired in fh.read():
                    found.append(os.path.relpath(path, root))
    assert not found, found


def test_a_shipped_record_carries_no_run_time(tmp_path):
    """Contract 1.4 section 5: a run time is the instrument's clock, not provenance.

    A top-level `generated_at` in a shipped record makes the record irreproducible
    for no gain, so it is printed to the console and not shipped. A timestamp that
    says when a number was measured is provenance, the contract asks for it in a
    cost envelope, and it stays.
    """
    import json as _json
    import os

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "measurements.json"), encoding="utf-8") as fh:
        record = _json.load(fh)
    assert "generated_at" not in record, "the shipped record carries a run time"
    assert record["provenance"]["measured_on"], "provenance must still say when it was measured"
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    fresh = engine.measurements_record(engine.build_manifest())
    assert "generated_at" not in fresh, "the code still stamps a run time into the record"
