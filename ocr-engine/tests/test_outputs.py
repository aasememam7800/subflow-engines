import json

from ocr_engine.pipeline import (OcrConfig, Reader as OcrEngine, format_timestamp,
                                 to_srt, to_tsv, to_vtt)
from ocr_engine.types import Cue, OcrResult


def _result():
    return OcrResult(source="x", kind="video", lang="eng", text="one\ntwo",
                     cues=[Cue(0.0, 1.25, "one", 90.0, 3), Cue(61.5, 62.0, "two", 80.0, 2)])


def test_timestamp_format_and_rounding():
    assert format_timestamp(0) == "00:00:00,000"
    assert format_timestamp(1.2345) == "00:00:01,234"
    assert format_timestamp(3661.5) == "01:01:01,500"
    assert format_timestamp(1.5, ".") == "00:00:01.500"


def test_srt_structure():
    srt = to_srt(_result())
    blocks = srt.strip().split("\n\n")
    assert blocks[0].startswith("1\n00:00:00,000 --> 00:00:01,250\none")
    assert blocks[1].startswith("2\n00:01:01,500 --> 00:01:02,000\ntwo")


def test_vtt_starts_with_header_and_uses_dots():
    vtt = to_vtt(_result())
    assert vtt.startswith("WEBVTT")
    assert "00:00:00.000 --> 00:00:01.250" in vtt


def test_tsv_has_one_row_per_line(engine_en, sample):
    result = engine_en.image(sample("latin", "clean")["file"])
    tsv = to_tsv(result)
    header, *rows = tsv.strip().split("\n")
    assert header.split("\t") == ["page", "line", "conf", "left", "top", "width", "height", "text"]
    assert len(rows) == len(result.pages[0].lines)


def test_json_contains_boxes_and_confidence(engine_en, sample):
    payload = engine_en.image(sample("latin", "clean")["file"]).to_dict()
    json.dumps(payload)  # must be serialisable
    assert payload["pages"][0]["lines"][0]["words"][0]["bbox"]
    assert payload["engine"]["name"] == "ocr"


def test_min_conf_filters_lines(engine_en, sample):
    path = sample("latin", "clean")["file"]
    loose = engine_en.image(path)
    strict = OcrEngine(OcrConfig(lang="eng", min_conf=99.5)).image(path)
    # the floor has to change the answer, or the test proves nothing
    assert strict.text != loose.text, (strict.text, loose.text)
    lenient = OcrEngine(OcrConfig(lang="eng", min_conf=0)).image(path)
    assert len(strict.text) <= len(lenient.text)
