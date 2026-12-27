"""The r2 review round: one test per defect the external read found.

Each test names the defect it would have caught. Where a number matters it is
measured in the test rather than asserted from a constant.
"""
import asyncio
import json
import os
import shutil
import subprocess
import sys
import threading
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import importlib

from tts_engine import contract, state, subtitles

dub = importlib.import_module("tts_engine.dub")
api = importlib.import_module("tts_engine.api")
from tts_engine.providers import tone as tone_module
from tts_engine.providers.base import Cancelled, ProviderError, TTSProvider
from tts_engine.providers.tone import ToneProvider
from tts_engine.targets import Target

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRT = "1\n00:00:00,300 --> 00:00:02,000\nhello there\n2\n00:00:02,200 --> 00:00:04,000\nsecond line\n"


def _srt(tmp_path, name="in.srt", text=SRT):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return str(path)


def _opts(out_dir, **kwargs):
    base = dict(voice="tone-en", out_dir=str(out_dir), provider="tone", max_parallel=2)
    base.update(kwargs)
    return dub.DubOptions(**base)


def _no_staging(out_dir):
    assert not os.path.exists(os.path.join(str(out_dir), dub.STAGING_DIR)), \
        f"staging directory left behind in {out_dir}"
    assert not os.path.exists(os.path.join(str(out_dir), dub.LOCK_NAME)), \
        f"lock file left behind in {out_dir}"


class CountingProvider(ToneProvider):
    """Counts what the run actually asks for, and how many are in flight."""

    def __init__(self, delay_s: float = 0.0, fail_after: int = None):
        super().__init__()
        self.delay_s = delay_s
        self.fail_after = fail_after
        self.started = 0
        self.in_flight = 0
        self.max_in_flight = 0
        self.lock = threading.Lock()

    async def synthesize(self, text, voice, out_path):
        with self.lock:
            self.started += 1
            self.in_flight += 1
            self.max_in_flight = max(self.max_in_flight, self.in_flight)
            number = self.started
        try:
            if self.delay_s:
                await asyncio.sleep(self.delay_s)
            if self.fail_after is not None and number > self.fail_after:
                raise ProviderError("refused on purpose")
            return await super().synthesize(text, voice, out_path)
        finally:
            with self.lock:
                self.in_flight -= 1


# 1. Two runs at once used to overwrite each other's outputs.
def test_two_identical_runs_produce_two_complete_identical_sets(tmp_path):
    src = _srt(tmp_path)
    first = tmp_path / "out-a"
    second = tmp_path / "out-b"

    async def both():
        provider_a, provider_b = ToneProvider(), ToneProvider()
        return await asyncio.gather(
            dub.dub_file(src, _opts(first), provider_a),
            dub.dub_file(src, _opts(second), provider_b))

    report_a, report_b = asyncio.run(both())
    for report, out in ((report_a, first), (report_b, second)):
        for key in ("wav", "mp3", "srt", "words_vtt", "report_json"):
            path = os.path.join(str(out), report["files"][key])
            assert os.path.exists(path) and os.path.getsize(path) > 0, (out, key)
        _no_staging(out)

    assert report_a["run_id"] != report_b["run_id"]
    # Identical inputs: the audio and subtitles are byte-for-byte the same, and
    # each run wrote its own files rather than one run's work landing twice.
    for key in ("wav", "mp3", "srt", "words_vtt"):
        path_a = os.path.join(str(first), report_a["files"][key])
        path_b = os.path.join(str(second), report_b["files"][key])
        assert os.path.abspath(path_a) != os.path.abspath(path_b)
        with open(path_a, "rb") as fh:
            bytes_a = fh.read()
        with open(path_b, "rb") as fh:
            bytes_b = fh.read()
        assert bytes_a == bytes_b, f"{key} differs between two identical runs"


