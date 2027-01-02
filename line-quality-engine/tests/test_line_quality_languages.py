import sys, pathlib, json
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from line_quality_engine.line_quality import (
    LANGUAGE_PROFILES, PROGRAM_LANGUAGES, LineCue, analyze,
    display_columns, normalize_language, supported_languages)

EXPECTED = ["ar", "en", "fr", "tr", "ur", "hi", "id", "ms", "es", "pt-BR",
            "de", "it", "fa", "bn", "vi", "ru", "uk", "zh", "ja", "ko"]

def codes(r): return {i.code for i in r.issues}

def test_all_twenty_program_languages_have_profiles():
    assert list(PROGRAM_LANGUAGES) == EXPECTED
    assert len(supported_languages()) == 20
    for tag in EXPECTED:
        p = LANGUAGE_PROFILES[tag]
        assert p.name_ar and p.script and p.max_cps > 0
    assert [t for t in EXPECTED if LANGUAGE_PROFILES[t].rtl] == ["ar", "ur", "fa"]
    assert [t for t in EXPECTED if not LANGUAGE_PROFILES[t].space_delimited] == ["zh", "ja"]

def test_language_tag_normalization_and_refusals():
    assert normalize_language("ar-EG") == "ar"
    assert normalize_language("en_US") == "en"
    assert normalize_language("zh-Hans") == "zh"
    assert normalize_language("pt") == "pt-BR"
    assert normalize_language("pt-BR") == "pt-BR"
    for bad in ("pt-PT", "xx", "tlh"):
        try:
            normalize_language(bad); assert False, bad
        except ValueError as e:
            assert "unsupported_language" in str(e)
    try:
        analyze([LineCue(0, 2, "x", confidence=.9)], language="pt-PT")
        assert False
    except ValueError:
        pass

def test_cjk_line_length_measured_in_columns_and_rewrap_no_spaces():
    text = "这是一个没有空格的中文句子需要换行处理才行啊朋友"  # 24 chars = 48 columns
    assert display_columns(text) == 48
    r = analyze([LineCue(0, 6, text, confidence=.9)], language="zh")
    assert "line_too_long" in codes(r)
    rewraps = [s for s in r.suggestions if s.code == "rewrap"]
    assert rewraps, r.suggestions
    lines = rewraps[0].proposed_text.split("\n")
    assert len(lines) == 2 and all(display_columns(l) <= 42 for l in lines)
    assert " " not in rewraps[0].proposed_text  # no invented spaces

def test_cjk_reading_speed_and_no_wpm():
    # 18 zh chars in 1s: fine under generic 20 CPS, far too fast for zh
    r = analyze([LineCue(0, 1, "你好世界这是一个测试句子啊朋友们好", confidence=.9)],
                language="zh")
    assert "reading_too_fast" in codes(r)
    assert "wpm_too_fast" not in codes(r)
    assert r.metrics[0]["wpm"] is None and r.metrics[0]["language"] == "zh"

def test_translation_ratio_per_target_language():
    src = "I am going to the market tomorrow morning with my brother"
    zh = analyze([LineCue(0, 3, "我明天早上要和哥哥一起去市场", source_text=src,
                          confidence=.9)], language="zh")
    assert "translation_too_short" not in codes(zh)  # correct zh is short
    en = analyze([LineCue(0, 3, "Short", source_text=src, confidence=.9)],
                 language="en")
    assert "translation_too_short" in codes(en)      # gate still bites

def test_indic_and_fullwidth_digits_match_source():
    hi = analyze([LineCue(0, 3, "मेरे पास ३ किताबें हैं",
                          source_text="I have 3 books", confidence=.9)],
                 language="hi")
    assert "numbers_mismatch" not in codes(hi)
    bn = analyze([LineCue(0, 3, "আমার ৫টি বই আছে",
                          source_text="I have 5 books", confidence=.9)],
                 language="bn")
    assert "numbers_mismatch" not in codes(bn)
    ja = analyze([LineCue(0, 3, "本が５冊あります",
                          source_text="I have 5 books", confidence=.9)],
                 language="ja")
    assert "numbers_mismatch" not in codes(ja)

def test_short_word_language_wpm_calibrated_not_flooding():
    # vi at ~220 wpm is normal published style (p95 254 measured)
    text = " ".join(["từ"] * 11)
    r = analyze([LineCue(0, 3, text, confidence=.9)], language="vi")
    assert "wpm_too_fast" not in codes(r)
    r_en = analyze([LineCue(0, 3, " ".join(["word"] * 13), confidence=.9)],
                   language="en")
    assert "wpm_too_fast" in codes(r_en)

def test_mixed_language_cues_each_use_own_profile():
    cues = [LineCue(0, 1, "你好世界这是一个测试句子啊朋友们好",
                    confidence=.9, language="zh"),
            LineCue(2, 4, "مرحبا بالعالم", confidence=.9, language="ar")]
    r = analyze(cues)
    assert [m["language"] for m in r.metrics] == ["zh", "ar"]
    assert r.metrics[1]["rtl"] is True
    assert any(i.cue_index == 0 and i.code == "reading_too_fast"
               for i in r.issues)

def test_measurement_file_covers_all_languages():
    p = pathlib.Path(__file__).resolve().parents[1] / "line-quality-languages-2027-01-02.json"
    d = json.loads(p.read_text(encoding="utf-8"))
    assert list(d["languages"]) == EXPECTED
    for tag in EXPECTED:
        assert d["languages"][tag]["cues"] > 100, tag
        assert d["languages"][tag]["files"] >= 2, tag

if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn(); print("ok", name)
