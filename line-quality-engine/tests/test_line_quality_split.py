import json, sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from line_quality_engine.line_quality import (PROGRAM_LANGUAGES, LineCue, analyze,
                                    apply_approved, display_columns)
from line_quality_engine.line_quality_ui import PanelSession

AR_LONG = ("هذا سطر طويل جدًا يتجاوز الحد المسموح به على الشاشة بالتأكيد نعم "
           "وهو يحتاج تقسيمًا زمنيًا حقيقيًا الآن هنا")

def split_of(r):
    sp = [s for s in r.suggestions if s.code == "split_cue"]
    assert len(sp) == 1, [(s.code, s.description_ar) for s in r.suggestions]
    return sp[0]

def assert_parts_fit(parts, max_cols=42):
    assert len(parts) >= 2
    for p in parts:
        lines = p.text.split("\n")
        assert len(lines) <= 2
        assert all(display_columns(l) <= max_cols for l in lines), p.text
        assert 0.8 - 1e-9 <= p.end - p.start <= 7.0 + 1e-9, p
    for a, b in zip(parts, parts[1:]):
        assert a.end == b.start          # contiguous inside the window

def test_actual_timed_split_applies_only_on_approval_and_reanalysis_clean():
    cues = [LineCue(0, 8, AR_LONG, confidence=.9, language="ar")]
    r = analyze(cues)
    s = split_of(r)
    assert s.requires_review and s.proposed_cues
    assert apply_approved(cues, r, set()) == cues       # never auto-applied
    out = apply_approved(cues, r, {s.id})
    assert_parts_fit(out)
    assert out[0].start == 0 and out[-1].end == 8      # same window
    assert "جدًا" in " ".join(c.text for c in out)      # tashkeel preserved
    r2 = analyze(out)
    assert r2.counts["error"] == 0 and r2.counts["warning"] == 0, r2.issues

def test_split_time_proportional_to_part_length():
    text = ("كلمة قصيرة هنا. " + " ".join(["كلمة"] * 30))
    cues = [LineCue(0, 9, text, confidence=.9, language="ar")]
    parts = split_of(analyze(cues)).proposed_cues
    assert_parts_fit(parts)
    # longer part gets more time; boundary is not a blind midpoint split
    lens = [len(p.text) for p in parts]
    durs = [p.end - p.start for p in parts]
    assert (lens[0] - lens[1]) * (durs[0] - durs[1]) >= 0

def test_sentence_break_preferred_over_moderate_imbalance():
    text = ("الجملة الأولى انتهت هنا تمامًا. "
            "والجملة الثانية تبدأ بعدها مباشرة وتكمل المعنى كله بوضوح تام")
    parts = split_of(analyze(
        [LineCue(0, 9, text, confidence=.9, language="ar")])).proposed_cues
    assert parts[0].text.replace("\n", " ").endswith("تمامًا."), parts

def test_no_space_languages_split_between_characters_no_invented_spaces():
    for tag, text in [
            ("zh", "这是一个没有空格的中文句子需要换行处理才行啊朋友"
                   "这是一个没有空格的中文句子需要换行处理才行啊朋友这是一个"),
            ("ja", "これはスペースのない日本語の長い文章です友達"
                   "これはスペースのない日本語の長い文章です友達これはスペースのない")]:
        cues = [LineCue(0, 12, text, confidence=.9, language=tag)]
        parts = split_of(analyze(cues)).proposed_cues
        assert_parts_fit(parts)
        assert all(" " not in p.text for p in parts)
        out = apply_approved(cues, analyze(cues), {split_of(analyze(cues)).id})
        assert analyze(out).counts["warning"] == 0