def test_a_second_run_on_a_locked_directory_fails_fast_with_a_name(tmp_path):
    src = _srt(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    lock = out / dub.LOCK_NAME
    # a live holder: this process, so the lock is not treated as stale
    lock.write_text(f"{os.getpid()} {int(time.time())}\n", encoding="utf-8")

    started = time.monotonic()
    with pytest.raises(dub.OutputBusy) as caught:
        asyncio.run(dub.dub_file(src, _opts(out), ToneProvider()))
    elapsed = time.monotonic() - started
    assert elapsed < 2.0, f"the refusal took {elapsed:.2f} s instead of failing fast"
    assert str(out) in str(caught.value)
    assert not os.path.exists(os.path.join(str(out), "dub.wav"))
    lock.unlink()

    result = contract.Engine(state_path=str(tmp_path / "state.json")).run({
        "job_id": "busy", "operation": "dub",
        "inputs": [{"kind": "subtitles", "path": src}],
        "options": {"provider": "tone", "languages": [{"tag": "en", "voice": "tone-en"}]},
        "outputs_dir": str(out)})
    assert result["status"] == "ok", result


# 2. Edge synthesis had no effective timeout: only list_voices was bounded.
def test_edge_synthesis_is_bounded_by_its_timeout_and_leaves_no_partial(tmp_path):
    from tts_engine.providers.edge import EdgeProvider

    class Hanging(EdgeProvider):
        async def _stream(self, text, voice, out_path):
            with open(out_path, "wb") as fh:
                fh.write(b"half a clip")
            await asyncio.sleep(30)

    target = tmp_path / "cue.mp3"
    provider = Hanging(timeout_s=0.2)
    started = time.monotonic()
    with pytest.raises(ProviderError) as caught:
        asyncio.run(provider.synthesize("hello there", "en-US-AriaNeural", str(target)))
    elapsed = time.monotonic() - started
    assert elapsed < 5.0, f"the timeout took {elapsed:.1f} s to fire"
    assert "0.2 s" in str(caught.value)
    assert not target.exists(), "a timed-out attempt left its partial file behind"


# 3. Cancellation returned while workers were still synthesizing.
def test_cancellation_returns_only_after_every_worker_has_stopped(tmp_path):
    src = _srt(tmp_path, text="\n\n".join(
        f"{i}\n00:00:{i:02d},000 --> 00:00:{i + 1:02d},000\nline number {i}" for i in range(1, 9)))
    provider = CountingProvider(delay_s=0.05)
    stop = {"after": 3}

    def cancel():
        return provider.started >= stop["after"]

    with pytest.raises(dub.RunCancelled):
        asyncio.run(dub.dub_file(src, _opts(tmp_path / "out"), provider, cancel=cancel))
    # in_flight == 0 at return is the join: every worker has stopped, so no cue can start
    # afterwards. A sleep here would only have proved that nothing started within the sleep,
    # which is the false green on exactly the machine where a straggler is most likely.
    assert provider.in_flight == 0, f"{provider.in_flight} worker(s) still running at return"
    assert provider.started <= len(range(1, 9)), provider.started
    assert provider.started >= stop["after"], provider.started


# 4. Preflight ignored TTS_FFMPEG/TTS_FFPROBE and never checked the version.
def _fake_tool(tmp_path, name, body):
    """A stand-in binary the engine can actually execute on this platform.

    A `#!/bin/sh` script is not runnable on Windows, which is why the suite failed
    there with "did not answer -version": the fake was never a program. A .cmd on
    Windows and a shell script elsewhere are both programs.
    """
    if os.name == "nt":
        path = tmp_path / f"{name}.cmd"
        path.write_text("@echo off\n" + body, encoding="utf-8")
    else:
        path = tmp_path / name
        path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
        path.chmod(0o755)
    return path


def test_preflight_honours_the_env_override_and_refuses_an_old_binary(tmp_path, monkeypatch):
    fake = _fake_tool(tmp_path, "ffmpeg", "echo 'ffmpeg version 1.0-fake'\n")
    monkeypatch.setenv("TTS_FFMPEG", str(fake))
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    problems = engine.check_binaries()
    assert any("ffmpeg" in p and "1.0" in p and "older" in p for p in problems), problems
    assert not any("was not found" in p for p in problems), \
        f"the override was ignored and PATH was searched instead: {problems}"

    modern = _fake_tool(tmp_path, "ffmpeg-new", "echo 'ffmpeg version 7.1.1-static'\n")
    monkeypatch.setenv("TTS_FFMPEG", str(modern))
    monkeypatch.setenv("TTS_FFPROBE", str(modern))
    assert engine.check_binaries() == []

    silent = _fake_tool(tmp_path, "ffmpeg-mute", "exit 1\n")
    monkeypatch.setenv("TTS_FFMPEG", str(silent))
    problems = engine.check_binaries()
    assert any("did not answer -version" in p for p in problems), problems


# 5. Provider failures escaped as exceptions instead of structured results.
def test_a_provider_that_fails_is_a_result_not_an_exception(tmp_path):
    class Broken(ToneProvider):
        async def list_voices(self):
            raise RuntimeError("the catalogue endpoint is down")

    src = _srt(tmp_path)
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    job = {"job_id": "broken", "operation": "dub",
           "inputs": [{"kind": "subtitles", "path": src}],
           "options": {"provider": "tone", "languages": [{"tag": "en", "voice": "tone-en"}]},
           "outputs_dir": str(tmp_path / "out")}
    original = engine._provider
    engine._provider = lambda name=None: Broken()
    try:
        result = engine.run(job)
    finally:
        engine._provider = original
    assert result["status"] == "failed"
    assert result["errors"][0]["code"] in ("catalogue_unavailable", "provider_unavailable")
    assert "catalogue" in result["errors"][0]["detail"].lower()


def test_a_provider_that_fails_mid_run_fails_the_cue_and_publishes_nothing(tmp_path):
    src = _srt(tmp_path)
    out = tmp_path / "out"
    provider = CountingProvider(fail_after=0)
    with pytest.raises((RuntimeError, ValueError)):
        asyncio.run(dub.dub_file(src, _opts(out), provider))
    assert not os.path.exists(os.path.join(str(out), "dub.wav"))
    _no_staging(out)


# 6. The progress and cancellation contract was documented but not implemented.
def test_progress_events_follow_the_documented_shape(tmp_path):
    src = _srt(tmp_path, text="\n\n".join(
        f"{i}\n00:00:{i:02d},000 --> 00:00:{i + 1:02d},000\nline number {i}" for i in range(1, 6)))
    events = []
    result = contract.Engine(state_path=str(tmp_path / "state.json")).run(
        {"job_id": "progress-1", "operation": "dub",
         "inputs": [{"kind": "subtitles", "path": src}],
         "options": {"provider": "tone", "languages": [{"tag": "en", "voice": "tone-en"}]},
         "outputs_dir": str(tmp_path / "out")},
        progress=events.append)
    assert result["status"] == "ok", result
    assert events, "a run produced no progress events"
    keys = {"job_id", "stage", "done", "total", "fraction", "detail"}
    for event in events:
        assert set(event) == keys, event
        assert event["job_id"].startswith("progress-1")
        assert 0.0 <= event["fraction"] <= 1.0
        assert 0 <= event["done"] <= event["total"]
        assert isinstance(event["stage"], str) and event["stage"]
    stages = [e["stage"] for e in events]
    assert "synthesizing" in stages and stages[-1] == "done"
    # the documented stage names, in the order the run goes through them
    documented = list(dub.PROGRESS_STAGES)
    assert set(stages) <= set(documented), sorted(set(stages) - set(documented))
    # fraction never goes backwards within one language's run
    by_stage = {}
    for event in events:
        previous = by_stage.get(event["stage"])
        if previous is not None:
            assert event["fraction"] >= previous, (event["stage"], previous, event["fraction"])
        by_stage[event["stage"]] = event["fraction"]
    first_seen = []
    for stage in stages:
        if stage not in first_seen:
            first_seen.append(stage)
    assert first_seen == sorted(first_seen, key=documented.index), first_seen
    # an audio job carries no picture, so it is the whole list but `muxing`. The
    # stage only a video reaches is proved by the video test below, not here.
    assert first_seen == [s for s in documented if s != "muxing"], first_seen


def test_cancelling_through_the_contract_returns_partial_outputs_and_a_code(tmp_path):
    src = _srt(tmp_path, text="\n\n".join(
        f"{i}\n00:00:{i:02d},000 --> 00:00:{i + 1:02d},000\nline number {i}" for i in range(1, 6)))
    provider = CountingProvider(delay_s=0.02)
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    original = engine._provider
    engine._provider = lambda name=None: provider
    try:
        result = engine.run(
            {"job_id": "cancel-1", "operation": "dub",
             "inputs": [{"kind": "subtitles", "path": src}],
             "options": {"provider": "tone", "languages": [{"tag": "en", "voice": "tone-en"}]},
             "outputs_dir": str(tmp_path / "out")},
            cancel=lambda: provider.started >= 2)
    finally:
        engine._provider = original
    assert result["status"] == "cancelled"
    assert result["errors"][0]["code"] == "cancelled"
    assert provider.in_flight == 0


def test_an_unknown_stage_is_refused_by_name():
    """A stage that is not in PROGRESS_STAGES is a typo, not a new stage."""
    seen = []
    with pytest.raises(ValueError) as caught:
        dub._emit(seen.append, "job", "muxxing", 0, 1, "typo")
    assert "muxxing" in str(caught.value) and "muxing" in str(caught.value)
    assert seen == [], "an event was emitted for a stage the list does not name"
    # and with no sink at all, which is how a typo would otherwise reach a run unseen
    with pytest.raises(ValueError):
        dub._emit(None, "job", "muxxing", 0, 1, "typo")
    with pytest.raises(ValueError):
        api._emit(None, "job", "synthesising", 0, 1, "typo")
    # every name the list holds is accepted, and the constants are that list
    assert (dub.STAGE_STARTING, dub.STAGE_MUXING, dub.STAGE_DONE) == (
        "starting", "muxing", "done")


# 7. Outputs were written straight to their final paths.
def test_a_failed_run_leaves_the_previous_set_intact(tmp_path):
    src = _srt(tmp_path)
    out = tmp_path / "out"
    first = asyncio.run(dub.dub_file(src, _opts(out), ToneProvider()))
    before = {}
    for key, name in first["files"].items():
        path = os.path.join(str(out), name)
        with open(path, "rb") as fh:
            before[key] = fh.read()

    with pytest.raises((RuntimeError, ValueError)):
        asyncio.run(dub.dub_file(src, _opts(out), CountingProvider(fail_after=0)))

    for key, name in first["files"].items():
        path = os.path.join(str(out), name)
        with open(path, "rb") as fh:
            assert fh.read() == before[key], f"{key} was replaced by a failed run"
    _no_staging(out)


# 8. Video was advertised in the contract and unreachable from the engine.
@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is needed to make a video")
def test_video_input_is_muxed_and_read_back(tmp_path):
    source_video = tmp_path / "source.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi",
                    "-i", "color=c=navy:s=320x240:r=15:d=4",
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=4",
                    "-shortest", "-c:v", "libx264", "-c:a", "aac", str(source_video)],
                   check=True)
    src = _srt(tmp_path)
    result = contract.Engine(state_path=str(tmp_path / "state.json")).run({
        "job_id": "video-1", "operation": "dub",
        "inputs": [{"kind": "subtitles", "path": src},
                   {"kind": "video", "path": str(source_video)}],
        "options": {"provider": "tone", "languages": [{"tag": "en", "voice": "tone-en"}]},
        "outputs_dir": str(tmp_path / "out")})
    assert result["status"] == "ok", result
    videos = [o for o in result["outputs"] if o["kind"] == "video"]
    assert videos, [o["kind"] for o in result["outputs"]]
    video = videos[0]
    assert os.path.exists(video["path"]) and video["size_bytes"] > 0
    assert video["readback"], "the video output carries no readback"
    assert "ms" in video["readback"]


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is needed to make a video")
def test_a_video_job_emits_every_stage_in_the_documented_order(tmp_path):
    """The order test on an audio job cannot see `muxing`; this one can."""
    source_video = tmp_path / "order.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi",
                    "-i", "color=c=navy:s=320x240:r=15:d=4",
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=4",
                    "-shortest", "-c:v", "libx264", "-c:a", "aac", str(source_video)],
                   check=True)
    src = _srt(tmp_path, text="\n\n".join(
        f"{i}\n00:00:{i:02d},000 --> 00:00:{i + 1:02d},000\nline number {i}" for i in range(1, 4)))
    events = []
    result = contract.Engine(state_path=str(tmp_path / "state.json")).run({
        "job_id": "order-video", "operation": "dub",
        "inputs": [{"kind": "subtitles", "path": src},
                   {"kind": "video", "path": str(source_video)}],
        "options": {"provider": "tone", "languages": [{"tag": "en", "voice": "tone-en"}]},
        "outputs_dir": str(tmp_path / "out")},
        progress=events.append)
    assert result["status"] == "ok", result
    stages = [e["stage"] for e in events]
    first_seen = []
    for stage in stages:
        if stage not in first_seen:
            first_seen.append(stage)
    assert first_seen == list(dub.PROGRESS_STAGES), first_seen
    assert "muxing" in stages, stages
    assert stages[-1] == "done"
    # muxing follows verifying, which is what the picture job does: the dub is
    # checked, then carried onto the video
    assert stages.index("muxing") > stages.index("verifying"), stages


