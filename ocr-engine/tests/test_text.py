import pytest

from ocr_engine.text import (cer, clean_output, compact_cjk, compact_hangul, dominant_script,
                             fold, is_rtl_text, normalized_cer, script_counts, similarity, wer)


def test_fold_unifies_arabic_letters():
    assert fold("إجتماع") == fold("اجتماع")
    assert fold("مدرسة") == fold("مدرسه")


def test_fold_strips_tatweel_and_diacritics():
    assert fold("مـــرحبا") == fold("مرحبا")
    assert fold("مَرْحَبًا") == fold("مرحبا")


def test_fold_keeps_diacritics_when_asked():
    assert fold("مَرْحَبًا", strip_diacritics=False) != fold("مرحبا", strip_diacritics=False)


def test_clean_output_maps_presentation_forms():
    # U+FEF3 etc. are what a non-shaping pipeline emits
    assert clean_output("\u0645\u0631\u062d\u0628\u0627") == "مرحبا"


def test_clean_output_collapses_space_and_drops_empty_lines():
    assert clean_output("  a   b \n\n c \n") == "a b\nc"


def test_cer_identical_is_zero():
    assert cer("hello world", "hello world") == 0.0


def test_cer_counts_edits_over_reference_length():
    assert cer("abcd", "abce") == pytest.approx(0.25)
    assert cer("", "") == 0.0
    assert cer("", "x") == 1.0


def test_wer_counts_word_errors():
    assert wer("one two three four", "one two three") == pytest.approx(0.25)


def test_normalized_cer_ignores_punctuation_and_hamza():
    assert normalized_cer("الإجتماع، الآن!", "الاجتماع الان") == 0.0


def test_metric_ignores_cjk_word_spacing():
    # the recogniser inserts spaces between Japanese words; that is not an error
    assert normalized_cer("これは画面です", "これ は 画面 です") == 0.0


def test_compact_cjk_joins_japanese():
    assert compact_cjk("これ は 画面 に 表示 され た") == "これは画面に表示された"


def test_compact_cjk_keeps_latin_spaces():
    text = "hello world"
    assert compact_cjk(text) == text


def test_compact_hangul_joins_split_syllables_only():
    assert compact_hangul("화 면 에 표시된") == "화면에 표시된"
    assert compact_hangul("오전 아홉 시 반입니다") == "오전 아홉 시 반입니다"


def test_script_detection():
    assert dominant_script("مرحبا بكم") == "arabic"
    assert dominant_script("hello there") == "latin"
    assert dominant_script("これはテストです") == "kana"
    assert dominant_script("이것은 텍스트") == "hangul"
    assert dominant_script("1234") == ""


def test_rtl_detection():
    assert is_rtl_text("مرحبا بكم")
    assert not is_rtl_text("hello there")


def test_similarity_bounds():
    assert similarity("abc", "abc") == 1.0
    assert similarity("abc", "") == 0.0
    assert 0.0 < similarity("subtitle line", "subtitle lines") < 1.0
