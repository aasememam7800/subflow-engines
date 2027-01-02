"""Adversarial round 2: Arabic panel layer, CLI apply path, contract.

Break-the-declaration cases the first round did not probe: a review-only
suggestion approved through CLI/contract must refuse like the panel does
(not write an identical file claiming it applied), a stale report applied
directly to edited cues must refuse (ids bind exact cue content), corrupt
options/config/cue shapes refuse by name instead of crashing or silently
using generic limits, and the panel must render invalid timing and mixed
direction honestly instead of crashing or lying. — سراج
"""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from line_quality_engine.contract import run  # noqa: E402
from line_quality_engine.line_quality import (  # noqa: E402
    LineCue, QualityConfig, analyze, apply_approved, visible_text)
from line_quality_engine.line_quality_io import (  # noqa: E402
    SubtitleIOError, format_subtitles, main, parse_subtitles)
from line_quality_engine.line_quality_ui import (  # noqa: E402
    PanelSession, format_time, text_direction)

LONG = " ".join(["word"] * 30)
DUP_SRT = ("1\n00:00:00,000 --> 00:00:02,000\nsame line here\n\n"
           "2\n00:00:02,500 --> 00:00:04,500\nsame line here\n")


def _review_id(cues):
    rep = analyze(cues, language="en")
    return rep, [s.id for s in rep.suggestions
                 if s.code == "review_duplicate"][0]


def test_review_only_approval_refused_on_every_surface(tmp_path, capsys):
    cues = parse_subtitles(DUP_SRT, "srt")
    rep, rid = _review_id(cues)
    try:
        apply_approved(cues, rep, {rid})
        raise AssertionError("review-only applied directly")
    except ValueError as e:
        assert "review_only_not_applyable" in str(e)
    src = tmp_path / "dup.srt"
    src.write_text(DUP_SRT, encoding="utf-8")
    out = tmp_path / "out.srt"
    assert main(["apply", str(src), "--lang", "en", "--approve", rid,
                 "--out", str(out)]) == 2
    assert "review_only_not_applyable" in capsys.readouterr().err
    assert not out.exists()
    r = run({"job_id": "j", "operation": "apply",
             "inputs": [{"kind": "subtitles", "path": str(src)}],
             "state_dir": str(tmp_path),
             "outputs_dir": str(tmp_path / "o"),
             "options": {"language": "en", "approve": [rid]}})
    assert r["status"] == "failed"
    assert r["errors"][0]["code"] == "review_only_not_applyable"
    assert not (tmp_path / "o" / "fixed.srt").exists()


def test_stale_report_refused_on_edited_or_shorter_cues():
    cues = [LineCue(1, 9, LONG)]
    rep = analyze(cues, language="en")
    sid = [s.id for s in rep.suggestions if s.proposed_cues][0]
    edited = [LineCue(1, 9, "user edited this line completely since")]
    for current in (edited, []):
        try:
            apply_approved(current, rep, {sid})
            raise AssertionError("stale report applied")
        except ValueError as e:
            assert "unknown_suggestion_ids" in str(e)
    # unknown ids of mixed types refuse by name, never crash sorting
    try:
        apply_approved(cues, rep, {1, "x"})
        raise AssertionError("unknown ids accepted")
    except ValueError as e:
        assert "unknown_suggestion_ids" in str(e)


def test_duplicate_approval_id_counted_once(tmp_path, capsys):
    src = tmp_path / "long.srt"
    src.write_text(f"1\n00:00:01,000 --> 00:00:09,000\n{LONG}\n",
                   encoding="utf-8")
    rep = analyze(parse_subtitles(src.read_text(), "srt"), language="en")
    sid = [s.id for s in rep.suggestions if s.proposed_cues][0]
    assert main(["apply", str(src), "--lang", "en", "--approve", sid, sid,
                 "--out", str(tmp_path / "out.srt")]) == 0
    assert "طُبق 1 اقتراحًا" in capsys.readouterr().out


def test_panel_time_label_never_sixty_seconds_or_crash():
    assert format_time(59.9999) == "01:00.000"
    assert format_time(119.9996) == "02:00.000"
    assert format_time(float("inf")) == "--:--.---"
    assert format_time(float("nan")) == "--:--.---"
    assert format_time(-61.5) == "-01:01.500"
    s = PanelSession([LineCue(float("inf"), float("inf"), "hi",
                              confidence=.9)])
    p = s.panel()                      # invalid timing shows, never crashes
    assert p.verdict == "has_errors" and "--:--.---" in p.rows[0].time_label


def test_direction_is_first_strong_character_of_visible_text():
    assert text_direction("Hello مرحبا بالعالم هذا سطر عربي") == "ltr"
    assert text_direction("مرحبا Hello world this is English") == "rtl"
    assert text_direction("123 مرحبا بالعالم") == "rtl"
    assert text_direction("<i>hello</i> مرحبا بالعالم") == "ltr"
    assert text_direction("{\\an8}مرحبا بالعالم hello") == "rtl"


def test_inequality_signs_are_text_not_markup():
    text = "5 < 10 and 10 > 5 and this line is quite long indeed yes"
    assert "10 and 10" in visible_text(text)
    rep = analyze([LineCue(0, 4, text, confidence=.9)], language="en")
    codes = [s.code for s in rep.suggestions]
    assert "rewrap" in codes and "review_rewrap_markup" not in codes