# 9a. A voice for one language was accepted for text in another script.
def test_a_voice_for_another_language_is_refused_by_name(tmp_path):
    src = _srt(tmp_path, text="1\n00:00:00,300 --> 00:00:02,000\nمرحبا بالعالم\n")
    result = contract.Engine(state_path=str(tmp_path / "state.json")).run({
        "job_id": "mismatch", "operation": "dub",
        "inputs": [{"kind": "subtitles", "path": src}],
        "options": {"provider": "tone", "text_language": "ar",
                    "languages": [{"tag": "en", "voice": "tone-en"}]},
        "outputs_dir": str(tmp_path / "out")})
    assert result["status"] == "failed"
    assert result["errors"][0]["code"] == "voice_language_mismatch", result["errors"]


# 9b. One asyncio task per cue: 300 cues at max_parallel 2 made 301 tasks.
def test_a_big_cue_count_runs_in_a_bounded_pool(tmp_path):
    def stamp(seconds):
        return f"00:{seconds // 60:02d}:{seconds % 60:02d},000"

    text = "\n\n".join(f"{i}\n{stamp(i)} --> {stamp(i + 1)}\nline {i} of the file"
                       for i in range(1, 101))
    src = _srt(tmp_path, text=text)
    provider = CountingProvider(delay_s=0.0)
    report = asyncio.run(dub.dub_file(src, _opts(tmp_path / "out", max_parallel=2), provider))
    assert report["totals"]["cues"] == 100
    assert provider.max_in_flight <= 2, f"{provider.max_in_flight} cue(s) in flight at once"
    assert provider.started == 100, f"{provider.started} synthesis calls for 100 cues"


