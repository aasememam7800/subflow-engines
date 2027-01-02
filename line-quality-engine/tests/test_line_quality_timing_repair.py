import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from line_quality_engine.line_quality import (
    LANGUAGE_PROFILES, LineCue, analyze, apply_approved)

def codes(r): return {i.code for i in r.issues}
def sugg(r, code): return [s for s in r.suggestions if s.code == code]

def test_fast_cue_fixed_from_room_before_all_twenty_languages():
    assert len(LANGUAGE_PROFILES) == 20
    for tag, prof in LANGUAGE_PROFILES.items():
        chars = int(prof.max_cps * 2)  # needs 2s, has 1s
        cues = [LineCue(0, 1.5, "x", confidence=.9),
                LineCue(3, 4, "a" * chars, confidence=.9),
                LineCue(4.05, 7, "next", confidence=.9)]  # no room after
        r = analyze(cues, language=tag)
        s = sugg(r, "extend_for_reading")
        assert s and s[0].cue_index == 1, tag
        assert s[0].proposed_start == 2.0 and s[0].proposed_end is None, tag
        assert "قبل السطر" in s[0].description_ar, tag
        out = apply_approved(cues, r, {s[0].id})
        assert out[1].start - out[0].end >= 0.08, tag  # min gap kept
        assert chars / (out[1].end - out[1].start) <= prof.max_cps + 1e-9, tag

def test_flash_cue_extended_both_sides_and_agrees_with_reading_fix():
    cues = [LineCue(0, 1.0, "x", confidence=.9),
            LineCue(2, 2.5, "a" * 16, confidence=.9),   # 0.5s, 32 cps
            LineCue(2.68, 6, "next", confidence=.9)]    # 0.1s room after
    r = analyze(cues, language="en")
    ext, read = sugg(r, "extend_duration"), sugg(r, "extend_for_reading")
    assert ext and read
    # both fixes write identical values: approving both never conflicts
    assert (ext[0].proposed_start, ext[0].proposed_end) == \
           (read[0].proposed_start, read[0].proposed_end)
    out = apply_approved(cues, r, {ext[0].id, read[0].id})
    assert out[1].end - out[1].start >= 0.8
    assert out[1].start - out[0].end >= 0.08
    assert out[2].start - out[1].end >= 0.08

def test_partial_extension_is_named_partial_and_capped():
    cues = [LineCue(0, 1.9, "x", confidence=.9),
            LineCue(2, 3, "a" * 400, confidence=.9),  # needs 20s at 20cps
            LineCue(3.5, 7, "next", confidence=.9)]
    r = analyze(cues, language="en")
    s = sugg(r, "extend_for_reading")
    assert s and "جزئي" in s[0].description_ar
    assert sugg(r, "shorten_or_split")  # partial never sold as the fix
    out = apply_approved(cues, r, {s[0].id})
    assert out[1].end - out[1].start <= 7.0  # max_duration cap
    assert out[2].start - out[1].end >= 0.08

def test_no_room_anywhere_no_fake_extension():
    cues = [LineCue(0, 2, "x", confidence=.9),
            LineCue(2, 3, "a" * 40, confidence=.9),
            LineCue(3, 6, "next", confidence=.9)]
    r = analyze(cues, language="en")
    assert not sugg(r, "extend_for_reading")
    assert sugg(r, "shorten_or_split")

def test_gap_too_small_shift_fix_and_refusal():
    cues = [LineCue(0, 2, "first", confidence=.9),
            LineCue(2.04, 5, "second line", confidence=.9)]
    r = analyze(cues, language="en")
    assert "gap_too_small" in codes(r)
    s = sugg(r, "shift_for_min_gap")
    assert s and s[0].proposed_start == 2.08
    out = apply_approved(cues, r, {s[0].id})
    assert out[1].start - out[0].end >= 0.08
    # shifting would leave a flashing cue: review only, no write
    tight = [LineCue(0, 2, "first", confidence=.9),
             LineCue(2.04, 2.86, "second", confidence=.9)]
    r2 = analyze(tight, language="en")
    assert not sugg(r2, "shift_for_min_gap")
    assert sugg(r2, "review_min_gap")

def test_out_of_order_named_distinct_from_overlap():
    cues = [LineCue(5, 8, "later first", confidence=.9),
            LineCue(2, 4, "earlier second", confidence=.9)]
    r = analyze(cues, language="en")
    assert "out_of_order" in codes(r)
    s = sugg(r, "review_sort_order")
    assert s and s[0].proposed_start is None and s[0].proposed_cues is None

def test_unbalanced_markup_and_bidi_override_named():
    cues = [LineCue(0, 3, "<i>never closed", confidence=.9),
            LineCue(4, 7, "<i>fine</i> and <b>ok</b>", confidence=.9),
            LineCue(8, 11, "{\\pos(10,10)unclosed override", confidence=.9),
            LineCue(12, 15, "text\u202ewith override", confidence=.9)]
    r = analyze(cues, language="en")
    bad = {i.cue_index for i in r.issues if i.code == "unbalanced_markup"}
    assert bad == {0, 2}
    assert {i.cue_index for i in r.issues if i.code == "bidi_override"} == {3}
    for s in sugg(r, "review_markup") + sugg(r, "review_bidi_override"):
        assert s.proposed_text is None  # review only, no auto repair
