import json, pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from line_quality_engine.line_quality import LineCue, analyze
from line_quality_engine.line_quality_io import (
    SubtitleIOError, format_subtitles, main, parse_subtitles, read_subtitles,
    with_source, write_subtitles)

SRT = ("1\n00:00:00,000 --> 00:00:02,000\nمرحبا بالعالم\n\n"
       "2\n00:00:02,200 --> 00:00:04,200\nهذا سطر ثانٍ\nسطر تابع\n")
VTT = ("WEBVTT\n\nNOTE تعليق\nلا يظهر\n\ncue-1\n"
       "00:00.000 --> 00:02.000 align:start\n<v متكلم>مرحبا</v>\n\n"
       "00:02.200 --> 00:04.200\nالثاني\n")


def test_srt_and_vtt_parse_and_roundtrip():
    cues = parse_subtitles(SRT)
    assert [(c.start, c.end) for c in cues] == [(0.0, 2.0), (2.2, 4.2)]
    assert cues[1].text == "هذا سطر ثانٍ\nسطر تابع"
    assert parse_subtitles(format_subtitles(cues, "srt")) == cues
    vtt = parse_subtitles(VTT)
    assert len(vtt) == 2 and vtt[0].text == "<v متكلم>مرحبا</v>"
    assert parse_subtitles(format_subtitles(vtt, "vtt"), "vtt") == vtt
    # BOM + CRLF from a Windows editor must not break parsing
    assert parse_subtitles("\ufeff" + SRT.replace("\n", "\r\n")) == cues


def test_malformed_refuses_by_name_not_guess():
    for bad, code in [("", "empty_subtitle_file"),
                      ("hello\nworld\n", "parse_error"),
                      ("1\n00:00:00,000 --> 00:00:02,000\n\n", "parse_error"),
                      ("WEBVTTX\n", "parse_error")]:
        try:
            parse_subtitles(bad, "srt")
            assert False, bad
        except SubtitleIOError as e:
            assert code in str(e), (bad, e)
    try:
        parse_subtitles("00:00.000 --> 00:02.000\nx\n", "vtt")
        assert False
    except SubtitleIOError as e:
        assert "missing_webvtt_header" in str(e)


def test_file_errors_named(tmp_path):
    p = tmp_path / "x.ass"; p.write_text(SRT, encoding="utf-8")
    try:
        read_subtitles(p); assert False
    except SubtitleIOError as e:
        assert "unsupported_format" in str(e)
    p = tmp_path / "x.srt"; p.write_bytes(b"1\n00:00:00,000 --> 00:00:02,000\n\xff\xfe\n")
    try:
        read_subtitles(p); assert False
    except SubtitleIOError as e:
        assert "invalid_encoding" in str(e)
    try:
        read_subtitles(tmp_path / "missing.srt"); assert False
    except SubtitleIOError as e:
        assert "unreadable_file" in str(e)


def test_source_alignment_mismatch_refused():
    cues = parse_subtitles(SRT)
    joined = with_source(cues, parse_subtitles(SRT))
    assert joined[0].source_text == cues[0].text
    try:
        with_source(cues, cues[:1]); assert False
    except SubtitleIOError as e:
        assert "source_cue_count_mismatch" in str(e)


def test_cli_check_json_exit_codes(tmp_path, capsys):
    clean = tmp_path / "clean.srt"; clean.write_text(SRT, encoding="utf-8")
    assert main(["check", str(clean), "--lang", "ar", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["cue_count"] == 2 and data["counts"]["error"] == 0
    bad = tmp_path / "bad.srt"
    bad.write_text("1\n00:00:02,000 --> 00:00:01,000\nمقلوب\n", encoding="utf-8")
    assert main(["check", str(bad), "--lang", "ar"]) == 1
    capsys.readouterr()
    assert main(["check", str(clean), "--lang", "pt-PT"]) == 2
    assert "unsupported_language" in capsys.readouterr().err
    assert main(["languages"]) == 0
    assert len(capsys.readouterr().out.strip().splitlines()) == 20


def test_cli_apply_explicit_only_input_untouched(tmp_path, capsys):
    src = tmp_path / "in.srt"
    long_text = "هذا سطر طويل جدًا يتجاوز الحد المسموح به على الشاشة بالتأكيد نعم"
    src.write_text(f"1\n00:00:00,000 --> 00:00:04,000\n{long_text}\n",
                   encoding="utf-8")
    before = src.read_bytes()
    report = analyze(read_subtitles(src), language="ar")
    rewrap = [s for s in report.suggestions if s.code == "rewrap"]
    assert rewrap, [s.code for s in report.suggestions]
    out = tmp_path / "out.vtt"
    assert main(["apply", str(src), "--lang", "ar",
                 "--approve", rewrap[0].id, "--out", str(out)]) == 0
    capsys.readouterr()
    assert src.read_bytes() == before          # input never overwritten
    fixed = read_subtitles(out)
    assert "\n" in fixed[0].text               # rewrap actually applied
    # unknown id and output==input both refuse by name, exit 2
    assert main(["apply", str(src), "--approve", "nope",
                 "--out", str(tmp_path / "o.srt")]) == 2
    assert "unknown_suggestion_ids" in capsys.readouterr().err
    assert main(["apply", str(src), "--approve", rewrap[0].id,
                 "--out", str(src)]) == 2
    assert "output_equals_input" in capsys.readouterr().err
    assert src.read_bytes() == before


def test_write_read_roundtrip_all_program_languages(tmp_path):
    from line_quality_engine.line_quality import supported_languages
    for lang in supported_languages():
        cues = [LineCue(0, 2, "x", language=lang["tag"])]
        p = tmp_path / f"{lang['tag']}.srt"
        write_subtitles(cues, p)
        assert read_subtitles(p)[0].text == "x"