# 9c. A timestamp no clock can show was silently repaired.
def test_a_reversed_or_out_of_range_timestamp_is_refused_by_name(tmp_path):
    reversed_srt = _srt(tmp_path, "rev.srt",
                        "1\n00:00:05,000 --> 00:00:02,000\nbackwards\n")
    with pytest.raises(subtitles.SubtitleFormatError) as caught:
        subtitles.parse_subtitles(open(reversed_srt, encoding="utf-8").read())
    assert caught.value.code == "bad_timestamp" and "before it starts" in caught.value.detail

    for bad, needle in (("1\n00:00:00,000 --> 00:75:02,000\nseventy five minutes\n", "minutes"),
                        ("1\n00:00:00,000 --> 00:00:99,000\nninety nine seconds\n", "seconds")):
        with pytest.raises(subtitles.SubtitleFormatError) as caught:
            subtitles.parse_subtitles(bad)
        assert caught.value.code == "bad_timestamp" and needle in caught.value.detail

    result = contract.Engine(state_path=str(tmp_path / "state.json")).run({
        "job_id": "bad-ts", "operation": "dub",
        "inputs": [{"kind": "subtitles", "path": reversed_srt}],
        "options": {"provider": "tone", "languages": [{"tag": "en", "voice": "tone-en"}]},
        "outputs_dir": str(tmp_path / "out")})
    assert result["status"] == "failed"
    assert result["errors"][0]["code"] == "bad_timestamp", result["errors"]
    assert "line 2" in result["errors"][0]["detail"], result["errors"][0]["detail"]


