"""The r3 round: one test per finding, named for what it would have caught."""
import asyncio
import importlib
import re
import json
import os
import shutil
import stat
import subprocess
import sys
import threading
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tts_engine import audio, contract, state, subtitles  # noqa: E402
from tts_engine.providers.tone import ToneProvider  # noqa: E402

dub = importlib.import_module("tts_engine.dub")

SRT = "1\n00:00:00,300 --> 00:00:02,000\nhello there\n2\n00:00:02,200 --> 00:00:04,000\nsecond line\n"
# 68 characters: at the fastest rate this engine speaks (24/s) that is 2.8 s, so a
# 3 s picture can hold it and the run must not refuse it up front.
FITS = ("1\n00:00:00,300 --> 00:00:02,800\nthe quick brown fox jumps over the lazy dog "
        "while the engine waits for the provider\n")
# 130 characters: at the fastest rate that is 5.4 s, so a 3 s picture cannot hold it.
TOO_LONG = ("1\n00:00:00,300 --> 00:00:02,800\n" + "the quick brown fox jumps over the "
            "lazy dog while the engine waits for the provider to answer with the rest "
            "of this sentence and then some more words\n")


def _srt(tmp_path, text=SRT, name="in.srt"):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return str(path)


def _job(src, out, **options):
    job = {"job_id": "r3", "operation": "dub",
           "inputs": [{"kind": "subtitles", "path": src}],
           "options": {"provider": "tone", "languages": [{"tag": "en", "voice": "tone-en"}]},
           "outputs_dir": str(out)}
    job["options"].update(options)
    return job


def _video(tmp_path, seconds=4.0, name="v.mp4"):
    path = tmp_path / name
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi",
                    "-i", f"color=c=navy:s=320x240:r=15:d={seconds}",
                    "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
                    "-shortest", "-c:v", "libx264", "-c:a", "aac", str(path)], check=True)
    return str(path)


class Counting(ToneProvider):
    def __init__(self):
        super().__init__()
        self.calls = 0

    async def synthesize(self, text, voice, out_path):
        self.calls += 1
        return await super().synthesize(text, voice, out_path)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is needed to make a video")
def test_a_picture_too_short_for_the_text_refuses_before_synthesis(tmp_path):
    video = _video(tmp_path, 3.0)
    src = _srt(tmp_path, TOO_LONG)
    provider = Counting()
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    original = engine._provider
    engine._provider = lambda name=None: provider
    try:
        job = _job(src, tmp_path / "out")
        job["inputs"].append({"kind": "video", "path": video})
        result = engine.run(job)
    finally:
        engine._provider = original
    assert result["status"] == "failed"
    assert result["errors"][0]["code"] == "video_too_short", result["errors"]
    detail = result["errors"][0]["detail"]
    assert "estimate" in detail and "3.0 s" in detail
    assert provider.calls == 0, f"{provider.calls} cue(s) were synthesized before the refusal"
    assert not os.path.exists(os.path.join(str(tmp_path / "out"), "dub.wav"))


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is needed to make a video")
def test_padding_the_picture_is_opt_in_and_the_result_says_so(tmp_path):
    video = _video(tmp_path, 3.0)
    src = _srt(tmp_path, FITS)
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    job = _job(src, tmp_path / "out", pad_video=True)
    job["inputs"].append({"kind": "video", "path": video})
    result = engine.run(job)
    assert result["status"] == "ok", result["errors"]
    videos = [o for o in result["outputs"] if o["kind"] == "video"]
    assert videos and videos[0]["verified"], videos
    assert any("padded" in w for w in result["warnings"]), (result["warnings"], result["errors"])
    assert audio.probe_duration_ms(videos[0]["path"]) > 3000


def test_a_run_caught_late_has_its_own_code(tmp_path):
    """The estimate said it fit and it did not: that is a different word for a user."""
    video = _video(tmp_path, 3.0)
    src = _srt(tmp_path, FITS)
    job = _job(src, tmp_path / "out")
    job["inputs"].append({"kind": "video", "path": video})
    result = contract.Engine(state_path=str(tmp_path / "state.json")).run(job)
    assert result["status"] == "failed"
    assert result["errors"][0]["code"] == "video_shorter_than_dub", result["errors"]


def test_an_estimate_that_looks_too_big_does_not_refuse_a_picture_that_fits(tmp_path):
    """The estimate counts the text that will be spoken, not the markup around it."""
    text = ("1\n00:00:00,300 --> 00:00:02,800\n"
            "<i>hi</i> [a sound description that is never spoken] " + "yes " * 20 + "\n")
    cues, _warnings = subtitles.sanitize_cues(subtitles.parse_subtitles(text))
    spoken = "".join(c.text for c in cues)
    assert len(spoken.split()) <= 22, spoken
    # the same text at the fastest rate is well inside a 4 s picture
    assert len("".join(spoken.split())) * 1000.0 / dub.MAX_CPS < 4000


def test_one_starting_event_per_run(tmp_path):
    src = _srt(tmp_path)
    events = []
    contract.Engine(state_path=str(tmp_path / "state.json")).run(
        _job(src, tmp_path / "out"), progress=events.append)
    stages = [e["stage"] for e in events]
    assert stages.count("starting") == 1, stages


