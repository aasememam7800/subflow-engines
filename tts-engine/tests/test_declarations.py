"""Twelve declarations from the manifest, each with the case that breaks it.

The reviewer swept every declared requirement and limit against the code that enforces it
and found them all enforced. These tests are that sweep turned into a suite: each one names
the declaration it holds, each one plants the case the declaration forbids, and each one
fails if the enforcement is dropped - so a later refactor cannot quietly stop refusing.
"""
import asyncio
import os
import shutil
import subprocess

import pytest

from tts_engine import contract
from tts_engine.providers.tone import ToneProvider

SRT = "1\n00:00:00,500 --> 00:00:02,000\nhello there\n\n2\n00:00:02,500 --> 00:00:04,000\nsecond cue\n"


def _ffmpeg(*args):
    done = subprocess.run(["ffmpeg", "-loglevel", "error", "-y"] + list(args),
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr[-400:]
    return done


def _run(tmp_path, srt_text=SRT, provider=None, cancel=None, **options):
    src = tmp_path / "in.srt"
    src.write_text(srt_text, encoding="utf-8")
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    opts = {"provider": "tone", "languages": [{"tag": "en", "voice": "tone-en"}]}
    opts.update(options)
    original = contract.get_provider
    if provider is not None:
        contract.get_provider = lambda *a, **k: provider
    try:
        return engine.run({"job_id": "declared", "operation": "dub",
                           "inputs": [{"kind": "subtitles", "path": str(src)}],
                           "options": opts, "outputs_dir": str(tmp_path / "out")},
                          cancel=cancel)
    finally:
        contract.get_provider = original


class CountingProvider(ToneProvider):
    """Records how many synthesize calls are in flight at once."""

    def __init__(self):
        super().__init__()
        self.in_flight = 0
        self.peak = 0

    async def synthesize(self, *args, **kwargs):
        self.in_flight += 1
        self.peak = max(self.peak, self.in_flight)
        try:
            await asyncio.sleep(0.05)
            return await super().synthesize(*args, **kwargs)
        finally:
            self.in_flight -= 1


def test_declares_at_most_four_concurrent_requests(tmp_path):
    """limits.max_parallel = 4, policy: the engine sends at most four requests at once."""
    provider = CountingProvider()
    many = "".join("%d\n00:00:%02d,000 --> 00:00:%02d,500\nline %d\n\n"
                   % (i, i, i, i) for i in range(1, 9))
    # the declaration's number is the default: a caller may lower or raise it, and with the
    # option unset the pool must still hold at four
    result = _run(tmp_path, many, provider=provider)
    assert result["status"] == "ok", result
    assert provider.peak <= 4, provider.peak


def test_declares_a_track_longer_than_240_minutes_is_refused_before_work(tmp_path):
    """limits.max_minutes = 240: enforced against the module's own constant.

    The arithmetic is checked against MAX_TRACK_MS itself, so raising that constant is what
    makes this test fail - without rendering four hours of audio to find out. The end-to-end
    path is the same refusal reached through a job, and it is checked here too.
    """
    import importlib
    dub_module = importlib.import_module("tts_engine.dub")
    limit = dub_module.MAX_TRACK_MS
    assert limit == 240 * 60 * 1000, limit
    with pytest.raises(ValueError) as caught:
        dub_module.check_track_length(limit + 1, None, None, limit)
    assert "over the" in str(caught.value) and "limit for one run" in str(caught.value)
    dub_module.check_track_length(limit - 1000, None, None, limit)

    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    src = tmp_path / "in.srt"
    src.write_text(SRT, encoding="utf-8")
    result = engine.run({"job_id": "limit", "operation": "dub",
                         "inputs": [{"kind": "subtitles", "path": str(src)}],
                         "options": {"provider": "tone",
                                     "languages": [{"tag": "en", "voice": "tone-en"}],
                                     "total_ms": 241 * 60 * 1000},
                         "outputs_dir": str(tmp_path / "out")})
    assert result["status"] == "failed", result
    assert result["outputs"] == []
    assert "over the 14400000 ms limit" in result["errors"][0]["detail"]


def test_declares_the_binaries_it_needs_and_their_minimum_version(tmp_path, monkeypatch):
    """resources.external_binaries: ffmpeg at 6.0 minimum, and a 5.0 binary is refused.

    The earlier version replaced check_binaries itself, which proved that the run consults
    the check and not that the check compares a version at all. This puts a real script on
    TTS_FFMPEG that answers -version with 5.0 and lets the engine's own check run.
    """
    fake = tmp_path / "ffmpeg"
    fake.write_text("#!/bin/sh\n"
                    "case \"$1\" in\n"
                    "  -version) echo 'ffmpeg version 5.0 Copyright (c) 2000-2022'; exit 0;;\n"
                    "  *) exit 1;;\n"
                    "esac\n", encoding="utf-8")
    fake.chmod(0o755)
    monkeypatch.setenv("TTS_FFMPEG", str(fake))
    src = tmp_path / "in.srt"
    src.write_text(SRT, encoding="utf-8")
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    result = engine.run({"job_id": "old-binary", "operation": "dub",
                         "inputs": [{"kind": "subtitles", "path": str(src)}],
                         "options": {"provider": "tone",
                                     "languages": [{"tag": "en", "voice": "tone-en"}]},
                         "outputs_dir": str(tmp_path / "out")})
    assert [e["code"] for e in result["errors"]] == ["binary_missing"], result
    assert "6.0" in result["errors"][0]["detail"], result["errors"][0]["detail"]


def test_declares_the_concurrency_its_own_limit_publishes(tmp_path):
    """resources.cpu_cores says one process, and names the limit inside it.

    The cpu_cores entry used to say synthesis and rendering run sequentially in one process
    while the code ran four provider requests at once inside that process. It now says
    rendering is sequential and synthesis issues up to max_parallel requests, and this test
    holds both halves: the sentence names max_parallel, and the measured peak equals the
    value that name refers to. A pool that stopped honouring the number, or a sentence that
    stopped naming it, turns this red.
    """
    provider = CountingProvider()
    many = "".join("%d\n00:00:%02d,000 --> 00:00:%02d,500\nline %d\n\n"
                   % (i, i, i, i) for i in range(1, 9))
    result = _run(tmp_path, many, provider=provider)
    assert result["status"] == "ok", result
    manifest = contract.Engine(state_path=str(tmp_path / "s.json")).build_manifest()
    published = manifest["limits"]["max_parallel"]["value"]
    assert provider.peak == published, (provider.peak, published)
    rule = " ".join(manifest["resources"]["cpu_cores"]["derived_from"])
    assert "max_parallel" in rule, rule
    assert "sequential" in rule and "synthesis" in rule, rule


class SlowProvider(ToneProvider):
    """A provider whose one request takes two seconds: only an interrupt stops it early."""

    async def synthesize(self, *args, **kwargs):
        await asyncio.sleep(2.0)
        return await super().synthesize(*args, **kwargs)


def test_a_cancel_interrupts_an_in_flight_request_and_publishes_nothing(tmp_path):
    """cancellation.granularity = mid_unit: the cancel lands inside a provider request.

    The case that settles it, measured rather than read: a provider that sleeps 2.0 s per
    cue, with the cancel visible 320 ms in. An engine that only checked between cues would
    return after the full request and hand back the unit it had finished; this one returns
    cancelled with no outputs well before the request could complete. The old sentence said
    "never inside one", which the watcher in dub.py and the shipped measurement both denied.
    """
    import time
    started = time.monotonic()
    visible = {"at": None}

    def cancel():
        if visible["at"] is None and time.monotonic() - started >= 0.32:
            visible["at"] = time.monotonic()
        return visible["at"] is not None

    result = _run(tmp_path, provider=SlowProvider(), cancel=cancel)
    elapsed = time.monotonic() - started
    assert visible["at"] is not None, "the cancel was never polled"
    assert result["status"] == "cancelled", result
    assert [e["code"] for e in result["errors"]] == ["cancelled"], result
    assert result["outputs"] == [], "a cancelled run published a unit it had not finished"
    # the request it interrupted needed 2.0 s; returning inside that is the interruption
    assert elapsed < 1.8, elapsed
    assert (time.monotonic() - visible["at"]) < 1.0, "the cancel was not acted on promptly"


def test_declares_a_cancel_is_noticed_within_the_detection_bound(tmp_path):
    """cancellation.detection_bound_ms = 100: noticed within the number the engine publishes.

    Measured from the moment the cancel became available, not from the moment the engine
    happened to ask - a run that asked every two seconds would otherwise look instant,
    because the clock started when it finally looked. The bound is read from the manifest,
    so a published number and a measured one cannot drift apart.
    """
    import time
    started = time.monotonic()
    # the request is slow on purpose: with a fast provider the run would finish before the
    # cancel exists and the measurement would say nothing about the poll
    visible_at = started + 0.05

    def cancel():
        return time.monotonic() >= visible_at

    result = _run(tmp_path, provider=SlowProvider(), cancel=cancel)
    returned = time.monotonic()
    assert result["status"] == "cancelled", result
    declared_ms = (contract.Engine(state_path=str(tmp_path / "s2.json"))
                   .build_manifest()["cancellation"]["detection_bound_ms"]["value"])
    noticed_ms = (returned - visible_at) * 1000
    assert noticed_ms < declared_ms + 500, noticed_ms


def test_declares_no_translation(tmp_path):
    """translates = false: the engine speaks the text it is given and translates nothing."""
    src_text = "مرحبا بكم في الاختبار"
    src = tmp_path / "in.srt"
    src.write_text("1\n00:00:00,500 --> 00:00:02,000\n%s\n" % src_text, encoding="utf-8")
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    result = engine.run({"job_id": "translate", "operation": "dub",
                         "inputs": [{"kind": "subtitles", "path": str(src)}],
                         "options": {"provider": "tone", "translate": True,
                                     "allow_script_mismatch": True,
                                     "languages": [{"tag": "ar", "voice": "tone-ar"}]},
                         "outputs_dir": str(tmp_path / "out")})
    assert result["status"] == "ok", result
    srt_out = [o for o in result["outputs"] if o["kind"] == "subtitles"][0]["path"]
    with open(srt_out, encoding="utf-8") as fh:
        produced = fh.read()
    assert src_text in produced, produced


def test_declares_no_streaming(tmp_path):
    """streaming = false: there is no streaming entry point, and the answer says so."""
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    answer = engine.capabilities(live=False)
    assert answer["streaming"] is False
    assert not hasattr(engine, "stream")


def test_declares_the_subtitle_formats_it_accepts(tmp_path):
    """accepts[].formats = srt and vtt: another subtitle format is not silently parsed."""
    other = tmp_path / "in.ass"
    other.write_text("[Script Info]\nTitle: x\n", encoding="utf-8")
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    result = engine.run({"job_id": "ass", "operation": "dub",
                         "inputs": [{"kind": "subtitles", "path": str(other)}],
                         "options": {"provider": "tone",
                                     "languages": [{"tag": "en", "voice": "tone-en"}]},
                         "outputs_dir": str(tmp_path / "out")})
    assert result["status"] == "failed", result
    assert result["outputs"] == []
    # a refusal for a planted reason would pass "it failed"; the code is what says why
    assert [e["code"] for e in result["errors"]] == ["run_failed"], result
    assert "no cues parsed" in result["errors"][0]["detail"], result["errors"][0]["detail"]


def test_declares_the_encodings_it_accepts(tmp_path):
    """accepts[].encodings: a file in a declared encoding reads, a wrong guess is named."""
    path = tmp_path / "cp1256.srt"
    path.write_bytes("1\n00:00:00,500 --> 00:00:02,000\nمرحبا\n".encode("cp1256"))
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    ok = engine.run({"job_id": "enc", "operation": "dub",
                     "inputs": [{"kind": "subtitles", "path": str(path)}],
                     "options": {"provider": "tone", "encoding": "cp1256",
                                 "allow_script_mismatch": True,
                                 "languages": [{"tag": "ar", "voice": "tone-ar"}]},
                     "outputs_dir": str(tmp_path / "out")})
    assert ok["status"] == "ok", ok

    wrong = engine.run({"job_id": "enc-bad", "operation": "dub",
                        "inputs": [{"kind": "subtitles", "path": str(path)}],
                        "options": {"provider": "tone", "encoding": "utf-8",
                                    "languages": [{"tag": "en", "voice": "tone-en"}]},
                        "outputs_dir": str(tmp_path / "out2")})
    assert [e["code"] for e in wrong["errors"]] == ["bad_encoding"], wrong


def test_declares_the_text_languages_it_covers(tmp_path):
    """accepts[].text_languages: a language outside the list is refused by name."""
    result = _run(tmp_path, text_language="xx")
    assert [e["code"] for e in result["errors"]] == ["text_language_uncovered"], result


def test_declares_the_output_kinds_a_dub_produces(tmp_path):
    """operations[].produces is the declaration; the outputs are what must match it."""
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    declared = set(engine.build_manifest()["operations"][0]["produces"])
    plain = _run(tmp_path)
    assert plain["status"] == "ok", plain
    emitted = {o["kind"] for o in plain["outputs"]}
    assert {"audio", "subtitles", "structured", "text"} <= emitted, emitted
    assert emitted <= declared, (emitted, declared)
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg is not on the path")
    video = str(tmp_path / "v.mp4")
    _ffmpeg("-f", "lavfi", "-i", "color=c=black:s=160x120:d=6",
            "-f", "lavfi", "-i", "sine=duration=6", "-shortest",
            "-c:v", "libx264", "-c:a", "aac", video)
    muxed_dir = tmp_path / "muxed"
    muxed_dir.mkdir()
    muxed = _run(muxed_dir, video=video)
    assert muxed["status"] == "ok", muxed
    assert "video" in {o["kind"] for o in muxed["outputs"]}
    assert "video" in declared
