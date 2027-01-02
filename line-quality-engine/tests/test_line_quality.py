import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from line_quality_engine.line_quality import LineCue, QualityConfig, analyze, apply_approved

def codes(r): return {i.code for i in r.issues}

def test_clean_lines_no_errors():
    r = analyze([LineCue(0, 2, "مرحبا بالعالم", confidence=.95),
                 LineCue(2.2, 4.2, "هذا سطر ثانٍ", confidence=.9)])
    assert r.counts["error"] == 0 and r.counts["warning"] == 0 and r.score == 100

def test_long_line_and_fast_reading_with_rewrap_suggestion():
    text = "هذا سطر طويل جدًا يتجاوز الحد المسموح به على الشاشة بالتأكيد نعم"
    r = analyze([LineCue(0, 1, text, confidence=.9)])
    assert {"line_too_long", "reading_too_fast"} <= codes(r)
    assert any(s.code == "rewrap" and s.requires_review for s in r.suggestions)

def test_timing_overlap_gap_and_large_gap():
    r = analyze([LineCue(0, 2, "أ", confidence=.9),
                 LineCue(1.5, 3, "ب", confidence=.9),
                 LineCue(3.02, 4, "ج", confidence=.9),
                 LineCue(10, 11, "د", confidence=.9)], QualityConfig(large_gap=4.0))
    assert {"overlap", "gap_too_small", "large_gap"} <= codes(r)

def test_invalid_and_short_duration():
    r = analyze([LineCue(2, 1, "x", confidence=.9), LineCue(3, 3.2, "y", confidence=.9)])
    assert {"invalid_timing", "too_short"} <= codes(r)

def test_repetition_and_flat_and_low_confidence():
    r = analyze([LineCue(0, 2, "نفس الجملة هنا", confidence=.5),
                 LineCue(2.2, 4.2, "نفس الجملة هنا", confidence=.5),
                 LineCue(4.4, 6.4, "جملة مختلفة تمامًا", confidence=.5)])
    assert {"repeated_line", "flat_confidence", "low_confidence"} <= codes(r)

def test_incomplete_translation_variants():
    r = analyze([
        LineCue(0, 2, "", source_text="Hello world this is long", confidence=.9),
        LineCue(2.2, 4.2, "Hello world", source_text="Hello world", confidence=.9),
        LineCue(4.4, 6.4, "قصير", source_text="a very long source sentence here", confidence=.9),
        LineCue(6.6, 8.6, "عندي 3 كتب", source_text="I have 5 books", confidence=.9),
    ])
    assert {"translation_missing", "translation_identical",
            "translation_too_short", "numbers_mismatch"} <= codes(r)

def test_unmeasured_confidence_is_info_not_silent():
    r = analyze([LineCue(0, 2, "سطر")])
    assert "confidence_unmeasured" in codes(r) and r.counts["error"] == 0

def test_suggestions_never_apply_without_approval():
    cues = [LineCue(0, 2, "أ", confidence=.9), LineCue(1.5, 3, "ب", confidence=.9)]
    r = analyze(cues)
    assert apply_approved(cues, r, set()) == cues
    sid = [s.id for s in r.suggestions if s.code == "shift_after_previous"][0]
    fixed = apply_approved(cues, r, {sid})
    assert fixed[1].start > cues[0].end
    try:
        apply_approved(cues, r, {"9:nope"}); assert False
    except ValueError:
        pass

def test_calibrated_no_flood_on_real_style():
    # contiguous cues (gap=0), sparse dialogue, imported file with no
    # confidence: normal published style, must not flood warnings/score
    cues = [LineCue(0, 2, "سطر أول"), LineCue(2, 4, "سطر ثانٍ"),
            LineCue(30, 32, "بعد صمت طويل")]
    r = analyze(cues)
    assert r.counts["warning"] == 0 and r.counts["error"] == 0 and r.score == 100
    unmeasured = [i for i in r.issues if i.code == "confidence_unmeasured"]
    assert len(unmeasured) == 1 and unmeasured[0].cue_index == -1
    assert "large_gap" not in codes(r) and "gap_too_small" not in codes(r)

def test_mixed_confidence_names_unmeasured_cues():
    r = analyze([LineCue(0, 2, "أ", confidence=.9), LineCue(2.2, 4, "ب")])
    unmeasured = [i for i in r.issues if i.code == "confidence_unmeasured"]
    assert len(unmeasured) == 1 and unmeasured[0].cue_index == 1


def test_markup_and_tashkeel_do_not_inflate_reading_metrics():
    plain = "مرحبا بالعالم هذا سطر"
    decorated = "<i>{\\an8}مَرْحَبًا بِالْعَالَمِ هٰذَا سَطْر</i>"
    r = analyze([LineCue(0, 2, decorated, confidence=.9)])
    assert r.metrics[0]["chars"] == len(plain)
    assert "line_too_long" not in codes(r) and "reading_too_fast" not in codes(r)
    assert analyze([LineCue(0, 2, "<i></i>", confidence=.9)]).counts["error"] >= 1

def test_arabic_indic_digits_match_source_numbers():
    r = analyze([LineCue(0, 3, "عندي ٣ كتب و٥ أقلام", source_text="I have 3 books and 5 pens", confidence=.9)])
    assert "numbers_mismatch" not in codes(r)

def test_balanced_rewrap_never_breaks_line_limit():
    text = "كلمة " * 14
    r = analyze([LineCue(0, 9, text.strip(), confidence=.9)])
    rewraps = [s for s in r.suggestions if s.code == "rewrap"]
    assert rewraps and len(rewraps[0].proposed_text.split("\n")) <= 2
    assert max(len(x) for x in rewraps[0].proposed_text.split("\n")) <= 42

def test_markup_long_line_is_review_only_not_auto_rewrap():
    text = "<i>" + ("كلمة طويلة " * 8) + "</i>"
    r = analyze([LineCue(0, 9, text.strip(), confidence=.9)])
    assert not any(s.code == "rewrap" for s in r.suggestions)
    assert any(s.code == "review_rewrap_markup" and s.proposed_text is None for s in r.suggestions)

def test_short_and_fast_fixes_agree_instead_of_conflicting():
    # a flashing, too-fast cue gets one timing target from both fixes:
    # approving both writes identical values, never a set-order coin flip
    cues = [LineCue(0, 0.4, "سطر طويل يحتاج وقتًا أطول للقراءة هنا الآن", confidence=.9),
            LineCue(5, 7, "التالي", confidence=.9)]
    r = analyze(cues)
    ends = {s.proposed_end for s in r.suggestions if s.proposed_end is not None}
    ids = {s.id for s in r.suggestions if s.proposed_end is not None}
    assert len(ids) >= 2 and len(ends) == 1, (ids, ends)
    out = apply_approved(cues, r, ids)
    assert out[0].end - out[0].start >= 0.8

if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn(); print("ok", name)
