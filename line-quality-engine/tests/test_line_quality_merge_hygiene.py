import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from line_quality_engine.line_quality import (
    LineCue, analyze, apply_approved)
from line_quality_engine.line_quality_ui import PanelSession

def codes(r): return {i.code for i in r.issues}
def sugg(r, code): return [s for s in r.suggestions if s.code == code]

def test_merge_flash_cue_with_neighbour_actual():
    cues = [LineCue(0, 0.5, "hello", confidence=.9),
            LineCue(0.5, 3, "world today", confidence=.8)]
    r = analyze(cues, language="en")
    assert "mergeable_short_cues" in codes(r)
    m = sugg(r, "merge_cues")
    assert m and m[0].consumed_cue_index == 1
    out = apply_approved(cues, r, {m[0].id})
    assert len(out) == 1
    assert (out[0].start, out[0].end, out[0].text) == (0, 3, "hello world today")
    assert out[0].confidence == .8  # min, never invented

def test_merge_all_twenty_languages():
    short = {"ar": "مرحبا", "en": "hello", "fr": "salut", "tr": "selam",
             "ur": "سلام", "hi": "नमस्ते", "id": "halo", "ms": "halo",
             "es": "hola", "pt-BR": "olá", "de": "hallo", "it": "ciao",
             "fa": "سلام", "bn": "হ্যালো", "vi": "chào", "ru": "привет",
             "uk": "привіт", "zh": "你好", "ja": "こんにちは", "ko": "안녕"}
    assert len(short) == 20
    for tag, word in short.items():
        cues = [LineCue(0, 0.5, word, confidence=.9),
                LineCue(0.5, 4, word + word, confidence=.9)]
        r = analyze(cues, language=tag)
        assert sugg(r, "merge_cues"), tag

def test_merge_refusals():
    base = [LineCue(0, 0.5, "hello", confidence=.9),
            LineCue(0.5, 3, "world today", confidence=.9)]
    # neither cue flashing: published style, no flood
    slow = [LineCue(0, 2, "hello", confidence=.9),
            LineCue(2, 5, "world today", confidence=.9)]
    assert not sugg(analyze(slow, language="en"), "merge_cues")
    # different speakers / dialogue dash / markup / duplicate / SDH
    variants = [
        [LineCue(0, .5, "hello", speaker="A", confidence=.9),
         LineCue(.5, 3, "world today", speaker="B", confidence=.9)],
        [LineCue(0, .5, "- hello", confidence=.9),
         LineCue(.5, 3, "- world today", confidence=.9)],
        [LineCue(0, .5, "<i>hello</i>", confidence=.9),
         LineCue(.5, 3, "world today", confidence=.9)],
        [LineCue(0, .5, "hello world", confidence=.9),
         LineCue(.5, 3, "hello world", confidence=.9)],
        [LineCue(0, .5, "[music]", confidence=.9),
         LineCue(.5, 3, "world today", confidence=.9)],
        # combined reading speed would itself warn
        [LineCue(0, .5, "a very long sentence here now", confidence=.9),
         LineCue(.5, 1.0, "and another long sentence too", confidence=.9)],
        # partial source alignment must not be lost
        [LineCue(0, .5, "hello", source_text="hola", confidence=.9),
         LineCue(.5, 3, "world today", confidence=.9)],
    ]
    for cues in variants:
        assert not sugg(analyze(cues, language="en"), "merge_cues"), cues
    assert sugg(analyze(base, language="en"), "merge_cues")

def test_merge_source_and_confidence_carried():
    cues = [LineCue(0, .5, "مرحبا", source_text="hello", confidence=.7),
            LineCue(.5, 3, "بالعالم اليوم", source_text="world today",
                    confidence=.9)]
    r = analyze(cues, language="ar")
    out = apply_approved(cues, r, {sugg(r, "merge_cues")[0].id})
    assert out[0].source_text == "hello world today"
    assert out[0].confidence == .7

