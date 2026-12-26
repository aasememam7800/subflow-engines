import asyncio
import json
import os

import pytest

from tts_engine import subtitles
from tts_engine.dub import DubOptions, dub_file
from tts_engine.providers.tone import ToneProvider
from tts_engine.sync import SyncOptions
from tts_engine.verify import verify_dir
def fpath(report, key):
    return os.path.join(report["out_dir"], report["files"][key])

SRT = """1
00:00:00,500 --> 00:00:01,900
مرحبا بكم في الاختبار

2
00:00:02,500 --> 00:00:03,900
<i>Second</i> cue with markup

3
00:00:04,500 --> 00:00:05,600
قصير
"""


def run_dub(tmp_path, srt_text=SRT, **kwargs):
    tmp_path.mkdir(parents=True, exist_ok=True)
    src = tmp_path / "in.srt"
    src.write_text(srt_text, encoding="utf-8")
    provider = ToneProvider()
    opts = DubOptions(voice="tone-ar", out_dir=str(tmp_path / "out"), provider="tone",
                      allow_script_mismatch=True, **kwargs)
    report = asyncio.run(dub_file(str(src), opts, provider))
    return report


def test_end_to_end_dub_and_verify(tmp_path):
    report = run_dub(tmp_path)
    for key in ("wav", "mp3", "srt", "words_vtt", "report_json", "report_md"):
        assert os.path.exists(fpath(report, key)), key
    assert report["totals"]["spoken"] == 3
    assert report["totals"]["failed"] == 0

    result = verify_dir(str(tmp_path / "out"))
    assert result["ok"], result
    assert result["cues_matched"] == 3
    assert result["onset_offset_ms"]["max_abs"] <= 20

    retimed = subtitles.parse_subtitles(open(fpath(report, "srt"), encoding="utf-8").read())
    assert len(retimed) == 3
    assert subtitles.check_timeline(retimed) == []
    assert retimed[0].start_ms == 500


def test_markup_is_not_spoken(tmp_path):
    report = run_dub(tmp_path)
    provider = ToneProvider()
    cue2 = [c for c in report["cues"] if c["index"] == 2][0]
    assert cue2["natural_ms"] == provider.duration_ms("Second cue with markup")
    assert "<i>" in cue2["text"]  # the subtitle keeps its styling


def test_overflow_is_reported_not_hidden(tmp_path):
    srt = "1\n00:00:00,000 --> 00:00:01,000\n" + ("كلمة " * 40) + "\n"
    report = run_dub(tmp_path, srt, sync=SyncOptions(max_speed=1.6))
    assert report["cues"][0]["status"] == "overflow"
    assert report["totals"]["overflow"] == 1
    assert report["cues"][0]["rate"] == 1.6
    assert report["cues"][0]["overflow_ms"] > 0


def test_parallel_synthesis_matches_serial_output(tmp_path):
    a = run_dub(tmp_path / "a", SRT, max_parallel=1)
    b = run_dub(tmp_path / "b", SRT, max_parallel=4)
    assert a["totals"] == b["totals"]
    assert [c["placed_start_ms"] for c in a["cues"]] == [c["placed_start_ms"] for c in b["cues"]]


def test_compressed_speech_really_fills_its_slot(tmp_path):
    # a cue whose text is much longer than its slot: the rendered speech must
    # still stop at the slot, and the verifier must see it there
    srt = "1\n00:00:00,000 --> 00:00:02,000\n" + ("word " * 30) + "\n\n2\n00:00:04,000 --> 00:00:06,000\nshort\n"
    report = run_dub(tmp_path, srt, sync=SyncOptions(max_speed=3.0))
    cue = report["cues"][0]
    assert cue["status"] == "compressed"
    assert abs(cue["rate"] - min(3.0, cue["natural_ms"] / (4000 - 40))) < 1e-3
    result = verify_dir(str(tmp_path / "out"))
    assert result["ok"], result
    assert result["speech_length_error_ms"]["max_abs"] <= 60


class _FlakyProvider:
    """Wraps the tone provider and fails on one cue, like a dropped network call."""
    name = "flaky"
    audio_ext = ".wav"

    def __init__(self, bad_index=2):
        from tts_engine.providers.tone import ToneProvider
        self.inner = ToneProvider()
        self.bad = bad_index

    async def list_voices(self):
        return await self.inner.list_voices()

    async def synthesize(self, text, voice, out_path):
        if f"cue_{self.bad:04d}" in out_path:
            raise RuntimeError("simulated provider failure")
        return await self.inner.synthesize(text, voice, out_path)


def test_one_failed_cue_does_not_lose_the_run(tmp_path):
    tmp_path.mkdir(parents=True, exist_ok=True)
    src = tmp_path / "in.srt"
    src.write_text(SRT, encoding="utf-8")
    opts = DubOptions(voice="tone-ar", out_dir=str(tmp_path / "out"), provider="flaky")
    report = asyncio.run(dub_file(str(src), opts, _FlakyProvider()))
    assert report["totals"]["failed"] == 1
    assert report["totals"]["spoken"] == 2
    assert any("synthesis failed" in w for w in report["warnings"])
    assert os.path.exists(fpath(report, "mp3"))