# 9d. The encoding heuristic could pick the wrong legacy code page, with no way out.
def test_the_encoding_can_be_forced_and_a_wrong_choice_is_named(tmp_path):
    arabic = "1\n00:00:00,300 --> 00:00:02,000\nمرحبا بالعالم\n"
    path = tmp_path / "ar.srt"
    path.write_bytes(arabic.encode("cp1256"))

    raw, encoding, warning = subtitles.read_subtitle_file(str(path), "cp1256")
    assert "مرحبا" in raw and encoding == "cp1256"

    with pytest.raises(subtitles.SubtitleFormatError) as caught:
        subtitles.read_subtitle_file(str(path), "utf-8")
    assert caught.value.code == "bad_encoding"
    assert "does not decode as utf-8" in caught.value.detail

    result = contract.Engine(state_path=str(tmp_path / "state.json")).run({
        "job_id": "enc", "operation": "dub",
        "inputs": [{"kind": "subtitles", "path": str(path)}],
        "options": {"provider": "tone", "encoding": "cp1256",
                    "languages": [{"tag": "ar", "voice": "tone-ar"}]},
        "outputs_dir": str(tmp_path / "out")})
    assert result["status"] == "ok", result

    wrong = contract.Engine(state_path=str(tmp_path / "state2.json")).run({
        "job_id": "enc-bad", "operation": "dub",
        "inputs": [{"kind": "subtitles", "path": str(path)}],
        "options": {"provider": "tone", "encoding": "utf-8",
                    "languages": [{"tag": "ar", "voice": "tone-ar"}]},
        "outputs_dir": str(tmp_path / "out2")})
    assert wrong["status"] == "failed"
    assert wrong["errors"][0]["code"] == "bad_encoding", wrong["errors"]