def test_corrupt_config_refused_by_name_not_crash_or_silent():
    long_cue = [LineCue(0, 9, LONG, confidence=.9)]
    for cfg in (QualityConfig(max_cps="20"),
                QualityConfig(max_chars_per_line=None),
                QualityConfig(max_chars_per_line=42.5),
                QualityConfig(max_chars_per_line=True),
                QualityConfig(max_lines=2.5),
                QualityConfig(flat_min_lines=2.5),
                QualityConfig(min_duration=0),   # split divided by it
                QualityConfig(min_duration=0, max_duration=0),
                QualityConfig(max_cps=float("inf")),
                {"max_cps": -1}):
        try:
            analyze(long_cue, config=cfg)
            raise AssertionError(f"corrupt config accepted: {cfg!r}")
        except ValueError as e:
            assert "invalid_config" in str(e), cfg


def test_cue_without_timing_or_wrong_types_refused_by_name():
    for cue in (LineCue(None, 2, "hi"), LineCue(0, None, "hi"),
                LineCue("0", 2, "hi"), LineCue(True, 2, "hi"),
                LineCue(0, 2, None), LineCue(0, 2, b"hi"),
                LineCue(0, 2, "hi", confidence="high"),
                LineCue(0, 2, "hi", source_text=5)):
        try:
            analyze([cue])
            raise AssertionError(f"corrupt cue accepted: {cue!r}")
        except ValueError as e:
            assert "invalid_cue" in str(e), cue
    # a generator is materialised, never silently analysed as empty
    rep = analyze(iter([LineCue(0, 2, "hi", confidence=.9)]))
    assert len(rep.metrics) == 1


def test_contract_corrupt_options_and_shapes_refuse_by_name(tmp_path):
    src = tmp_path / "in.srt"
    src.write_text("1\n00:00:00,000 --> 00:00:02,000\nHello\n",
                   encoding="utf-8")
    base = {"job_id": "j", "operation": "check",
            "inputs": [{"kind": "subtitles", "path": str(src)}],
            "state_dir": str(tmp_path),
            "outputs_dir": str(tmp_path / "o"),
            "options": {"language": "en"}}
    cases = [
        ({"options": {"languge": "en"}}, "options_shape"),   # typo key
        ({"options": {"language": "en", "max_cps": -5}}, "options_shape"),
        ({"options": {"language": ""}}, "options_shape"),
        ({"outputs_dir": 456}, "outputs_dir_missing"),
        ({"state_dir": 123}, "state_location_missing"),
        ({"job_id": {"x": 1}}, "job_shape"),
    ]
    for mut, code in cases:
        job = dict(base)
        job.update(mut)
        r = run(job)
        assert r["status"] == "failed" and r["errors"][0]["code"] == code, \
            (mut, r)


def test_empty_language_tag_refused_not_generic(tmp_path, capsys):
    src = tmp_path / "in.srt"
    src.write_text("1\n00:00:00,000 --> 00:00:02,000\nHello\n",
                   encoding="utf-8")
    assert main(["check", str(src), "--lang", ""]) == 2
    assert "unsupported_language" in capsys.readouterr().err
    try:
        analyze([LineCue(0, 2, "hi", language="")])
        raise AssertionError("empty cue language accepted as unset")
    except ValueError as e:
        assert "unsupported_language" in str(e)


def test_panel_empty_apply_preserves_decisions_and_empty_state():
    s = PanelSession([LineCue(0, 2, "سطر سليم", confidence=.95),
                      LineCue(1.5, 3, "متداخل", confidence=.9)])
    sid = [x.id for x in s.report.suggestions
           if x.code == "shift_after_previous"][0]
    s.decide(sid, "rejected")
    assert s.apply(s.cues)[1].start == 1.5
    assert s.decisions[sid] == "rejected"   # empty apply loses nothing
    empty = PanelSession([]).panel()
    assert empty.cues_total == 0
    assert "لا سطور" in empty.empty_state_ar
    assert "للفلتر" not in empty.empty_state_ar


def test_panel_view_mutation_does_not_corrupt_session():
    s = PanelSession([LineCue(0, 2, "hi", confidence=.9)])
    p = s.panel()
    p.counts["error"] = 999
    p.rows[0].metrics["chars"] = 999
    fresh = s.panel()
    assert fresh.counts["error"] == 0 and fresh.rows[0].metrics["chars"] == 2


def test_writer_refuses_unwritable_cue_instead_of_clamp_or_corrupt():
    for cue in (LineCue(-1, 2, "hi"), LineCue(float("inf"), 2, "hi"),
                LineCue(0, float("nan"), "hi"), LineCue(2, 1, "hi"),
                LineCue(0, 2, ""), LineCue(0, 2, "line1\n\nline2"),
                LineCue(0, 2, "line1\rline2")):
        try:
            format_subtitles([cue], "srt")
            raise AssertionError(f"unwritable cue written: {cue!r}")
        except SubtitleIOError as e:
            assert "unwritable_cue" in str(e), cue