SAMPLES = {
    "ar": "هذا سطر طويل يحتاج تقسيمًا زمنيًا حقيقيًا داخل نفس مدة العرض الآن",
    "en": "this is a long subtitle line that needs a real timed split inside the same window",
    "fr": "ceci est une longue ligne de sous-titres qui doit être divisée dans la même fenêtre",
    "tr": "bu aynı pencere içinde gerçek zamanlı bölünmesi gereken uzun bir altyazı satırıdır şimdi",
    "ur": "یہ ایک لمبی سطر ہے جسے اسی وقت کے اندر تقسیم کرنا ضروری ہے ابھی یہاں",
    "hi": "यह एक लंबी पंक्ति है जिसे उसी समय के अंदर विभाजित करना आवश्यक है अभी",
    "id": "ini adalah baris subtitle panjang yang perlu dibagi dalam jendela waktu yang sama sekarang",
    "ms": "ini ialah baris sari kata yang panjang dan perlu dibahagi dalam tetingkap masa yang sama",
    "es": "esta es una línea larga de subtítulos que necesita dividirse en la misma ventana ahora",
    "pt-BR": "esta é uma linha longa de legenda que precisa ser dividida na mesma janela de tempo agora",
    "de": "dies ist eine lange Untertitelzeile die im selben Zeitfenster wirklich geteilt werden muss",
    "it": "questa è una lunga riga di sottotitoli che deve essere divisa nella stessa finestra ora",
    "fa": "این یک خط طولانی است که باید در همان پنجره زمانی به دو بخش تقسیم شود اکنون",
    "bn": "এটি একটি দীর্ঘ লাইন যা একই সময়ের মধ্যে ভাগ করা প্রয়োজন এখন এখানে",
    "vi": "đây là một dòng phụ đề dài cần được chia trong cùng một khung thời gian ngay bây giờ",
    "ru": "это длинная строка субтитров которую нужно разделить в том же временном окне сейчас",
    "uk": "це довгий рядок субтитрів який потрібно розділити в тому ж часовому вікні зараз",
    "zh": "这是一个没有空格的中文句子需要换行处理才行啊朋友这是一个没有空格的中文句子需要换行处理才行啊朋友这是一个",
    "ja": "これはスペースのない日本語の長い文章です友達これはスペースのない日本語の長い文章です友達これはスペースのない",
    "ko": "이것은 같은 시간 창 안에서 실제로 나누어야 하는 긴 자막 줄입니다 지금 여기에서",
}

def test_timed_split_for_all_twenty_program_languages():
    assert list(SAMPLES) == list(PROGRAM_LANGUAGES)
    for tag, sample in SAMPLES.items():
        joiner = "" if tag in ("zh", "ja") else " "
        text = sample + joiner + sample
        cues = [LineCue(0, 6, text, confidence=.9, language=tag)]
        parts = split_of(analyze(cues)).proposed_cues
        assert_parts_fit(parts)
        assert all(p.language == tag for p in parts), tag
        assert parts[0].start == 0 and parts[-1].end == 6, tag

def test_over_long_duration_split_parts_within_max_duration():
    cues = [LineCue(0, 14, "مرحبا بالعالم هذا سطر يظهر طويلًا جدًا على الشاشة دون حاجة",
                    confidence=.9, language="ar")]
    parts = split_of(analyze(cues)).proposed_cues
    assert_parts_fit(parts)               # includes each part <= 7s
    assert analyze(list(parts)).counts["warning"] == 0

def test_too_many_lines_long_text_splits_short_text_rewraps():
    long3 = "\n".join([AR_LONG[:40], AR_LONG[40:80], AR_LONG[80:]])
    r = analyze([LineCue(0, 8, long3, confidence=.9, language="ar")])
    assert "too_many_lines" in {i.code for i in r.issues}
    assert_parts_fit(split_of(r).proposed_cues)
    short3 = analyze([LineCue(0, 6, "سطر أول قصير\nسطر ثانٍ قصير\nسطر ثالث قصير",
                              confidence=.9, language="ar")])
    assert any(s.code == "rewrap" for s in short3.suggestions)
    assert not any(s.code == "split_cue" for s in short3.suggestions)