# 9e. State: corrupt JSON was read as empty, and concurrent updates lost writes.
def test_a_corrupt_state_file_is_quarantined_and_reported(tmp_path):
    state_path = tmp_path / "state.json"
    state_path.write_text('{"schema": 1, "engines": {"tts": {"cost_samples": [', encoding="utf-8")
    original = state_path.read_bytes()
    src = _srt(tmp_path)
    result = contract.Engine(state_path=str(state_path)).run({
        "job_id": "quarantine", "operation": "dub",
        "inputs": [{"kind": "subtitles", "path": src}],
        "options": {"provider": "tone", "languages": [{"tag": "en", "voice": "tone-en"}]},
        "outputs_dir": str(tmp_path / "out")})
    assert result["status"] == "ok", result
    moved = [name for name in os.listdir(str(tmp_path)) if ".corrupt-" in name]
    assert moved, os.listdir(str(tmp_path))
    assert (tmp_path / moved[0]).read_bytes() == original, "the quarantined file was altered"
    assert any("moved aside" in w for w in result["warnings"]), result["warnings"]
    fresh = json.loads(state_path.read_text(encoding="utf-8"))
    assert fresh["schema"] == 1 and "tts" in fresh["engines"]


def test_two_processes_cannot_lose_one_anothers_state_update(tmp_path):
    state_path = str(tmp_path / "state.json")
    store = state.StateStore(state_path)
    store.update({"count": 0, "left": 0, "right": 0})

    def bump(side):
        own = state.StateStore(state_path)
        for number in range(25):
            # a read-modify-write that adds a key the other thread has not seen:
            # without the lock, one thread's write replaces the other's key
            own.update({f"{side}_{number}": number})
            time.sleep(0.001)

    threads = [threading.Thread(target=bump, args=("left",)),
               threading.Thread(target=bump, args=("right",))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    final = state.StateStore(state_path).get()
    missing = [f"{side}_{n}" for side in ("left", "right") for n in range(25)
               if final.get(f"{side}_{n}") != n]
    assert not missing, f"{len(missing)} of 50 updates were lost: {missing[:6]}"


def test_a_state_lock_held_by_another_process_is_a_named_failure(tmp_path):
    # holding the lock from this side needs a POSIX flock; the store's own lock is
    # portable (msvcrt on Windows) and the rest of the suite exercises it there
    fcntl = pytest.importorskip("fcntl", reason="this test holds a POSIX flock")

    state_path = str(tmp_path / "state.json")
    store = state.StateStore(state_path)
    store.update({"value": 1})
    holder = open(state_path + ".lock", "a+b")
    fcntl.flock(holder.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        with pytest.raises(RuntimeError) as caught:
            with store._locked(timeout_s=0.2):
                pass
        assert "state_lock_timeout" in str(caught.value)
    finally:
        fcntl.flock(holder.fileno(), fcntl.LOCK_UN)
        holder.close()
    assert store.get()["value"] == 1


# 9f. refresh_manifest wrote into the package directory.
def test_refresh_manifest_never_writes_beside_the_package(tmp_path):
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    before = {name: os.stat(os.path.join(ROOT, name)).st_mtime_ns
              for name in ("manifest.json", "measurements.json")
              if os.path.exists(os.path.join(ROOT, name))}
    outcome = engine.refresh_manifest()
    for name, mtime in before.items():
        assert os.stat(os.path.join(ROOT, name)).st_mtime_ns == mtime, \
            f"refresh_manifest rewrote {name} inside the package"
    assert outcome["target_dir"] != ROOT
    for path in outcome["written"]:
        assert os.path.dirname(path) == outcome["target_dir"]
        assert os.path.getsize(path) > 0
    written_manifest = json.load(open(os.path.join(outcome["target_dir"], "manifest.json"),
                                      encoding="utf-8"))
    assert written_manifest["id"] == outcome["manifest"]["id"]

    chosen = tmp_path / "records-out"
    outcome = engine.refresh_manifest(target_dir=str(chosen))
    assert outcome["written"] == [os.path.join(str(chosen), "measurements.json"),
                                  os.path.join(str(chosen), "manifest.json")]


def test_a_state_write_retries_the_access_denied_a_reader_causes(tmp_path, monkeypatch):
    """A Windows refusal is not always a permission the engine will never get.

    Replacing a state file another handle has open without delete-sharing fails with
    ERROR_ACCESS_DENIED (5), and Python's open() shares read and write but not delete,
    so 5 is what a reader holding the file produces. A single refusal must be waited
    out; a refusal that never clears must still raise, named, rather than being
    swallowed as if the write had landed.
    """
    import errno

    state_path = str(tmp_path / "state.json")
    store = state.StateStore(state_path)
    store.update({"count": 0})

    real = os.replace
    calls = {"n": 0}

    def denial():
        exc = PermissionError(errno.EACCES, "Access is denied")
        exc.winerror = 5
        return exc

    def once(src, dst, *args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise denial()
        return real(src, dst)

    monkeypatch.setattr(os, "replace", once)
    store.update({"after": 1})
    assert store.get().get("after") == 1, "a single access denial lost the update"

    def always(src, dst, *args, **kwargs):
        raise denial()

    monkeypatch.setattr(os, "replace", always)
    with pytest.raises(PermissionError) as caught:
        store.update({"never": 1})
    assert "state_unwritable" in str(caught.value)
    assert store.get().get("after") == 1
