import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from line_quality_engine.line_quality import (
    LANGUAGE_PROFILES, LINE_END_FUNCTION_WORDS, LineCue, analyze,
    apply_approved)

def codes(r): return {i.code for i in r.issues}
def sugg(r, code): return [s for s in r.suggestions if s.code == code]

def test_excessive_punctuation_proposed_fix_all_languages():
    for tag in LANGUAGE_PROFILES:
        cues = [LineCue(0, 3, "word!!!! wait....", confidence=.9)]
        r = analyze(cues, language=tag)
        assert "excessive_punctuation" in codes(r), tag
        s = sugg(r, "normalize_punctuation")
        assert s and s[0].proposed_text == "word! wait…", tag
        out = apply_approved(cues, r, {s[0].id})
        assert "excessive_punctuation" not in codes(analyze(out, language=tag)), tag
    # normal emphasis is not excessive
    r = analyze([LineCue(0, 3, "Really?! Yes...", confidence=.9)], language="en")
    assert "excessive_punctuation" not in codes(r)

def test_all_caps_only_cased_scripts_review_only():
    for tag, prof in LANGUAGE_PROFILES.items():
        r = analyze([LineCue(0, 4, "THIS IS A WHOLE SHOUTED LINE", confidence=.9)],
                    language=tag)
        if prof.script in ("latin", "cyrillic"):
            assert "all_caps" in codes(r), tag
            s = sugg(r, "review_all_caps")
            assert s and s[0].proposed_text is None, tag  # never auto-lower
        else:
            assert "all_caps" not in codes(r), tag
    # acronyms / short labels do not flood
    r = analyze([LineCue(0, 3, "NASA FBI", confidence=.9)], language="en")
    assert "all_caps" not in codes(r)

def test_line_ends_function_word_all_space_languages():
    assert len(LINE_END_FUNCTION_WORDS) == 18  # zh/ja absent on purpose
    for tag, words in LINE_END_FUNCTION_WORDS.items():
        fw = sorted(words)[0]
        text = f"alpha beta gamma {fw}\ndelta epsilon zeta eta theta"
        r = analyze([LineCue(0, 5, text, confidence=.9)], language=tag)
        assert "line_ends_function_word" in codes(r), (tag, fw)
    # a good break is silent
    r = analyze([LineCue(0, 5, "alpha beta gamma\ndelta epsilon zeta",
                         confidence=.9)], language="en")
    assert "line_ends_function_word" not in codes(r)

def test_space_hygiene_and_punctuation_only():
    cues = [LineCue(0, 3, "  hello   world \t ", confidence=.9),
            LineCue(4, 6, "♪♪♪", confidence=.9),
            LineCue(7, 9, "[door slams]", confidence=.9)]
    r = analyze(cues, language="en")
    assert "space_hygiene" in codes(r)
    s = sugg(r, "normalize_spaces")
    assert s and s[0].proposed_text == "hello world"
    assert {i.cue_index for i in r.issues if i.code == "punctuation_only"} == {1}
    # SDH description is real content, not punctuation-only
    assert all(i.cue_index != 2 for i in r.issues
               if i.code == "punctuation_only")

def test_inconsistent_translation_long_source_only():
    src = "The committee approved the final budget yesterday"
    cues = [LineCue(0, 3, "وافقت اللجنة على الميزانية النهائية أمس",
                    source_text=src, confidence=.9),
            LineCue(4, 7, "أقرت اللجنة الموازنة الأخيرة البارحة",
                    source_text=src, confidence=.9),
            LineCue(8, 10, "نعم", source_text="Yes, of course",
                    confidence=.9),
            LineCue(11, 13, "أكيد", source_text="Yes, of course",
                    confidence=.9)]
    r = analyze(cues, language="ar")
    bad = {i.cue_index for i in r.issues
           if i.code == "inconsistent_translation"}
    assert bad == {1}  # short source may legitimately vary by context
    s = sugg(r, "review_inconsistent_translation")
    assert s and s[0].proposed_text is None
    # identical repeat translation is consistent
    cues[1] = LineCue(4, 7, cues[0].text, source_text=src, confidence=.9)
    assert "inconsistent_translation" not in codes(analyze(cues, language="ar"))

def test_natural_published_style_not_flagged():
    # measured floods, deliberately not warnings: no terminal punctuation
    # (14.67/100), exact duplicate later (3.78/100), SDH-only (15.77/100)
    cues = [LineCue(0, 3, "we need to go now", confidence=.9),
            LineCue(4, 6, "[music playing]", confidence=.9),
            LineCue(10, 13, "we need to go now", confidence=.9)]
    r = analyze(cues, language="en")
    assert not (codes(r) & {"excessive_punctuation", "all_caps",
                            "punctuation_only", "space_hygiene",
                            "line_ends_function_word",
                            "inconsistent_translation"})