def test_refusals_are_named_review_only_not_fake_splits():
    # window too short for parts at min_duration
    r = analyze([LineCue(0, 1.2, AR_LONG + " أيضًا هنا الآن",
                         confidence=.9, language="ar")])
    rev = [s for s in r.suggestions if s.code == "review_split_cue"]
    assert rev and rev[0].proposed_cues is None and "مدة العرض" in rev[0].description_ar
    assert not any(s.code == "split_cue" for s in r.suggestions)
    # single over-long word is not broken
    r = analyze([LineCue(0, 6, "x" * 100, confidence=.9, language="en")])
    rev = [s for s in r.suggestions if s.code == "review_split_cue"]
    assert rev and "كلمة واحدة" in rev[0].description_ar
    # markup is not cut automatically
    r = analyze([LineCue(0, 9, "<i>" + AR_LONG + " " + AR_LONG + "</i>",
                         confidence=.9, language="ar")])
    assert not any(s.code == "split_cue" for s in r.suggestions)
    assert any(s.code == "review_rewrap_markup" for s in r.suggestions)

def test_fast_cue_split_is_honest_speed_remains():
    cues = [LineCue(0, 2, AR_LONG, confidence=.9, language="ar"),
            LineCue(2.1, 4, "التالي", confidence=.9, language="ar")]
    r = analyze(cues)
    s = split_of(r)
    assert "سرعة القراءة تفضل عالية" in s.description_ar
    out = apply_approved(cues, r, {s.id})
    codes = {i.code for i in analyze(out).issues}
    assert "line_too_long" not in codes and "reading_too_fast" in codes

def test_split_inherits_identity_and_drops_invented_source_alignment():
    cues = [LineCue(0, 8, AR_LONG, source_text="a long source line here",
                    confidence=.87, speaker="أحمد", language="ar")]
    s = split_of(analyze(cues))
    assert "مقابلة نص المصدر" in s.description_ar
    for p in s.proposed_cues:
        assert p.source_text is None and p.confidence == .87
        assert p.speaker == "أحمد" and p.language == "ar"

def test_split_conflicts_with_other_write_to_same_cue():
    cues = [LineCue(0, 14, "مرحبا بالعالم هذا سطر يظهر طويلًا جدًا على الشاشة دون حاجة",
                    confidence=.9, language="ar")]
    r = analyze(cues)
    ids = {s.id for s in r.suggestions
           if s.code in ("split_cue", "rewrap")}
    assert {s.code for s in r.suggestions if s.id in ids} == {"split_cue", "rewrap"}, ids
    by_code = {s.code: s.id for s in r.suggestions}
    try:
        apply_approved(cues, r, ids); assert False
    except ValueError as e:
        assert "conflicting_suggestions" in str(e)
    # UI: second approval refused, bulk leaves the conflict pending
    sess = PanelSession(cues)
    sess.decide(by_code["split_cue"], "approved")
    try:
        sess.decide(by_code["rewrap"], "approved"); assert False
    except ValueError as e:
        assert "suggestion_conflict" in str(e)
    sess.approve_all_applyable()
    assert sess.decisions[by_code["rewrap"]] == "pending"
    out = sess.apply(cues)
    assert len(out) == 2 and sess.panel().counts["warning"] == 0

def test_split_middle_cue_neighbours_untouched_and_panel_preview():
    cues = [LineCue(0, 2, "قبل", confidence=.95, language="ar"),
            LineCue(2.2, 10.2, AR_LONG, confidence=.9, language="ar"),
            LineCue(10.4, 12, "بعد", confidence=.92, language="ar")]
    sess = PanelSession(cues)
    view = next(v for row in sess.panel().rows for v in row.suggestions
                if v.code == "split_cue")
    assert view.can_apply and view.action == "apply"
    assert len(view.after_cues) >= 2 and "أجزاء" in view.after_timing
    json.dumps(sess.panel().to_dict(), ensure_ascii=False)
    sess.decide(view.id, "approved")
    out = sess.apply(cues)
    assert out[0].text == "قبل" and out[-1].text == "بعد"
    assert len(out) == 2 + len(view.after_cues)

if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn(); print("ok", name)
