"""Multi-language dubbing: the voice follows the language, and each language
keeps its own audio, subtitles and word timings."""
import asyncio
import json
import os

import pytest

from tts_engine import DubRequest, Target, dub
from tts_engine.dub import DubOptions, dub_targets
from tts_engine.models import Voice
from tts_engine.providers.tone import ToneProvider
from tts_engine.targets import VoiceLanguageError, covers, resolve_target, voices_for
from tts_engine.verify import verify_dir

SRT = """1
00:00:00,400 --> 00:00:03,000
سطر أول للاختبار

2
00:00:03,400 --> 00:00:06,000
والسطر التاني أطول شوية من الأول
"""


class VoiceSpeedProvider(ToneProvider):
    """A test double whose pace depends on the voice, so two languages differ."""
    name = "voicespeed"
    audio_ext = ".wav"
    voice_is_slow = True

    async def list_voices(self):
        return [Voice("slow-ar", "ar-EG", "Female", "Slow Arabic", self.name),
                Voice("fast-en", "en-US", "Male", "Fast English", self.name),
                Voice("other-fr", "fr-FR", "Female", "French", self.name)]

    def duration_ms(self, text: str) -> int:
        return 60 + int(round(len(text.strip()) * 1000.0 / (12.0 if self.voice_is_slow else 25.0)))

    async def synthesize(self, text, voice, out_path):
        self.voice_is_slow = voice == "slow-ar"
        return await super().synthesize(text, voice, out_path)


def test_language_matching():
    assert covers("ar-EG", "ar")
    assert covers("ar-EG", "ar-EG")
    assert covers("en-US", "en")
    assert not covers("ar-EG", "ar-SA")
    assert not covers("ar", "ar-EG")


def test_voice_is_chosen_for_the_language():
    voices = [Voice("a", "ar-EG"), Voice("b", "en-US")]
    assert resolve_target(voices, "ar").voice == "a"
    assert resolve_target(voices, "en", "b").voice == "b"
    assert [v.short_name for v in voices_for(voices, "ar")] == ["a"]


def test_a_voice_that_cannot_speak_the_language_is_refused():
    voices = [Voice("a", "ar-EG"), Voice("b", "en-US")]
    with pytest.raises(VoiceLanguageError) as err:
        resolve_target(voices, "ar", "b")
    assert "speaks en-US, not ar" in str(err.value)
    assert "a" in str(err.value)


def test_a_language_with_no_voice_is_refused_with_the_list():
    with pytest.raises(VoiceLanguageError) as err:
        resolve_target([Voice("a", "ar-EG"), Voice("b", "en-US")], "fr")
    assert "no voice covers fr" in str(err.value)
    assert "ar" in str(err.value) and "en" in str(err.value)


def test_each_language_gets_its_own_audio_and_timings(tmp_path):
    src = tmp_path / "in.srt"
    src.write_text(SRT, encoding="utf-8")
    opts = DubOptions(voice="", out_dir=str(tmp_path / "out"), provider="voicespeed",
                      allow_script_mismatch=True)
    reports = asyncio.run(dub_targets(str(src),
                                      [Target("ar", "slow-ar"), Target("en", "fast-en")],
                                      opts, VoiceSpeedProvider()))
    assert set(reports) == {"ar", "en"}
    ar, en = reports["ar"], reports["en"]
    assert ar["voice"] == "slow-ar" and en["voice"] == "fast-en"
    assert os.path.basename(ar["files"]["srt"]) == "dub_ar.srt"
    assert os.path.basename(en["files"]["srt"]) == "dub_en.srt"
    assert ar["totals"]["speech_ms"] != en["totals"]["speech_ms"]
    ar_srt = open(os.path.join(ar["out_dir"], ar["files"]["srt"]), encoding="utf-8").read()
    en_srt = open(os.path.join(en["out_dir"], en["files"]["srt"]), encoding="utf-8").read()
    assert ar_srt != en_srt
    ar_vtt = open(os.path.join(ar["out_dir"], ar["files"]["words_vtt"]), encoding="utf-8").read()
    en_vtt = open(os.path.join(en["out_dir"], en["files"]["words_vtt"]), encoding="utf-8").read()
    assert ar_vtt != en_vtt
    assert verify_dir(ar["out_dir"])["ok"]
    assert verify_dir(en["out_dir"])["ok"]


def test_the_public_entry_point_returns_paths_per_language(tmp_path):
    src = tmp_path / "in.srt"
    src.write_text(SRT, encoding="utf-8")
    result = dub(DubRequest(subtitles=str(src), out_dir=str(tmp_path / "out"),
                            languages=[Target("ar", "slow-ar"), Target("en", "fast-en")],
                            provider="voicespeed", allow_script_mismatch=True),
                     provider=VoiceSpeedProvider())
    assert result.ok
    assert result.api_version == 1
    for language in ("ar", "en"):
        out = result.outputs[language]
        assert os.path.isabs(out.audio) and os.path.exists(out.audio)
        assert os.path.exists(out.subtitles) and os.path.exists(out.words)
        # The report is written with ensure_ascii=False and utf-8; a bare open()
        # reads it in the locale encoding, and an Arabic report is not cp1252.
        with open(out.report, encoding="utf-8") as fh:
            assert json.load(fh)["language"] == language


def test_the_entry_point_propagates_a_language_refusal(tmp_path):
    src = tmp_path / "in.srt"
    src.write_text(SRT, encoding="utf-8")
    with pytest.raises(VoiceLanguageError):
        dub(DubRequest(subtitles=str(src), out_dir=str(tmp_path / "out"),
                       languages=[Target("fr", "slow-ar")], provider="voicespeed",
                       allow_script_mismatch=True),
            provider=VoiceSpeedProvider())


def test_chinese_script_tags():
    assert covers("zh-CN", "zh-Hans")
    assert not covers("zh-TW", "zh-Hans")
    assert not covers("zh-HK", "zh-Hans")
    assert not covers("zh-CN", "zh-Hant")
    from tts_engine.models import Voice
    with pytest.raises(VoiceLanguageError) as err:
        resolve_target([Voice("tw", "zh-TW")], "zh-Hans")
    assert "no voice covers zh-hans" in str(err.value)


def test_a_language_without_a_region_prefers_its_main_region():
    from tts_engine.models import Voice
    voices = [Voice("be", "fr-BE"), Voice("ca", "fr-CA"), Voice("fr", "fr-FR")]
    assert resolve_target(voices, "fr").voice == "fr"