def test_the_disk_cost_is_published_as_a_basis_with_its_conditions(tmp_path):
    manifest = contract.Engine(state_path=str(tmp_path / "s.json")).build_manifest()
    disk = manifest["resources"]["disk"]
    for key in ("published_mb_per_minute", "clips_kb_per_cue", "with_clips_mb_per_minute"):
        entry = disk[key]
        assert entry["basis"] in ("measured", "derived"), (key, entry["basis"])
        assert entry["value"] > 0
        assert entry["tolerance"] > 0
        assert entry["condition"], key
    assert disk["clips_kb_per_cue"]["unit"] == "KB per cue"
    assert "cues per minute" in disk["with_clips_mb_per_minute"]["condition"]


def test_every_output_declares_one_primary_per_slot(tmp_path):
    src = _srt(tmp_path)
    result = contract.Engine(state_path=str(tmp_path / "state.json")).run(
        _job(src, tmp_path / "out"))
    assert result["status"] == "ok", result["errors"]
    primaries = {}
    for output in result["outputs"]:
        assert isinstance(output.get("primary"), bool), output
        assert output["kind"] in ("text", "structured", "audio", "video", "subtitles", "image")
        slot = (output["kind"], output["language"])
        if output["primary"]:
            assert slot not in primaries, f"two primaries in {slot}"
            primaries[slot] = output["format"]
    paths = {o["path"] for o in result["outputs"]}
    for output in result["outputs"]:
        if not output["primary"]:
            slot = (output["kind"], output["language"])
            assert output["format"] != primaries[slot], (
                f"{output['path']} repeats the primary's format in {slot}")
            # contract 1.3: an alternate names its slot's primary path, and that
            # path is one of this run's outputs
            assert output["alternate_of"] in paths, output.get("alternate_of")


def test_an_unreadable_state_file_is_reported_and_never_moved(tmp_path):
    src = _srt(tmp_path)
    state_path = tmp_path / "state.json"
    state_path.write_text('{"schema": 1, "engines": {"tts": {"costs": []}}}', encoding="utf-8")
    original = state_path.read_bytes()
    os.chmod(state_path, 0)
    try:
        result = contract.Engine(state_path=str(state_path)).run(_job(src, tmp_path / "out"))
    finally:
        os.chmod(state_path, stat.S_IRUSR | stat.S_IWUSR)
    assert result["status"] == "ok", result["errors"]
    assert any("state_unreadable" in w for w in result["warnings"]), result["warnings"]
    assert state_path.read_bytes() == original, "a file that could not be read was changed"
    assert not [n for n in os.listdir(str(tmp_path)) if ".corrupt-" in n], \
        "an unreadable file was quarantined as if it were corrupt"


def test_a_busy_state_store_does_not_take_the_delivery_with_it(tmp_path, monkeypatch):
    src = _srt(tmp_path)
    state_path = str(tmp_path / "state.json")
    state.StateStore(state_path).update({"seed": 1})
    monkeypatch.setattr(state, "LOCK_TIMEOUT_S", 0.2)
    holder = open(state_path + ".lock", "a+b")
    import fcntl
    fcntl.flock(holder.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        result = contract.Engine(state_path=state_path).run(_job(src, tmp_path / "out"))
    finally:
        fcntl.flock(holder.fileno(), fcntl.LOCK_UN)
        holder.close()
    assert result["status"] == "ok", result["errors"]
    assert any("state_lock_timeout" in w for w in result["warnings"]), result["warnings"]
    published = [os.path.join(base, name) for base, _d, files in os.walk(str(tmp_path / "out"))
                 for name in files if name.endswith(".wav")]
    assert published, "a busy state store took the delivery with it"


def test_a_lock_whose_holder_is_gone_is_taken(tmp_path):
    src = _srt(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    (out / dub.LOCK_NAME).write_text(f"{dead.pid} {int(time.time())}\n", encoding="utf-8")
    report = asyncio.run(dub.dub_file(src, dub.DubOptions(
        voice="tone-en", out_dir=str(out), provider="tone"), ToneProvider()))
    assert report["totals"]["spoken"] == 2
    assert not (out / dub.LOCK_NAME).exists()


def test_a_sound_description_is_never_spoken(tmp_path):
    text = ("1\n00:00:00,300 --> 00:00:01,500\n[موسيقى]\n\n"
            "2\n00:00:01,600 --> 00:00:03,000\n[تصفيق] أهلا بكم\n")
    cues, warnings = subtitles.sanitize_cues(subtitles.parse_subtitles(text))
    assert [c.text for c in cues] == ["أهلا بكم"]
    assert any("sound description" in w for w in warnings), warnings


def test_every_emitted_error_code_is_documented():
    """A code the app cannot find in the contract is a code it cannot branch on."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    emitted = set()
    for name in ("tts_engine/contract.py", "tts_engine/dub.py"):
        text = open(os.path.join(root, name), encoding="utf-8").read()
        emitted.update(re.findall(r'error\(\s*"([a-z_]+)"', text))
        emitted.update(re.findall(r'code = \("([a-z_]+)"', text))
    contract_text = open(os.path.join(root, "CONTRACT.md"), encoding="utf-8").read()
    documented = set(re.findall(r"`([a-z_]+)`", contract_text))
    missing = sorted(code for code in emitted if code not in documented)
    assert not missing, f"codes the code emits and the contract does not list: {missing}"
    assert "mux" in emitted and "mux" in documented
    assert "video_too_short" in emitted and "video_shorter_than_dub" in emitted
