import sys, pathlib, json, math
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from line_quality_engine.line_quality import (
    LineCue, QualityConfig, analyze, script_counts)

def codes(r): return {i.code for i in r.issues}

NATIVE = {
    "ar": "مرحبا بالعالم اليوم", "en": "hello world today now",
    "fr": "bonjour le monde aujourd hui", "tr": "merhaba dünya bugün şimdi",
    "ur": "السلام علیکم دنیا آج", "hi": "नमस्ते दुनिया आज अभी",
    "id": "halo dunia hari ini sekarang", "ms": "halo dunia hari ini sekarang",
    "es": "hola mundo hoy ahora mismo", "pt-BR": "olá mundo hoje agora mesmo",
    "de": "hallo welt heute jetzt hier", "it": "ciao mondo oggi adesso qui",
    "fa": "سلام دنیا امروز حالا", "bn": "হ্যালো বিশ্ব আজ এখন",
    "vi": "xin chào thế giới hôm nay", "ru": "привет мир сегодня сейчас",
    "uk": "привіт світ сьогодні зараз", "zh": "你好世界今天现在朋友",
    "ja": "こんにちは世界今日カタカナ", "ko": "안녕하세요 세상 오늘 지금",
}

def test_native_text_passes_script_check_for_all_twenty():
    assert len(NATIVE) == 20
    for tag, text in NATIVE.items():
        r = analyze([LineCue(0, 5, text, confidence=.9)], language=tag)
        assert "script_mismatch" not in codes(r), (tag, r.metrics)
        assert r.metrics[0]["expected_script_share"] == 1.0, tag

def test_untranslated_latin_in_declared_script_language_is_named():
    for tag in ("ar", "ur", "fa", "hi", "bn", "ru", "uk", "zh", "ja", "ko"):
        r = analyze([LineCue(0, 5, "this line was never translated at all",
                             confidence=.9)], language=tag)
        assert "script_mismatch" in codes(r), tag
        s = [x for x in r.suggestions if x.code == "review_script_mismatch"]
        assert s and s[0].proposed_text is None  # review only, never rewritten

def test_foreign_proper_name_does_not_flood():
    r = analyze([LineCue(0, 5, "ذهبنا إلى Blender أمس مع الأصدقاء",
                         confidence=.9)], language="ar")
    assert "script_mismatch" not in codes(r)
    assert r.metrics[0]["expected_script_share"] > .5
    short = analyze([LineCue(0, 5, "Blender", confidence=.9)], language="zh")
    assert "script_mismatch" not in codes(short)  # under the letter floor

def test_japanese_mixed_scripts_are_native():
    assert script_counts("漢字ひらがなカタカナ") == {
        "cjk": 2, "hiragana": 4, "katakana": 4}
    r = analyze([LineCue(0, 5, "漢字ひらがなカタカナです", confidence=.9)],
                language="ja")
    assert "script_mismatch" not in codes(r)

def _numbers_match(src, tgt):
    r = analyze([LineCue(0, 5, tgt, source_text=src, confidence=.9)],
                language="ar")
    return "numbers_mismatch" not in codes(r)

def test_locale_number_formats_match():
    assert _numbers_match("1,000 people came", "جاء 1000 شخص إلى هنا")
    assert _numbers_match("1.000,50 euros total", "المجموع 1,000.50 يورو هنا")
    assert _numbers_match("3.50 kilograms here", "الوزن 3,5 كيلوجرام هنا")
    assert _numbers_match("1000 people came", "جاء ١٬٠٠٠ شخص إلى هنا")
    assert _numbers_match("1.5 hours passed", "مرت ١٫٥ ساعة كاملة هنا")
    assert _numbers_match("from 3-5 days", "من 3 إلى 5 أيام كاملة")
    assert _numbers_match("1 000 000 views", "مليون مشاهدة 1000000 مرة")

def test_number_mismatch_still_bites():
    assert not _numbers_match("version 1.2.3 released", "الإصدار 1.23 صدر الآن")
    assert not _numbers_match("temperature -5 degrees", "الحرارة 5 درجات اليوم")
    assert not _numbers_match("3 cats and 5 dogs", "ثلاث قطط و4 كلاب هنا")
    assert not _numbers_match("paid 1,000.50 total", "دفع 1000.51 في المجموع")

def test_non_finite_and_negative_timing_named_not_measured():
    for start, end in ((math.nan, 2), (0, math.inf), (-1, 2), (2, 2)):
        r = analyze([LineCue(start, end, "hello world", confidence=.9)])
        assert "invalid_timing" in codes(r), (start, end)
        if not (math.isfinite(start) and math.isfinite(end)):
            assert r.metrics[0]["duration"] is None
        json.dumps(r.metrics)  # metrics stay JSON-safe for the UI contract
        json.dumps([vars(i) for i in r.issues])

def test_non_finite_confidence_named():
    r = analyze([LineCue(0, 2, "hello world", confidence=math.nan)])
    assert "confidence_out_of_range" in codes(r)
    assert "confidence_unmeasured" not in codes(r)
    assert r.metrics[0]["confidence"] is None
    json.dumps(r.metrics)

def test_invalid_config_refused_by_name():
    for cfg in (QualityConfig(max_cps=math.nan),
                QualityConfig(max_duration=1, min_duration=2),
                QualityConfig(max_wpm=0)):
        try:
            analyze([LineCue(0, 2, "hello", confidence=.9)], config=cfg)
            assert False, cfg
        except ValueError as e:
            assert "invalid_config" in str(e)

if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn(); print("ok", name)
