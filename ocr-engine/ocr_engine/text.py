"""Text cleaning, Arabic folding, script detection and accuracy metrics.

The engine never rewrites recognised words to "fix" them: cleaning only
normalises Unicode form and whitespace, and folding exists so that accuracy
can be measured fairly (presentation forms, tatweel and diacritics are not
recognition errors)."""
from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher

TATWEEL = "\u0640"
DIACRITICS = re.compile(r"[\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED\u08D3-\u08E1]")
_SPACE = re.compile(r"[ \t\u00a0\u2000-\u200b\u202f\u205f]{2,}")

ARABIC_RANGES = (
    (0x0600, 0x06FF), (0x0750, 0x077F), (0x08A0, 0x08FF),
    (0xFB50, 0xFDFF), (0xFE70, 0xFEFF),
)
HEBREW_RANGES = ((0x0590, 0x05FF), (0xFB1D, 0xFB4F))
HANGUL_RANGES = ((0xAC00, 0xD7AF), (0x1100, 0x11FF), (0x3130, 0x318F))
KANA_RANGES = ((0x3040, 0x309F), (0x30A0, 0x30FF), (0x31F0, 0x31FF))
HAN_RANGES = ((0x3400, 0x4DBF), (0x4E00, 0x9FFF), (0xF900, 0xFAFF))


def _in_ranges(ch: str, ranges) -> bool:
    cp = ord(ch)
    return any(lo <= cp <= hi for lo, hi in ranges)


def to_base_forms(text: str) -> str:
    """Map Arabic presentation forms (U+FB50..U+FEFF) to base letters."""
    return unicodedata.normalize("NFKC", text)


def clean_output(text: str) -> str:
    """Conservative output cleanup: Unicode form, whitespace, control chars."""
    text = to_base_forms(text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = "".join(ch for ch in text if ch == "\n" or unicodedata.category(ch)[0] != "C")
    text = _SPACE.sub(" ", text)
    lines = [ln.strip() for ln in text.split("\n")]
    return "\n".join(ln for ln in lines if ln)


def fold(text: str, *, strip_diacritics: bool = True, unify_letters: bool = True) -> str:
    """Normalise for comparison only. Not used to rewrite output text."""
    text = to_base_forms(text)
    text = text.replace(TATWEEL, "")
    if strip_diacritics:
        text = DIACRITICS.sub("", text)
    if unify_letters:
        text = re.sub(r"[إأآٱ]", "ا", text)
        text = text.replace("ى", "ي").replace("ئ", "ي").replace("ؤ", "و")
        text = text.replace("ة", "ه")
    text = re.sub(r"\s+", " ", text).strip().lower()
    # keep letters, digits and spaces only: punctuation of any script is not
    # a recognition error, and \w alone would keep the Arabic comma
    text = "".join(ch if (ch.isalnum() or ch.isspace()) else " " for ch in text)
    return re.sub(r"\s+", " ", text).strip()


def _is_cjk(ch: str) -> bool:
    return _in_ranges(ch, HAN_RANGES) or _in_ranges(ch, KANA_RANGES) or _in_ranges(ch, HANGUL_RANGES)


def has_kana(text: str) -> bool:
    return any(_in_ranges(ch, KANA_RANGES) for ch in text)


def compact_han(text: str) -> str:
    """Drop the spaces a recogniser inserts between Han characters.

    Chinese and Japanese are written without word spacing, so 会 议 将 于 is noise,
    not content. This runs on Han alone, so Korean word spacing is untouched."""
    out: list[str] = []
    for index, ch in enumerate(text):
        if (ch == " " and 0 < index < len(text) - 1
                and _in_ranges(text[index - 1], HAN_RANGES)
                and _in_ranges(text[index + 1], HAN_RANGES)):
            continue
        out.append(ch)
    return "".join(out)


def compact_cjk(text: str) -> str:
    """Drop the spaces a recogniser inserts between Japanese characters.

    Japanese is written without word spacing, so `これ は 画面` is noise, not
    content. Korean keeps its spaces and is left alone."""
    if not has_kana(text):
        return compact_hangul(compact_han(text))
    out: list[str] = []
    for index, ch in enumerate(text):
        if ch == " " and 0 < index < len(text) - 1 and _is_cjk(text[index - 1]) and _is_cjk(text[index + 1]):
            continue
        out.append(ch)
    return "".join(out)


def compact_hangul(text: str) -> str:
    """Join runs of isolated Hangul syllables that the recogniser split apart.

    A space between two single Hangul characters is a segmentation artefact;
    real Korean words are longer. Multi-syllable words are never joined, so
    genuine word spacing survives."""
    words = text.split(" ")
    out: list[str] = []
    index = 0
    while index < len(words):
        end = index
        while (end < len(words) and len(words[end]) == 1
               and _in_ranges(words[end], HANGUL_RANGES)):
            end += 1
        # a run of isolated syllables is a split word only when it sits inside a
        # phrase: 화 면 에 표시된 is one word split, while a line that is only
        # 이 집 그 앞 is four real words and must keep its spacing
        next_word = words[end] if end < len(words) else ""
        previous_word = words[index - 1] if index > 0 else ""
        inside_phrase = len(next_word) >= 2 or len(previous_word) >= 2
        if end - index >= 3 and inside_phrase:
            out.append("".join(words[index:end]))
            index = end
        else:
            out.append(words[index])
            index += 1
    return " ".join(out)


def _is_cjk_heavy(text: str) -> bool:
    counts = script_counts(text)
    cjk = counts["han"] + counts["kana"] + counts["hangul"]
    return cjk > 0 and cjk >= counts["latin"] + counts["arabic"]


def edit_distance(a, b) -> int:
    if len(a) < len(b):
        a, b = b, a
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            cost = 0 if ca == cb else 1
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + cost))
        previous = current
    return previous[-1]


