"""Live tests against the real Edge voice service. Needs internet.

Run with: RUN_LIVE_TTS=1 python3 -m pytest tests/test_edge_live.py -q
"""
import asyncio
import os

import pytest

from tts_engine.dub import DubOptions, dub_file
from tts_engine.privacy import require_consent
from tts_engine.providers.edge import EdgeProvider
from tts_engine.verify import verify_dir

pytestmark = pytest.mark.skipif(os.environ.get("RUN_LIVE_TTS") != "1",
                                reason="set RUN_LIVE_TTS=1 to hit the live voice service")

SRT = """1
00:00:00,400 --> 00:00:02,800
أهلاً بيكم في اختبار المزامنة.

2
00:00:03,200 --> 00:00:06,000
كل سطر بيتظبط على وقته بالظبط.
"""


def _edge():
    # RUN_LIVE_TTS=1 is the explicit opt-in; affirm the notice with it
    provider = EdgeProvider()
    require_consent(provider, affirmed_this_run=True)
    return provider


def test_lists_arabic_voices():
    voices = asyncio.run(_edge().list_voices())
    arabic = [v for v in voices if v.language == "ar"]
    assert len(arabic) >= 10
    assert any(v.short_name == "ar-EG-SalmaNeural" for v in arabic)


def test_synthesizes_arabic_with_word_boundaries(tmp_path):
    provider = _edge()
    result = asyncio.run(provider.synthesize("مرحبا بكم في اختبار المزامنة الآن",
                                             "ar-EG-ShakirNeural", str(tmp_path / "a.mp3")))
    assert result.duration_ms > 800
    assert len(result.words) >= 4
    starts = [w.start_ms for w in result.words]
    assert starts == sorted(starts)
    assert result.words[-1].start_ms < result.duration_ms


def test_live_dub_is_synchronized(tmp_path):
    src = tmp_path / "in.srt"
    src.write_text(SRT, encoding="utf-8")
    opts = DubOptions(voice="ar-EG-SalmaNeural", out_dir=str(tmp_path / "out"), provider="edge")
    report = asyncio.run(dub_file(str(src), opts, _edge()))
    assert report["totals"]["spoken"] == 2
    result = verify_dir(str(tmp_path / "out"))
    assert result["ok"], result
    assert result["onset_offset_ms"]["max_abs"] <= 60


def test_all_nine_languages_dub_and_verify(tmp_path):
    from tts_engine.language_check import check_all
    matrix = asyncio.run(check_all("edge", str(tmp_path / "languages"),
                                   online_consent=True))
    assert matrix["ok"], [r for r in matrix["languages"] if not r["verify_ok"]]
    assert len(matrix["languages"]) == 9
    for row in matrix["languages"]:
        assert row["voice"], row
        assert row["spoken"] == 2 and row["failed"] == 0
        assert row["placement_max_ms"] is not None and row["placement_max_ms"] <= 60
