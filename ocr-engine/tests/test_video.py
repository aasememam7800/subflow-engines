import pytest

from ocr_engine.pipeline import OcrConfig, Reader as OcrEngine, to_srt
from ocr_engine.text import similarity

from .conftest import AR_CUES, EN_CUES


@pytest.fixture(scope="module")
def video_engine():
    return OcrEngine(OcrConfig(lang="eng", band=("bottom", 0.30), video_psm=0, workers=2))


def test_english_cues_are_recovered_with_timings(video_engine, video_en):
    result = video_engine.video(str(video_en), fps=2)
    assert len(result.cues) == len(EN_CUES), [c.to_dict() for c in result.cues]
    for cue, (start, _end, text) in zip(result.cues, EN_CUES):
        assert similarity(cue.text, text) > 0.85, cue.text
        assert abs(cue.start - start) <= 0.7, (cue.start, start)
    assert result.engine["frames_read"] == 20


def test_arabic_cues_are_recovered(video_en, video_ar):
    from tests.helpers import require_langs
    require_langs("ara")
    engine = OcrEngine(OcrConfig(lang="ara+eng", band=("bottom", 0.30)))
    result = engine.video(str(video_ar), fps=2)
    assert len(result.cues) == len(AR_CUES), [c.to_dict() for c in result.cues]
    for cue, (start, _end, text) in zip(result.cues, AR_CUES):
        assert similarity(cue.text, text) > 0.75, cue.text
        assert abs(cue.start - start) <= 0.7


def test_srt_from_video_is_valid(video_engine, video_en):
    srt = to_srt(video_engine.video(str(video_en), fps=2))
    assert "-->" in srt
    assert srt.strip().split("\n")[0] == "1"


def test_no_text_video_yields_no_cues(tmp_path):
    from tools.make_video import build
    path = build(tmp_path / "silent.mp4", [], duration=3.0, fps=5)
    result = OcrEngine(OcrConfig(lang="eng")).video(str(path), fps=1)
    assert result.cues == []
    assert result.warnings