def cer(reference: str, hypothesis: str) -> float:
    if not reference:
        return 0.0 if not hypothesis else 1.0
    return edit_distance(list(reference), list(hypothesis)) / len(reference)


def wer(reference: str, hypothesis: str) -> float:
    ref = reference.split()
    hyp = hypothesis.split()
    if not ref:
        return 0.0 if not hyp else 1.0
    return edit_distance(ref, hyp) / len(ref)


def _fair_pair(reference: str, hypothesis: str) -> tuple[str, str]:
    ref, hyp = fold(reference), fold(hypothesis)
    if _is_cjk_heavy(reference) or _is_cjk_heavy(hypothesis):
        # word spacing is not part of CJK text; counting it would measure
        # the tokeniser, not the recogniser
        ref, hyp = ref.replace(" ", ""), hyp.replace(" ", "")
    return ref, hyp


_DIGIT_VALUES = {ord(c): ord("0") + i for i, c in enumerate("٠١٢٣٤٥٦٧٨٩")}
_DIGIT_VALUES.update({ord(c): ord("0") + i for i, c in enumerate("۰۱۲۳۴۵۶۷۸۹")})


def digits_to_latin(text: str) -> str:
    """Arabic-Indic and Persian digits as their value, so ٥ and 5 are the same
    numeral. Without this the error rate cannot tell a correct repair of ١٥٠٠ to
    1500 (0.0) from replacing digits with other digits (also 1.0 per character)."""
    return text.translate(_DIGIT_VALUES)


def digit_equivalent_cer(reference: str, hypothesis: str) -> float:
    """The error rate with numerals compared by value, not by script.

    Reported beside the plain rate, never instead of it: the plain rate is what a
    reader sees, and the value rate is what the number means."""
    ref, hyp = _fair_pair(digits_to_latin(reference), digits_to_latin(hypothesis))
    return cer(ref, hyp)


def normalized_cer(reference: str, hypothesis: str) -> float:
    ref, hyp = _fair_pair(reference, hypothesis)
    return cer(ref, hyp)


def normalized_wer(reference: str, hypothesis: str) -> float:
    ref, hyp = _fair_pair(reference, hypothesis)
    if _is_cjk_heavy(reference):
        # per-character error rate is the meaningful number for CJK
        return cer(ref.replace(" ", ""), hyp.replace(" ", ""))
    return wer(ref, hyp)


def similarity(a: str, b: str) -> float:
    fa, fb = fold(a), fold(b)
    if not fa and not fb:
        return 1.0
    if not fa or not fb:
        return 0.0
    return SequenceMatcher(None, fa, fb).ratio()


def script_counts(text: str) -> dict[str, int]:
    counts = {"arabic": 0, "hebrew": 0, "hangul": 0, "kana": 0, "han": 0, "latin": 0, "other": 0}
    for ch in text:
        if not ch.isalpha():
            continue
        if _in_ranges(ch, ARABIC_RANGES):
            counts["arabic"] += 1
        elif _in_ranges(ch, HEBREW_RANGES):
            counts["hebrew"] += 1
        elif _in_ranges(ch, HANGUL_RANGES):
            counts["hangul"] += 1
        elif _in_ranges(ch, KANA_RANGES):
            counts["kana"] += 1
        elif _in_ranges(ch, HAN_RANGES):
            counts["han"] += 1
        elif "LATIN" in unicodedata.name(ch, ""):
            counts["latin"] += 1
        else:
            counts["other"] += 1
    return counts


def dominant_script(text: str) -> str:
    counts = script_counts(text)
    counts.pop("other", None)
    if not any(counts.values()):
        return ""
    return max(counts, key=lambda k: counts[k])


def is_rtl_text(text: str) -> bool:
    counts = script_counts(text)
    return counts["arabic"] + counts["hebrew"] > counts["latin"]