def test_merge_conflicts_refused():
    cues = [LineCue(0, .5, "hello", confidence=.9),
            LineCue(.5, .9, "world", confidence=.9),
            LineCue(.9, 4, "today now please", confidence=.9)]
    r = analyze(cues, language="en")
    assert sugg(r, "merge_cues")
    ids = {s.id for s in sugg(r, "merge_cues")}
    if len(ids) > 1:  # overlapping merges (0-1 and 1-2)
        try:
            apply_approved(cues, r, ids)
            assert False, "overlapping merges must refuse"
        except ValueError as e:
            assert "conflicting_suggestions" in str(e)
    # panel: approving overlapping merge second is refused, stays pending
    ps = PanelSession(cues, language="en")
    merges = [s.id for s in ps.report.suggestions if s.code == "merge_cues"]
    ps.decide(merges[0], "approved")
    for other in merges[1:]:
        try:
            ps.decide(other, "approved")
            assert False
        except ValueError as e:
            assert "suggestion_conflict" in str(e)

def test_panel_merge_preview_and_stale_speaker():
    cues = [LineCue(0, .5, "hello", speaker="A", confidence=.9),
            LineCue(.5, 3, "world today", speaker="A", confidence=.9)]
    ps = PanelSession(cues, language="en")
    view = ps.panel().rows[0].suggestions[0]
    assert view.code == "merge_cues" and view.can_apply
    assert "world today" in view.before_text
    assert view.after_cues and view.after_cues[0]["text"] == "hello world today"
    ps.decide(view.id, "approved")
    changed = [LineCue(0, .5, "hello", speaker="B", confidence=.9), cues[1]]
    try:
        ps.apply(changed)
        assert False, "speaker change must stale the report"
    except ValueError as e:
        assert "stale_report" in str(e)

def test_unbalanced_brackets_named_apostrophe_not():
    r = analyze([LineCue(0, 5, "(dengkur", confidence=.9)], language="ms")
    assert "unbalanced_brackets" in codes(r)
    assert sugg(r, "review_brackets")[0].proposed_text is None
    ok = analyze([LineCue(0, 5, "c’est pas vrai (vraiment)",
                          confidence=.9)], language="fr")
    assert "unbalanced_brackets" not in codes(ok)
    ok2 = analyze([LineCue(0, 5, "「こんにちは」世界", confidence=.9)],
                  language="ja")
    assert "unbalanced_brackets" not in codes(ok2)

def test_broken_characters_named():
    for text in ("hello � world", "hello\x07world"):
        r = analyze([LineCue(0, 5, text, confidence=.9)], language="en")
        assert "broken_characters" in codes(r), repr(text)

def test_orphan_line_info_and_rewrap_fix():
    cue = LineCue(0, 6, "this is a fairly long first line here\nnow",
                  confidence=.9)
    r = analyze([cue], language="en")
    assert "orphan_line" in codes(r)
    rw = sugg(r, "rewrap")
    assert rw
    out = apply_approved([cue], r, {rw[0].id})
    lines = out[0].text.split("\n")
    assert not (len(lines) == 2 and len(lines[1].split()) == 1
                and len(lines[1]) <= 4)

def test_shift_suggestion_never_creates_invalid_cue():
    cues = [LineCue(0, 5, "first line here", confidence=.9),
            LineCue(4.9, 5.4, "second", confidence=.9)]
    r = analyze(cues, language="en")
    assert "overlap" in codes(r)
    assert not sugg(r, "shift_after_previous")  # would leave 0.32s
    assert sugg(r, "review_overlap")
    cues2 = [LineCue(0, 5, "first line here", confidence=.9),
             LineCue(4.9, 8, "second line here", confidence=.9)]
    r2 = analyze(cues2, language="en")
    assert sugg(r2, "shift_after_previous")

def test_rewrap_suggestion_always_fits():
    # one unbreakable long word: no rewrap that itself breaks the limit
    cue = LineCue(0, 6, "x" * 60, confidence=.9)
    r = analyze([cue], language="en")
    for s in sugg(r, "rewrap"):
        assert max(len(l) for l in s.proposed_text.split("\n")) <= 42
