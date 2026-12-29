"""The spoken-coverage check counts letters and digits, not punctuation.

The defect this fixes: coverage divided the provider's word-boundary text by
every non-space character of the cue, so a line written the way hesitation and
dialogue normally are ("لا، لا، لا، لا..." and "أنا... مش... عارف...") scored 59
to 69 per cent for audio the provider spoke correctly from end to end, and
failed. Every test cue until now was punctuation-light, which is why nothing
caught it.
"""
import os
import string

import pytest

from tts_engine.dub import (MIN_SPOKEN_COVERAGE, DubOptions, cue_audio_problem,
                            dub_file, spoken_coverage)
from tts_engine.models import SynthResult
from tts_engine.providers.tone import ToneProvider
from tts_engine.verify import verify_dir
import asyncio

PUNCTUATION = set(string.punctuation) | set("،؛؟…«»ـ")

# The reviewer's two failing lines, and a punctuation-light control.
ELLIPSES = "أنا... مش... عارف... بصراحة... كده"
COMMAS = "لا، لا، لا، لا..."
PLAIN = "لا لا لا لا كده"


def strip_punctuation(word: str) -> str:
    return "".join(ch for ch in word if ch not in PUNCTUATION)


class SpokenAsWritten(ToneProvider):
    """Speaks the whole line, and reports word boundaries the way Edge does.

    Edge's boundary text carries the word, not the comma after it. This provider
    does the same, so the coverage check is tested against the shape of the real
    data rather than against the tone provider's convenient one.
    """

    def __init__(self, speak_words: int = 0, **kwargs):
        super().__init__(**kwargs)
        self.speak_words = speak_words        # 0 means every word

    async def synthesize(self, text, voice, out_path):
        words = [w for w in text.split() if w]
        spoken = words if not self.speak_words else words[: self.speak_words]
        result = await super().synthesize(" ".join(spoken), voice, out_path)
        result.words = [
            type(w)(strip_punctuation(w.text), w.start_ms, w.duration_ms)
            for w in result.words
        ]
        return result


def srt_for(lines):
    out = []
    for i, line in enumerate(lines, start=1):
        start = 3 * (i - 1)
        out.append(f"{i}\n00:00:{start:02d},300 --> 00:00:{start + 2:02d},000\n{line}\n")
    return "\n".join(out)


def run_dub(tmp_path, lines, provider):
    src = tmp_path / "in.srt"
    src.write_text(srt_for(lines), encoding="utf-8")
    opts = DubOptions(voice="tone-ar", out_dir=str(tmp_path / "out"), provider="tone",
                      allow_script_mismatch=True)
    return asyncio.run(dub_file(str(src), opts, provider))


def test_coverage_ignores_punctuation_on_both_sides():
    words = [{"text": strip_punctuation(w)} for w in COMMAS.split()]
    assert spoken_coverage(COMMAS, words) == 1.0
    words = [{"text": strip_punctuation(w)} for w in ELLIPSES.split()]
    assert spoken_coverage(ELLIPSES, words) == 1.0
    assert spoken_coverage(PLAIN, [{"text": w} for w in PLAIN.split()]) == 1.0


def test_coverage_still_falls_when_letters_are_missing():
    words = [{"text": "لا"}, {"text": "لا"}]
    assert spoken_coverage(COMMAS, words) == pytest.approx(4 / 8, abs=1e-9)


@pytest.mark.parametrize("line", [COMMAS, ELLIPSES])
def test_punctuation_heavy_dialogue_that_was_spoken_in_full_passes(tmp_path, line):
    report = run_dub(tmp_path, [line, PLAIN], SpokenAsWritten())
    assert report["totals"]["failed"] == 0, report["warnings"]
    # fitted or slightly compressed are both fine here; what must not appear is
    # a coverage failure on a line the voice spoke in full
    assert all(c["status"] in ("ok", "compressed") for c in report["cues"]), \
        [c["status"] for c in report["cues"]]
    assert not any("spoke" in w for w in report["warnings"]), report["warnings"]
    assert verify_dir(report["out_dir"])["ok"] is True


def test_the_same_line_fails_when_only_half_its_letters_were_spoken(tmp_path):
    """A character cap is still caught: the fix must not blind the check."""
    line = "أنا... مش... عارف... بصراحة... كده... وخد... وقتك... في... الكلام"
    words = [w for w in line.split() if w]
    # slow enough that the truncated clip's pace still looks plausible, so the
    # rate bound cannot take the credit for catching it
    provider = SpokenAsWritten(speak_words=len(words) // 2, chars_per_second=6.0)
    report = run_dub(tmp_path, [line, PLAIN], provider)
    first = report["cues"][0]
    assert first["status"] == "failed", first
    assert any("spoke" in w and "% of" in w for w in report["warnings"]), report["warnings"]
    assert verify_dir(report["out_dir"])["ok"] is False


def test_the_coverage_floor_is_unchanged_and_documented():
    assert MIN_SPOKEN_COVERAGE == 0.75
    # a line of nothing but punctuation asks for nothing: it cannot fail on
    # coverage, and it cannot claim speech either
    assert spoken_coverage("...", []) == 1.0
    assert cue_audio_problem("...", 0) != ""


# --------------------------------------------------------------------------
# The same defect, against the real service, so it cannot come back silently
# --------------------------------------------------------------------------

LIVE = pytest.mark.skipif(os.environ.get("RUN_LIVE_TTS") != "1",
                          reason="set RUN_LIVE_TTS=1 to hit the live voice service")


@LIVE
def test_live_punctuation_heavy_arabic_passes(tmp_path):
    """The reviewer's two failing lines, spoken by the real voice, end to end."""
    from tts_engine.privacy import require_consent
    from tts_engine.providers.edge import EdgeProvider

    lines = ["لا، لا، لا، لا...", "أنا... مش... عارف... بصراحة... كده"]
    # roomy slots: this test is about coverage, not about fitting a tight slot
    src = tmp_path / "in.srt"
    src.write_text("1\n00:00:00,300 --> 00:00:04,000\n" + lines[0] +
                   "\n\n2\n00:00:04,300 --> 00:00:09,000\n" + lines[1] + "\n",
                   encoding="utf-8")
    opts = DubOptions(voice="ar-EG-SalmaNeural", out_dir=str(tmp_path / "out"),
                      provider="edge", language="ar")
    provider = EdgeProvider()
    require_consent(provider, affirmed_this_run=True)  # RUN_LIVE_TTS=1 is the opt-in
    report = asyncio.run(dub_file(str(src), opts, provider))
    assert report["totals"]["failed"] == 0, report["warnings"]
    # fitted or slightly compressed are both fine here; what must not appear is
    # a coverage failure on a line the voice spoke in full
    assert all(c["status"] in ("ok", "compressed") for c in report["cues"]), \
        [c["status"] for c in report["cues"]]
    assert not any("spoke" in w for w in report["warnings"]), report["warnings"]
    assert verify_dir(report["out_dir"])["ok"] is True
