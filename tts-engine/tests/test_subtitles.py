from tts_engine import subtitles
from tts_engine.models import Cue


SRT = """\ufeff1\r
00:00:01,000 --> 00:00:03,500\r
مرحبا بكم\r
في الاختبار\r
\r
2\r
00:00:04,000 --> 00:00:06,000\r
<i>Second</i> cue\r
"""

VTT = """WEBVTT

cue-one
00:01.000 --> 00:03.500 line:90%
first line

00:04.000 --> 00:06.000
second line
"""


def test_parse_srt_bom_crlf_multiline():
    cues = subtitles.parse_subtitles(SRT)
    assert len(cues) == 2
    assert cues[0].index == 1 and cues[0].start_ms == 1000 and cues[0].end_ms == 3500
    assert cues[0].text == "مرحبا بكم\nفي الاختبار"
    assert cues[1].index == 2 and cues[1].start_ms == 4000


def test_parse_without_blank_line_between_cues():
    text = "1\n00:00:01,000 --> 00:00:02,000\nfirst\n2\n00:00:03,000 --> 00:00:04,000\nsecond\n"
    cues = subtitles.parse_subtitles(text)
    assert [c.text for c in cues] == ["first", "second"]
    assert [c.index for c in cues] == [1, 2]


def test_parse_vtt_short_timestamps_and_settings():
    cues = subtitles.parse_subtitles(VTT)
    assert len(cues) == 2
    assert cues[0].start_ms == 1000 and cues[0].end_ms == 3500
    assert cues[1].text == "second line"
    assert subtitles.detect_format(VTT) == "vtt"


def test_parse_keeps_numeric_text_when_it_is_the_only_line():
    cues = subtitles.parse_subtitles("1\n00:00:01,000 --> 00:00:02,000\n1999\n")
    assert cues[0].text == "1999"


def test_parse_ignores_broken_timestamp():
    text = "1\n00:00:01,000 --> garbage\nhello\n\n2\n00:00:03,000 --> 00:00:04,000\nkept\n"
    cues = subtitles.parse_subtitles(text)
    assert [c.text for c in cues] == ["kept"]


def test_write_srt_round_trip():
    cues = [Cue(1, 0, 1500, "سطر أول"), Cue(2, 2000, 4000, "second line")]
    text = subtitles.write_srt(cues)
    again = subtitles.parse_subtitles(text)
    assert [(c.start_ms, c.end_ms, c.text) for c in again] == [(0, 1500, "سطر أول"), (2000, 4000, "second line")]


def test_strip_markup_removes_style_not_words():
    assert subtitles.strip_markup("<i>Second</i> cue {\\an8}with <b>markup</b>") == "Second cue with markup"


def test_wrap_text_two_lines():
    text = "a" * 18 + " " + "b" * 18 + " " + "c" * 18
    wrapped = subtitles.wrap_text(text, max_chars=40, max_lines=2)
    lines = wrapped.split("\n")
    assert len(lines) == 2
    assert wrapped.replace("\n", " ") == text
    assert max(len(line) for line in lines) <= 40


def test_wrap_breaks_a_word_longer_than_the_line():
    wrapped = subtitles.wrap_text("x" * 95, max_chars=40, max_lines=2)
    lines = wrapped.split("\n")
    assert all(len(line) <= 40 for line in lines)  # width is the hard limit
    assert wrapped.replace("\n", "") == "x" * 95  # no space inserted into the word


def test_wrap_never_exceeds_the_requested_width():
    text = " ".join(["alpha"] * 20)
    wrapped = subtitles.wrap_text(text, max_chars=20, max_lines=2)
    lines = wrapped.split("\n")
    assert all(len(line) <= 20 for line in lines)
    assert wrapped.replace("\n", " ") == text


def test_check_timeline_reports_overlap():
    cues = [Cue(1, 0, 2000, "a"), Cue(2, 1500, 3000, "b")]
    problems = subtitles.check_timeline(cues)
    assert any("overlaps" in p for p in problems)


def test_karaoke_vtt_has_inline_timestamps():
    cues = [Cue(1, 0, 1000, "one two")]
    from tts_engine.models import WordTiming
    words = {1: [WordTiming("one", 0, 400), WordTiming("two", 400, 500)]}
    vtt = subtitles.write_karaoke_vtt(cues, words)
    assert "<00:00:00.000>one" in vtt and "<00:00:00.400>two" in vtt
