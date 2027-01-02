import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from line_quality_engine.line_quality import (
    LANGUAGE_PROFILES, LineCue, analyze, protected_tokens)

def codes(r): return {i.code for i in r.issues}
def sugg(r, code): return [s for s in r.suggestions if s.code == code]

SOURCE = ("Hello {name}, open https://example.com/a.srt and mail "
          "Team@Example.com or ask @sardoon about lesson.mp4 (%1$s)")

def test_protected_tokens_preserved_all_languages():
    # Reordering is legitimate word order; the multiset must survive.
    target = ("(%1$s) lesson.mp4 @sardoon Team@example.com "
              "https://example.com/a.srt {name} ترجمة كاملة للسطر هنا")
    for tag in LANGUAGE_PROFILES:
        r = analyze([LineCue(0, 6, target, source_text=SOURCE,
                             confidence=.9)], language=tag)
        assert "protected_tokens_mismatch" not in codes(r), tag
        assert r.metrics[0]["protected_tokens"], tag

def test_dropped_renamed_duplicated_or_invented_token_named():
    cases = [
        "مرحبًا، افتح الرابط وراسل الفريق عن الدرس",          # all dropped
        SOURCE.replace("{name}", "{user}"),                    # renamed
        SOURCE + " {name}",                                    # duplicated
        SOURCE + " {extra}",                                   # invented
        SOURCE.replace("lesson.mp4", "lesson.mkv"),            # file changed
        SOURCE.replace("@sardoon", "@other"),                  # handle changed
    ]
    for target in cases:
        r = analyze([LineCue(0, 6, target, source_text=SOURCE,
                             confidence=.9)], language="ar")
        assert "protected_tokens_mismatch" in codes(r), target
        s = sugg(r, "review_protected_tokens")
        assert s and s[0].proposed_text is None  # never auto-rewritten

def test_placeholder_forms_and_natural_percent():
    text = "{{name}} ${count} {0} {user.name} %(total)d %2$s %s 100% done"
    assert protected_tokens(text) == protected_tokens(
        "%s %2$s %(total)d {user.name} {0} ${count} {{name}} 100% done")
    # a natural percent is not a printf placeholder
    assert "100%" not in protected_tokens("100% done")
    assert not protected_tokens("100% done")

def test_markup_and_sentence_punctuation_not_tokens():
    # ASS overrides are formatting, not placeholders; trailing sentence
    # punctuation is not part of a URL or email.
    assert not protected_tokens(r"{\an8}Hello there")
    assert protected_tokens("See https://example.com/x.") == \
        protected_tokens("See https://example.com/x")
    assert protected_tokens("Mail a@b.com, please") == \
        protected_tokens("Mail A@B.COM please")
    # an email is one token, not an email plus a mention; a file name
    # inside a URL is part of the URL, not a second token
    assert sum(protected_tokens("a@b.com").values()) == 1
    assert sum(protected_tokens("https://example.com/a.srt").values()) == 1

def test_dialogue_style_change_not_flagged():
    # Measured natural style: dash lines and speaker labels change form
    # in published translation, so the Line Quality Engine does not police them.
    r = analyze([LineCue(0, 4, "أهلًا بك هنا اليوم",
                         source_text="- Hello there\n- Hi, welcome",
                         confidence=.9)], language="ar")
    assert "protected_tokens_mismatch" not in codes(r)
