"""Line Quality Engine — subtitle-line quality engine (local, deterministic).

Checks line length, reading speed, timing, gaps, repetition, confidence and
incomplete translation. It only *proposes* fixes: every suggestion carries
``requires_review=True`` and nothing is applied unless the reviewer explicitly
approves suggestion ids via :func:`apply_approved`. No host-application merge here.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field, replace
from decimal import Decimal, InvalidOperation
from difflib import SequenceMatcher
import hashlib
import html
import math
import re
import textwrap
import unicodedata

ENGINE_DISPLAY_NAME = "Line Quality Engine"
ENGINE_NAME = "line-quality-engine"

# Cancellation is polled during the run, not only before it starts:
# every CANCEL_POLL_EVERY_CUES cues in analyze/apply_approved, so a
# cancel arriving mid-run is observed within one poll interval. The
# contract's worst_case_ms is derived from this interval and the
# measured per-cue cost (see contract.py).
CANCEL_POLL_EVERY_CUES = 64


class RunCancelled(ValueError):
    """The caller's cancel hook asked to stop; named, never silent."""


def _poll_cancel(cancel, index: int) -> None:
    if cancel is None or index % CANCEL_POLL_EVERY_CUES:
        return
    try:
        stopped = bool(cancel())
    except Exception as e:  # caller's hook failed: named, not a crash
        raise ValueError(f"cancel_check_failed:{e}") from e
    if stopped:
        raise RunCancelled("cancelled:cancel requested during the run")


@dataclass(frozen=True)
class LineCue:
    start: float
    end: float
    text: str
    source_text: str | None = None      # original line, for translation checks
    confidence: float | None = None     # 0..1, None = unmeasured
    speaker: str | None = None
    language: str | None = None         # program language tag, per cue if mixed


@dataclass(frozen=True)
class QualityConfig:
    max_chars_per_line: int = 42
    max_lines: int = 2
    max_cps: float = 20.0               # chars per second (reading speed)
    max_wpm: float = 180.0
    min_duration: float = 0.8
    max_duration: float = 7.0
    min_gap: float = 0.08               # 0<gap<this flashes; gap==0 is contiguous, normal
    large_gap: float = 0.0              # 0=disabled: sparse dialogue is normal (25.7% of
                                        # real cues gap>4s); enable only with audio context
    low_confidence: float = 0.60
    flat_min_lines: int = 3             # identical confidence on >=N lines
    repeat_similarity: float = 0.92     # near-duplicate consecutive lines
    min_translation_ratio: float = 0.5  # target shorter than half the source


# --- program languages: Line Quality Engine supports every program language ---
# Limits below are announced, measured 2027-01-02 on the real Blender
# published-subtitle corpus (102 files, all 20 languages; see
# measure_line_quality_languages.py / line-quality-languages-2027-01-02.json).
# max_chars_per_line is in display columns (CJK/fullwidth = 2), so 42
# columns is ~21 CJK characters. max_cps is visible chars/second: CJK
# characters carry more per glyph, so their CPS ceiling is lower.
# max_wpm is info-only and calibrated per language (short-word languages
# like vi/ur flood at a flat 180); None disables it where words are not
# space-delimited (zh/ja). min_translation_ratio is half the measured
# median target/source char ratio vs English, capped at Aasem's 0.5 gate:
# a correct zh line is ~0.41 of the English chars, so a flat 0.5 would
# condemn good translations.
@dataclass(frozen=True)
class LanguageProfile:
    tag: str
    name_ar: str
    script: str
    rtl: bool = False
    space_delimited: bool = True
    max_chars_per_line: int = 42        # display columns
    max_cps: float = 20.0
    max_wpm: float | None = 180.0
    min_translation_ratio: float = 0.5
    # Scripts that count as this language on screen. Japanese legitimately
    # mixes kanji with kana; every other program language has one script.
    expected_scripts: tuple[str, ...] = ()

    def __post_init__(self):
        if not self.expected_scripts:
            object.__setattr__(self, "expected_scripts", (self.script,))

    def config(self) -> QualityConfig:
        return QualityConfig(
            max_chars_per_line=self.max_chars_per_line,
            max_cps=self.max_cps,
            max_wpm=self.max_wpm if self.max_wpm is not None else float("inf"),
            min_translation_ratio=self.min_translation_ratio)


def _profile(tag, name, script, **kw):
    return LanguageProfile(tag, name, script, **kw)


LANGUAGE_PROFILES: dict[str, LanguageProfile] = {p.tag: p for p in [
    _profile("ar", "العربية", "arabic", rtl=True, max_wpm=180, min_translation_ratio=0.40),
    _profile("en", "الإنجليزية", "latin", max_wpm=230),
    _profile("fr", "الفرنسية", "latin", max_wpm=280),
    _profile("tr", "التركية", "latin", max_wpm=220),
    _profile("ur", "الأردية", "arabic", rtl=True, max_wpm=270),
    _profile("hi", "الهندية", "devanagari", max_wpm=240, min_translation_ratio=0.42),
    _profile("id", "الإندونيسية", "latin", max_wpm=220),
    _profile("ms", "الملايوية", "latin", max_wpm=210),
    _profile("es", "الإسبانية", "latin", max_wpm=210),
    _profile("pt-BR", "البرتغالية البرازيلية", "latin", max_wpm=310),
    _profile("de", "الألمانية", "latin", max_wpm=250),
    _profile("it", "الإيطالية", "latin", max_wpm=230),
    _profile("fa", "الفارسية", "arabic", rtl=True, max_wpm=190),
    _profile("bn", "البنغالية", "bengali", max_wpm=210, min_translation_ratio=0.45),
    _profile("vi", "الفيتنامية", "latin", max_wpm=260),
    _profile("ru", "الروسية", "cyrillic", max_wpm=230),
    _profile("uk", "الأوكرانية", "cyrillic", max_wpm=220, min_translation_ratio=0.45),
    _profile("zh", "الصينية", "cjk", space_delimited=False, max_cps=9.0,
             max_wpm=None, min_translation_ratio=0.22),
    _profile("ja", "اليابانية", "cjk", space_delimited=False, max_cps=12.0,
             max_wpm=None, min_translation_ratio=0.25,
             expected_scripts=("cjk", "hiragana", "katakana")),
    _profile("ko", "الكورية", "hangul", max_cps=12.0, max_wpm=180,
             min_translation_ratio=0.28),
]}
PROGRAM_LANGUAGES: tuple[str, ...] = tuple(LANGUAGE_PROFILES)


def normalize_language(tag: str | None) -> str | None:
    """Canonical program tag or a named refusal — never a silent guess.

    Regional variants map to their program language (ar-EG->ar, en-US->en,
    zh-Hans->zh); bare pt means the program's pt-BR, but pt-PT is a
    different declared language and is refused, not folded in."""
    if tag is None:
        return None
    t = str(tag).strip().replace("_", "-")
    if not t:
        # an explicitly empty tag is corrupt input, not "unset": silently
        # falling back to generic limits would check with wrong limits
        raise ValueError(f"unsupported_language:{tag}")
    low = t.lower()
    if low == "pt" or low == "pt-br":
        return "pt-BR"
    if low.startswith("pt-"):
        raise ValueError(f"unsupported_language:{tag}")
    base = low.split("-")[0]
    if base in LANGUAGE_PROFILES:
        return base
    raise ValueError(f"unsupported_language:{tag}")


def language_profile(tag: str | None) -> LanguageProfile | None:
    canon = normalize_language(tag)
    return LANGUAGE_PROFILES[canon] if canon else None


def supported_languages() -> list[dict]:
    """Catalogue rows for the Engines/UI surface: all 20, with limits."""
    return [{"tag": p.tag, "name_ar": p.name_ar, "script": p.script,
             "expected_scripts": list(p.expected_scripts),
             "rtl": p.rtl, "space_delimited": p.space_delimited,
             "max_chars_per_line_columns": p.max_chars_per_line,
             "max_cps": p.max_cps, "max_wpm": p.max_wpm,
             "min_translation_ratio": p.min_translation_ratio}
            for p in LANGUAGE_PROFILES.values()]


# Words a line should not end on (article/preposition/conjunction left
# dangling at a break). Measured 2027-01-02 on the real corpus: 0.79/100
# cues overall, so this is a rare bad break, not natural style. zh/ja
# have no space-delimited words and are absent on purpose.
LINE_END_FUNCTION_WORDS: dict[str, frozenset[str]] = {
    "en": frozenset("the a an of to and or but in on at for with is are was".split()),
    "fr": frozenset("le la les de du des à et ou mais dans sur pour avec est un une".split()),
    "de": frozenset("der die das und oder aber in im von zu mit ist ein eine den dem".split()),
    "es": frozenset("el la los las de y o pero en con para es un una".split()),
    "it": frozenset("il lo la i gli le di e o ma in con per è un una".split()),
    "pt-BR": frozenset("o a os as de e ou mas em com para é um uma".split()),
    "tr": frozenset("ve veya ama bir bu da de için ile çok".split()),
    "id": frozenset("dan atau tetapi di ke dari yang untuk dengan adalah".split()),
    "ms": frozenset("dan atau tetapi di ke dari yang untuk dengan adalah".split()),
    "vi": frozenset("và hoặc nhưng của là trong cho với một các".split()),
    "ru": frozenset("и или но в на с к для это что не".split()),
    "uk": frozenset("і або але в на з до для це що не".split()),
    "ar": frozenset("في من إلى على و أو لكن أن إن ما لا".split()),
    "fa": frozenset("در از به و یا اما که این را".split()),
    "ur": frozenset("میں سے کو اور یا لیکن کہ یہ کا کی".split()),
    "hi": frozenset("में से को और या लेकिन कि यह का की".split()),
    "bn": frozenset("এ থেকে কে এবং বা কিন্তু যে এই র".split()),
    "ko": frozenset("그리고 또는 하지만 의 에 를 을 이 가".split()),
}
_EXCESSIVE_PUNCT = re.compile(r"([!?؟])\1{2,}|\.{4,}|…{2,}")
_CASED_SCRIPTS = frozenset({"latin", "cyrillic", "greek", "armenian", "georgian"})


@dataclass(frozen=True)
class Issue:
    cue_index: int
    code: str
    severity: str                       # error | warning | info
    detail: str
    measured: float | None = None
    limit: float | None = None


@dataclass(frozen=True)
class Suggestion:
    id: str
    cue_index: int
    code: str
    description_ar: str
    proposed_text: str | None = None
    proposed_start: float | None = None
    proposed_end: float | None = None
    # temporal split: the whole cue is replaced by these sequential cues.
    # Only ever applied on explicit approval of this suggestion id.
    proposed_cues: tuple[LineCue, ...] | None = None
    # merge: proposed_cues replaces cue_index..consumed_cue_index inclusive
    consumed_cue_index: int | None = None
    requires_review: bool = True        # never auto-applied


@dataclass
class QualityReport:
    issues: list[Issue] = field(default_factory=list)
    suggestions: list[Suggestion] = field(default_factory=list)
    metrics: list[dict] = field(default_factory=list)

    @property
    def counts(self) -> dict:
        out = {"error": 0, "warning": 0, "info": 0}
        for i in self.issues:
            out[i.severity] += 1
        return out

    @property
    def score(self) -> float:
        """100 minus weighted issues per cue; a triage number, not a quality claim."""
        if not self.metrics:
            return 100.0
        # info never penalises: on real files info is mostly normal style
        # (contiguous cues, sparse dialogue, unmeasured imported confidence)
        penalty = self.counts["error"] * 10 + self.counts["warning"] * 3
        return max(0.0, round(100 - penalty / len(self.metrics) * 10, 1))


_ASS_OVERRIDE = re.compile(r"\{\\[^}]*\}")
# a tag starts with a letter (or /letter): "5 < 10 and 10 > 5" is dialogue
# with inequality signs, not markup to strip from the visible text
_HTML_TAG = re.compile(r"</?[A-Za-z][^>]*>")
_INVISIBLE = dict.fromkeys(map(ord, "\u200b\u200c\u200d\ufeff\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069"))
_DIGITS = str.maketrans(
    "٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹०१२३४५६७८९০১২৩৪৫৬৭৮৯０１２３４５６７８９",
    "0123456789" * 5)


def visible_text(text: str) -> str:
    """Text a viewer actually reads: no ASS/HTML markup, entities decoded,
    bidi/zero-width controls removed, combining marks (Arabic tashkeel)
    not counted as separate reading characters."""
    out = html.unescape(_HTML_TAG.sub("", _ASS_OVERRIDE.sub("", text or "")))
    out = out.translate(_INVISIBLE)
    return "".join(ch for ch in out if unicodedata.category(ch) not in ("Mn", "Me"))


_SCRIPT_RANGES = (
    ("arabic", ((0x0600, 0x06FF), (0x0750, 0x077F), (0x08A0, 0x08FF),
                (0xFB50, 0xFDFF), (0xFE70, 0xFEFF))),
    ("devanagari", ((0x0900, 0x097F), (0xA8E0, 0xA8FF))),
    ("bengali", ((0x0980, 0x09FF),)),
    ("cyrillic", ((0x0400, 0x04FF), (0x0500, 0x052F), (0x2DE0, 0x2DFF),
                  (0xA640, 0xA69F), (0x1C80, 0x1C8F))),
    ("hiragana", ((0x3040, 0x309F), (0x1B001, 0x1B11F))),
    ("katakana", ((0x30A0, 0x30FF), (0x31F0, 0x31FF), (0xFF66, 0xFF9D))),
    ("hangul", ((0x1100, 0x11FF), (0x3130, 0x318F), (0xA960, 0xA97F),
                (0xAC00, 0xD7AF), (0xD7B0, 0xD7FF))),
    ("cjk", ((0x3400, 0x4DBF), (0x4E00, 0x9FFF), (0xF900, 0xFAFF),
             (0x20000, 0x2FA1F))),
    ("latin", ((0x0041, 0x005A), (0x0061, 0x007A), (0x00C0, 0x024F),
               (0x1E00, 0x1EFF), (0xFF21, 0xFF3A), (0xFF41, 0xFF5A))),
)


def _char_script(ch: str) -> str | None:
    cp = ord(ch)
    for script, ranges in _SCRIPT_RANGES:
        if any(lo <= cp <= hi for lo, hi in ranges):
            return script
    return None


def script_counts(text: str) -> dict[str, int]:
    """Alphabetic visible characters by script, for the 20 program
    languages. Numbers, punctuation and markup never count, so a line
    carrying only a foreign proper name is not condemned by its digits."""
    counts: dict[str, int] = {}
    for ch in visible_text(text):
        if ch.isalpha():
            script = _char_script(ch)
            if script:
                counts[script] = counts.get(script, 0) + 1
    return counts


def _decimal_text(value: Decimal) -> str:
    return format(value.normalize(), "f")


def _number_alternatives(token: str) -> frozenset[str]:
    """Possible canonical values of one written number.

    Subtitle locales disagree on separators: 1,000 / 1.000 / 1 000 can all
    be one thousand, while 3,5 and 3.50 are the same decimal. A separator
    followed by exactly three digits is genuinely ambiguous, so both
    readings are kept and comparison succeeds if any reading matches;
    a version-like 1.2.3 keeps its parts and is never read as a decimal.
    """
    token = token.replace("\u202f", " ").replace("\u00a0", " ")
    token = token.replace("'", "")
    sign = ""
    if token[:1] in ("-", "−"):
        sign, token = "-", token[1:]
    # Space is a thousands separator only in strict 3-digit groups;
    # otherwise the caller would have split a list such as "3 5".
    if " " in token:
        groups = token.split(" ")
        if all(len(g) == 3 and g.isdigit() for g in groups[1:]):
            token = "".join(groups)
        else:
            return frozenset({sign + token})
    try:
        if "." in token and "," in token:
            decimal_sep = "." if token.rfind(".") > token.rfind(",") else ","
            thousands_sep = "," if decimal_sep == "." else "."
            whole, frac = token.rsplit(decimal_sep, 1)
            whole = whole.replace(thousands_sep, "")
            return frozenset({sign + _decimal_text(Decimal(f"{whole}.{frac}"))})
        sep = "." if "." in token else "," if "," in token else None
        if sep is None:
            return frozenset({sign + _decimal_text(Decimal(token))})
        parts = token.split(sep)
        if len(parts) > 2:
            if all(len(p) == 3 and p.isdigit() for p in parts[1:]):
                return frozenset({sign + _decimal_text(Decimal("".join(parts)))})
            return frozenset({sign + ".".join(parts)})
        whole, frac = parts
        values = {sign + _decimal_text(Decimal(f"{whole}.{frac}"))}
        if len(frac) == 3 and frac.isdigit():
            values.add(sign + _decimal_text(Decimal(whole + frac)))
        return frozenset(values)
    except (InvalidOperation, ValueError):
        return frozenset({sign + token})


_NUMBER_RE = re.compile(
    r"(?<![0-9A-Za-z])[-−]?\d+(?:[.,]\d+)*(?:[ \u00a0\u202f']\d{3}(?!\d))*")


def _numbers(text: str) -> list[frozenset[str]]:
    """Numbers as sets of possible values, in order, across digit systems
    and locale separators (Arabic decimal/thousands marks included)."""
    normalized = (visible_text(text).translate(_DIGITS)
                  .replace("٫", ".").replace("٬", ",")
                  .replace("．", ".").replace("，", ","))
    out = []
    for match in _NUMBER_RE.finditer(normalized):
        token = match.group(0)
        # A hyphen between two numbers is a range, not a negative sign:
        # "3-5" is 3 and 5. The regex sees "-5" starting at the hyphen.
        if token[:1] in ("-", "−") and match.start() > 0 and \
                normalized[match.start() - 1].isdigit():
            token = token[1:]
        out.append(_number_alternatives(token))
    return out


# Tokens a translation must carry over unchanged: template placeholders,
# URLs, email addresses, handles and file names. Measured 2027-01-02 on
# the real Blender corpus (probe_line_quality_protected.py): none occur there,
# while dialogue dashes (3.02/100) and speaker labels (0.39/100) are
# natural published style whose form legitimately changes in translation
# (aligned dash-line count changed in 73.7% of source cues), so those are
# deliberately not checked. A hashtag is likewise localisable and absent.
_PROTECTED_PATTERNS = (
    ("url", re.compile(r"(?:https?://|www\.)[^\s<>\[\]\"']+", re.I)),
    ("email", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")),
    ("placeholder", re.compile(
        r"\{\{[A-Za-z_][\w.-]*(?::[^{}]+)?\}\}"
        r"|\$\{[A-Za-z_][\w.-]*\}"
        r"|\{(?:[A-Za-z_][\w.-]*|\d+)(?:[,:][^{}]+)?\}"
        r"|%\([A-Za-z_][\w.-]*\)[-+0-9.]*[sdifFeEgGxX]"
        r"|%(?:\d+\$)?[-+0-9.]*[sdifFeEgGxX]")),
    ("filename", re.compile(
        r"\b[\w-]+\.(?:srt|vtt|ass|mp4|mkv|mov|mp3|wav|pdf|docx?|xlsx?|zip|exe)\b",
        re.I)),
    ("mention", re.compile(r"(?<![\w@])@[^\W\d_][\w.]{1,30}", re.UNICODE)),
)


def protected_tokens(text: str) -> Counter:
    """Protected tokens as a multiset, overlaps counted once.

    Priority order matters: an email is not also a mention, and a file
    name inside a URL is part of the URL. Sentence punctuation stuck to
    a URL/email is not part of the token. Email and handle comparison is
    case-insensitive; placeholders, URLs and file names are exact,
    because changing their case can change what they resolve to."""
    visible = visible_text(text)
    found: list[tuple[int, int, str]] = []
    for kind, pattern in _PROTECTED_PATTERNS:
        for match in pattern.finditer(visible):
            start, end = match.span()
            token = match.group(0)
            if kind in ("url", "email", "mention"):
                stripped = token.rstrip(".,;:!?؟،)\"'»")
                end -= len(token) - len(stripped)
                token = stripped
            if any(start < taken_end and taken_start < end
                   for taken_start, taken_end, _ in found):
                continue
            if kind in ("email", "mention"):
                token = token.casefold()
            found.append((start, end, token))
    return Counter(token for _, _, token in sorted(found))


def display_columns(text: str) -> int:
    """On-screen width: CJK/fullwidth glyphs take two columns, so a
    25-character Chinese line is a 50-column line, not a short one."""
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
               for ch in visible_text(text) if ch != "\n")


def _has_markup(text: str) -> bool:
    return bool(_ASS_OVERRIDE.search(text or "") or _HTML_TAG.search(text or ""))


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", visible_text(text).strip().casefold())


def _wrap(text: str, width: int, max_lines: int = 2) -> str:
    """Balanced wrap: choose the split minimising the longest visible line,
    so a rewrap suggestion never itself breaks the line limit when a
    two-line split within the limit exists."""
    flat = re.sub(r"\s+", " ", text.replace("\n", " ")).strip()
    words = flat.split(" ")
    joiner = " "
    if len(words) == 1 and display_columns(flat) > width:
        # no-space script (zh/ja): break between characters, balanced,
        # and rejoin without inventing spaces the language does not use
        words, joiner = list(flat), ""
    if max_lines == 2 and len(words) > 1:
        best = None
        for k in range(1, len(words)):
            a, b = joiner.join(words[:k]), joiner.join(words[k:])
            score = max(display_columns(a), display_columns(b))
            if best is None or score < best[0]:
                best = (score, f"{a}\n{b}")
        if best and best[0] <= width:
            return best[1]
    if not joiner:
        return flat  # cannot fit two lines: caller proposes a timed split
    return "\n".join(textwrap.wrap(flat, width=width) or [text])


_SENTENCE_END = ".!?؟…"
_CLAUSE_END = "،,;:؛"


def _temporal_split(cue: LineCue, config: QualityConfig,
                    profile: LanguageProfile | None,
                    min_parts: int = 2) -> tuple[tuple[LineCue, ...] | None, str]:
    """Actual timed split of one cue into sequential cues, or (None, reason).

    Parts are contiguous inside the original window (gap==0 is normal
    published style), each part wraps within max_lines/max_chars, and time
    is allocated proportionally to visible characters so reading speed per
    part stays the cue's own speed — a split fixes line shape and over-long
    display, it does not pretend to fix a too-fast cue. Refuses by named
    reason instead of proposing parts that would themselves warn: markup
    (tags must not be cut), a single over-long word (words are not broken;
    zh/ja break between characters), or a window too short for every part
    to reach min_duration."""
    if _has_markup(cue.text):
        return None, "markup"
    duration = cue.end - cue.start
    if duration <= 0:
        return None, "invalid_timing"
    # original characters preserved (tashkeel included): visible_text is
    # for measuring, never for rewriting the user's text
    flat = re.sub(r"\s+", " ", cue.text.replace("\n", " ")).strip()
    if not visible_text(flat).strip():
        return None, "empty"
    space_delimited = profile.space_delimited if profile else (" " in flat)
    if space_delimited:
        tokens, joiner = flat.split(" "), " "
        if len(tokens) < 2:
            return None, "single_word"
        if max(display_columns(t) for t in tokens) > config.max_chars_per_line:
            return None, "single_word_too_long"
    else:
        tokens, joiner = list(flat), ""
    capacity = config.max_chars_per_line * config.max_lines
    total_cols = display_columns(flat)
    parts_needed = max(min_parts, math.ceil(total_cols / capacity))
    if duration > config.max_duration:
        parts_needed = max(parts_needed,
                           math.ceil(duration / config.max_duration))
    if parts_needed < 2:
        return None, "not_needed"
    if parts_needed > len(tokens):
        return None, "not_enough_tokens"
    if duration < parts_needed * config.min_duration:
        return None, "window_too_short"

    # Partition tokens into contiguous chunks: balanced columns, preferring
    # breaks after sentence/clause punctuation. DP over tokens; a chunk over
    # capacity is priced out, never silently accepted. Word granularity can
    # make an 84-column chunk need 3 lines (8+9 short words), so a failed
    # fit retries with one more part instead of refusing outright.
    n = len(tokens)
    col = [display_columns(t) + (1 if joiner else 0) for t in tokens]
    prefix = [0]
    for c in col:
        prefix.append(prefix[-1] + c)
    max_parts = min(n, int(duration / config.min_duration),
                    parts_needed + 5)
    wrapped = None
    for m in range(parts_needed, max_parts + 1):
        target = total_cols / m
        INF = float("inf")
        # dp[k][j] = best cost partitioning first j tokens into k chunks
        dp = [[INF] * (n + 1) for _ in range(m + 1)]
        cut = [[None] * (n + 1) for _ in range(m + 1)]
        dp[0][0] = 0.0
        for k in range(1, m + 1):
            for j in range(k, n + 1):
                for i in range(k - 1, j):
                    if dp[k - 1][i] == INF:
                        continue
                    chunk_cols = prefix[j] - prefix[i] - (1 if joiner else 0)
                    if chunk_cols > capacity:
                        continue
                    cost = dp[k - 1][i] + ((chunk_cols - target) / target) ** 2
                    if j < n:  # break quality after token j-1: a sentence
                        # break beats moderate imbalance, never an extreme
                        # one (80/10 still loses to balanced)
                        last = tokens[j - 1].rstrip("\"'”»)]")
                        if last and last[-1] in _SENTENCE_END:
                            cost -= 0.35
                        elif last and last[-1] in _CLAUSE_END:
                            cost -= 0.15
                    if cost < dp[k][j]:
                        dp[k][j], cut[k][j] = cost, i
        if dp[m][n] == INF:
            continue
        bounds, j = [], n
        for k in range(m, 0, -1):
            i = cut[k][j]
            bounds.append((i, j))
            j = i
        chunks = [joiner.join(tokens[i:j]) for i, j in reversed(bounds)]
        attempt = []
        for chunk in chunks:
            w = _wrap(chunk, config.max_chars_per_line, config.max_lines)
            lines = w.split("\n")
            if len(lines) > config.max_lines or max(
                    display_columns(l) for l in lines) > config.max_chars_per_line:
                attempt = None
                break
            attempt.append(w)
        if attempt is not None:
            wrapped = attempt
            break
    if wrapped is None:
        return None, "chunk_does_not_fit"

    weights = [max(1, len(visible_text(w).replace("\n", ""))) for w in wrapped]
    # Bounded proportional allocation: every part at least min_duration
    # (and, when the cue's own reading speed is within limit, at least the
    # time its characters need at max_cps), at most max_duration — so a
    # split of an over-long cue does not leave a part still over-long.
    total_chars = sum(weights)
    speed_ok = total_chars / duration <= config.max_cps
    lower = [max(config.min_duration,
                 w / config.max_cps if speed_ok else 0.0) for w in weights]
    if sum(lower) > duration:
        lower = [config.min_duration] * len(weights)
    upper = [config.max_duration] * len(weights)
    alloc = list(lower)
    remaining = duration - sum(alloc)
    active = [i for i in range(len(weights)) if alloc[i] < upper[i]]
    while remaining > 1e-9 and active:
        share_w = sum(weights[i] for i in active)
        pool = remaining
        progressed = False
        for i in list(active):
            give = min(pool * weights[i] / share_w, upper[i] - alloc[i])
            if give > 1e-12:
                alloc[i] += give
                remaining -= give
                progressed = True
            if alloc[i] >= upper[i] - 1e-12:
                active.remove(i)
        if not progressed:
            break
    if remaining > 1e-6:  # duration beyond n*max_duration: parts_needed
        return None, "window_too_short"  # already prevents this; named anyway
    out, cursor = [], cue.start
    for idx, w in enumerate(wrapped):
        end = cue.end if idx == len(wrapped) - 1 else round(cursor + alloc[idx], 3)
        out.append(LineCue(
            start=round(cursor, 3), end=round(end, 3), text=w,
            # source alignment across a split is a human judgement: parts
            # carry no source_text rather than an invented alignment
            source_text=None, confidence=cue.confidence,
            speaker=cue.speaker, language=cue.language))
        cursor = end
    if any(p.end - p.start < config.min_duration - 1e-9 for p in out):
        return None, "window_too_short"
    return tuple(out), ""


_BRACKET_PAIRS = (("(", ")"), ("[", "]"), ("{", "}"), ("«", "»"),
                  ("“", "”"), ("「", "」"), ("『", "』"), ("【", "】"))


def _unbalanced_brackets(text: str) -> bool:
    """Bracket/quote pairs that do not balance in the visible text.
    Apostrophes are excluded: c'est / don't are not quotes. Measured
    0.10/100 cues on the real corpus, so this does not flood style."""
    v = visible_text(text)
    return any(v.count(a) != v.count(b) for a, b in _BRACKET_PAIRS)


_FORMAT_TAG = re.compile(r"<(/?)(i|b|u|font)\b[^>]*>", re.I)


def _unbalanced_markup(text: str) -> bool:
    """Formatting tags / ASS overrides that never close (or close wrongly).

    Measured zero on the real corpus, so this names a broken import, not
    published style. <br> and positioning tags are not formatting pairs."""
    if "{\\" in (text or "") and "}" not in text:
        return True
    stack: list[str] = []
    for closing, name in _FORMAT_TAG.findall(text or ""):
        name = name.lower()
        if closing:
            if not stack or stack.pop() != name:
                return True
        else:
            stack.append(name)
    return bool(stack)


def _wrap_fits(wrapped: str, config: QualityConfig) -> bool:
    lines = wrapped.split("\n")
    return (len(lines) <= config.max_lines and max(
        (display_columns(l) for l in lines), default=0)
        <= config.max_chars_per_line)


def _merge_candidate(cues, i, config, profile):
    """Actual merge of a too-short cue with its neighbour, or None.

    Only when one cue is under min_duration (flashing) and the merged
    cue creates no new warning: contiguous-ish gap, same language and
    speaker, no markup/dialogue-dash/SDH brackets/near-duplicate, the
    combined text wraps within limits and reads within CPS. Measured
    trigger rate 1.18/100 cues on the real corpus; merging every short
    pair (6.92/100) would flood published style, so it is not proposed.
    """
    a, b = cues[i], cues[i + 1]
    if not all(math.isfinite(v) for v in (a.start, a.end, b.start, b.end)):
        return None
    dur_a, dur_b = a.end - a.start, b.end - b.start
    gap = b.start - a.end
    if dur_a <= 0 or dur_b <= 0 or a.start < 0 or not 0 <= gap <= 0.5:
        return None
    if min(dur_a, dur_b) >= config.min_duration:
        return None
    if a.speaker and b.speaker and a.speaker != b.speaker:
        return None
    if _has_markup(a.text) or _has_markup(b.text):
        return None
    if (a.source_text is None) != (b.source_text is None):
        return None  # partial source alignment must not be lost silently
    sep = " " if (profile is None or profile.space_delimited) else ""
    flats = []
    for cue in (a, b):
        flat = re.sub(r"\s+", " ", visible_text(cue.text).replace("\n", " ")).strip()
        if not flat or re.match(r"[-–—]\s", flat):
            return None  # empty, or a dialogue turn: different speaker
        if (flat[0], flat[-1]) in (("[", "]"), ("(", ")")):
            return None  # SDH sound description stands alone
        flats.append(flat)
    if SequenceMatcher(None, _norm(a.text), _norm(b.text)).ratio() \
            >= config.repeat_similarity:
        return None  # near-duplicate is a delete-review, never a merge
    combined_duration = b.end - a.start
    if combined_duration > config.max_duration:
        return None
    text = sep.join(flats) if sep else "".join(flats)
    if len(visible_text(text)) / combined_duration > config.max_cps:
        return None
    wrapped = text if display_columns(text) <= config.max_chars_per_line \
        else _wrap(text, config.max_chars_per_line, config.max_lines)
    if not _wrap_fits(wrapped, config):
        return None
    source = None
    if a.source_text is not None:
        src = [re.sub(r"\s+", " ", visible_text(c.source_text).replace("\n", " ")).strip()
               for c in (a, b)]
        source = sep.join(src) if sep else "".join(src)
    confidence = (min(a.confidence, b.confidence)
                  if a.confidence is not None and b.confidence is not None
                  else None)
    return LineCue(start=a.start, end=b.end, text=wrapped,
                   source_text=source, confidence=confidence,
                   speaker=a.speaker or b.speaker,
                   language=a.language or b.language)


def _is_real(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _validate_config(cfg) -> None:
    """Corrupt limits refuse by name: text/NaN/zero/fractional counts are
    never silently coerced, and min_duration 0 would divide the split."""
    if not isinstance(cfg, QualityConfig):
        raise ValueError("invalid_config:not_a_quality_config")
    ints = (cfg.max_chars_per_line, cfg.max_lines, cfg.flat_min_lines)
    reals = (cfg.max_cps, cfg.min_duration, cfg.max_duration, cfg.min_gap,
             cfg.large_gap, cfg.low_confidence, cfg.repeat_similarity,
             cfg.min_translation_ratio)
    if any(not isinstance(v, int) or isinstance(v, bool) or v <= 0
           for v in ints) \
            or any(not _is_real(v) or not math.isfinite(v) for v in reals) \
            or not _is_real(cfg.max_wpm) or not cfg.max_wpm > 0 \
            or cfg.max_cps <= 0 or cfg.min_duration <= 0 \
            or cfg.max_duration < cfg.min_duration or cfg.min_gap < 0 \
            or cfg.large_gap < 0 or not 0 <= cfg.low_confidence <= 1 \
            or not 0 <= cfg.repeat_similarity <= 1 \
            or cfg.min_translation_ratio < 0:
        raise ValueError("invalid_config")


def _validate_cue(i: int, cue) -> None:
    """A cue without timing/text of the right type refuses by name;
    non-finite timing is an invalid_timing issue, not a shape error."""
    if not isinstance(cue, LineCue) \
            or not _is_real(cue.start) or not _is_real(cue.end) \
            or not isinstance(cue.text, str) \
            or not (cue.source_text is None
                    or isinstance(cue.source_text, str)) \
            or not (cue.confidence is None or _is_real(cue.confidence)) \
            or not (cue.speaker is None or isinstance(cue.speaker, str)) \
            or not (cue.language is None or isinstance(cue.language, str)):
        raise ValueError(f"invalid_cue:{i}")


def analyze(cues: list[LineCue], config: QualityConfig | None = None,
            language: str | None = None, cancel=None) -> QualityReport:
    """Analyse cues. Language resolution per cue: cue.language, else the
    ``language`` argument, else generic limits. An explicit ``config``
    overrides profile limits for every cue (language still drives wrap,
    digits and direction facts). Unknown tags refuse by name."""
    if cues is None or isinstance(cues, (str, bytes)):
        raise ValueError("invalid_cue:cues_not_a_list")
    try:
        cues = list(cues)   # materialise: a generator is not an empty file
    except TypeError:
        raise ValueError("invalid_cue:cues_not_a_list") from None
    for i, cue in enumerate(cues):
        _validate_cue(i, cue)
    if config is not None:
        _validate_config(config)
    report = QualityReport()
    cues_all = cues
    default_profile = language_profile(language)  # raises on unknown tag
    profiles = [language_profile(c.language) or default_profile for c in cues]
    configs = [config if config is not None
               else (prof.config() if prof else QualityConfig())
               for prof in profiles]
    config = configs[0] if configs else QualityConfig()  # file-level checks
    flat_values = [c.confidence for c in cues
                   if c.confidence is not None and math.isfinite(c.confidence)]
    flat = (len(flat_values) >= config.flat_min_lines
            and len(set(flat_values)) == 1)
    if cues and all(c.confidence is None for c in cues):
        # imported subtitle files carry no confidence at all: one file-level
        # info, not one per cue (that was 100/100 cues on the real corpus)
        report.issues.append(Issue(-1, "confidence_unmeasured", "info",
                                   "ثقة غير مقاسة في الملف كله"))
    # first translation seen per repeated source line, for consistency:
    # only long sources count — "Yes." legitimately translates many ways
    _first_translation: dict[str, tuple[int, str]] = {}

    for i, cue in enumerate(cues):
        _poll_cancel(cancel, i)
        config = configs[i]
        profile = profiles[i]
        timing_finite = math.isfinite(cue.start) and math.isfinite(cue.end)
        duration = cue.end - cue.start if timing_finite else float("nan")
        visible = visible_text(cue.text)
        chars = len(visible.replace("\n", ""))
        words = len(visible.split())
        cps = chars / duration if duration > 0 else float("inf")
        wpm = words / duration * 60 if duration > 0 else float("inf")
        lines = visible.split("\n") if visible else [""]
        scripts = script_counts(cue.text)
        script_total = sum(scripts.values())
        expected_share = (
            sum(scripts.get(s, 0) for s in profile.expected_scripts)
            / script_total if profile and script_total else None)
        report.metrics.append({
            "index": i,
            "duration": round(duration, 3) if timing_finite else None,
            "chars": chars,
            "columns": display_columns(cue.text),
            "language": profile.tag if profile else None,
            "rtl": profile.rtl if profile else None,
            "script_counts": scripts,
            "expected_script_share": (round(expected_share, 3)
                                      if expected_share is not None else None),
            "cps": round(cps, 1) if math.isfinite(cps) else None,
            "wpm": (round(wpm) if math.isfinite(wpm)
                    and (profile is None or profile.space_delimited) else None),
            "lines": len(lines),
            "protected_tokens": sorted(protected_tokens(cue.text).elements()),
            "confidence": (cue.confidence if cue.confidence is not None
                           and math.isfinite(cue.confidence) else None),
        })

        def add(code, severity, detail, measured=None, limit=None):
            report.issues.append(Issue(i, code, severity, detail, measured, limit))

        suggested_codes: set[str] = set()

        def suggest(code, desc, text=None, start=None, end=None, cues=None, consumed=None):
            if code in suggested_codes:
                return
            suggested_codes.add(code)
            # The id binds the approval to this exact cue content and
            # proposal: if the file changes between check and apply, the
            # old id is unknown and refused, never applied to new text.
            span = [cue] + ([cues_all[consumed]]
                            if consumed is not None else [])
            basis = repr((span, text, start, end, cues)).encode("utf-8")
            digest = hashlib.sha256(basis).hexdigest()[:10]
            report.suggestions.append(Suggestion(
                id=f"{i}:{code}@{digest}", cue_index=i, code=code,
                description_ar=desc,
                proposed_text=text, proposed_start=start, proposed_end=end,
                proposed_cues=cues, consumed_cue_index=consumed))

        _SPLIT_REFUSAL_AR = {
            "markup": "النص فيه تنسيق لا يُقطع آليًا",
            "single_word": "كلمة واحدة لا تُكسر",
            "single_word_too_long": "كلمة واحدة أطول من حد السطر لا تُكسر آليًا",
            "window_too_short": "مدة العرض أقصر من أن تحمل أجزاءً بالحد الأدنى — مدّ العرض أو اختصر أولًا",
            "invalid_timing": "التوقيت غير صالح",
            "empty": "لا نص",
            "not_enough_tokens": "النص أقصر من أن يُقسّم",
            "no_balanced_partition": "لا تقسيم متوازن داخل الحد",
            "chunk_does_not_fit": "جزء لا يكفيه سطران",
            "not_needed": "لا حاجة للتقسيم",
        }

        def suggest_split(min_parts=2):
            """One actual timed-split suggestion per cue, or a named
            review-only refusal — never a split that creates new warnings."""
            if "split_cue" in suggested_codes or "review_split_cue" in suggested_codes:
                return
            parts, reason = _temporal_split(cue, config, profile, min_parts)
            if parts is None:
                suggest("review_split_cue",
                        "تقسيم زمني بمراجعة يدوية: "
                        + _SPLIT_REFUSAL_AR.get(reason, reason))
                return
            desc = (f"تقسيم زمني فعلي إلى {len(parts)} سطور متتالية داخل نفس "
                    f"مدة العرض، والوقت متناسب مع طول كل جزء")
            if duration > 0 and cps > config.max_cps:
                desc += " — سرعة القراءة تفضل عالية، التقسيم يصلح شكل السطر لا السرعة"
            if cue.source_text is not None:
                desc += " — راجع مقابلة نص المصدر بعد التقسيم"
            suggest("split_cue", desc, cues=parts)

        def suggest_timing_extension(code: str, target_duration: float,
                                     base_desc: str) -> bool:
            """Extend display into the room after the cue first (appearance
            sync is preserved), then into the room before it. Returns True
            only when the full target is reached; a partial extension is
            named partial, never described as comfortable. The target is
            capped at max_duration so the fix creates no too-long cue.
            Measured on the real corpus: 42 too-fast cues are fixable only
            from the room before, 20 flashing cues likewise."""
            target = min(target_duration, config.max_duration)
            need = target - duration
            if need <= 1e-9:
                return True
            earliest = cue.start
            if i and math.isfinite(cues[i - 1].end) \
                    and cue.start - cues[i - 1].end > config.min_gap:
                earliest = max(0.0, cues[i - 1].end + config.min_gap)
            latest = cue.end
            if i + 1 < len(cues):
                if math.isfinite(cues[i + 1].start):
                    latest = max(cue.end, cues[i + 1].start - config.min_gap)
            else:
                latest = cue.end + need  # last cue: room after, as before
            after = min(need, max(0.0, latest - cue.end))
            before = min(need - after, max(0.0, cue.start - earliest))
            if after + before <= 1e-9:
                return False
            # round inward to whole milliseconds: never eat the min gap
            start = math.ceil((cue.start - before) * 1000) / 1000 \
                if before > 0 else None
            end = math.floor((cue.end + after) * 1000) / 1000 \
                if after > 0 else None
            gained = (cue.start - start if start is not None else 0.0) + \
                     (end - cue.end if end is not None else 0.0)
            full = gained >= need - 0.002
            desc = base_desc
            if before > 0 and after > 0:
                desc += " (من الفراغ قبل السطر وبعده)"
            elif before > 0:
                desc += " (من الفراغ قبل السطر)"
            if not full:
                desc += " — مدّ جزئي فقط، ما زال دون المريح"
            suggest(code, desc, start=start, end=end)
            return full

        # --- timing ---
        if not timing_finite or cue.start < 0 or duration <= 0:
            add("invalid_timing", "error",
                "توقيت غير صالح: بداية سالبة أو غير منتهية أو نهاية قبل البداية",
                round(duration, 3) if timing_finite else None, 0)
        elif duration < config.min_duration:
            add("too_short", "warning", "مدة عرض قصيرة جدًا", round(duration, 2), config.min_duration)
            # same target the reading-speed fix uses, so approving both
            # writes identical values instead of conflicting
            suggest_timing_extension(
                "extend_duration",
                max(config.min_duration, chars / config.max_cps),
                "مدّ مدة العرض في الفراغ المتاح")
        elif duration > config.max_duration:
            add("too_long", "warning", "مدة عرض طويلة جدًا", round(duration, 2), config.max_duration)
            if chars >= 20:
                suggest_split()

        if i:
            if timing_finite and math.isfinite(cues[i - 1].start) \
                    and cue.start < cues[i - 1].start:
                # distinct from overlap: the file itself is out of order,
                # and re-sorting is a human call (source/speaker alignment)
                add("out_of_order", "error",
                    "السطر يبدأ قبل بداية السطر السابق — الملف غير مرتب زمنيًا",
                    round(cues[i - 1].start - cue.start, 2), 0)
                suggest("review_sort_order",
                        "مراجعة ترتيب السطور يدويًا — لا إعادة فرز آلية")
            gap = cue.start - cues[i - 1].end
            if gap < 0:
                add("overlap", "error", "تداخل مع السطر السابق", round(-gap, 2), 0)
                new_start = round(cues[i - 1].end + config.min_gap, 3)
                if cue.end - new_start >= config.min_duration:
                    suggest("shift_after_previous", "إزاحة البداية بعد نهاية السابق",
                            start=new_start)
                else:
                    # shifting would itself create a too-short/invalid cue
                    suggest("review_overlap",
                            "مراجعة التداخل يدويًا — الإزاحة وحدها تجعل السطر قصيرًا جدًا")
            elif 0 < gap < config.min_gap:
                # gap == 0 is contiguous display, 23.7% of real published cues
                add("gap_too_small", "warning", "فجوة صغيرة جدًا بين سطرين",
                    round(gap, 3), config.min_gap)
                new_start = math.ceil(
                    (cues[i - 1].end + config.min_gap) * 1000) / 1000
                new_duration = cue.end - new_start
                if new_duration >= config.min_duration and \
                        chars / new_duration <= config.max_cps:
                    # 202 of 220 measured cases fix this way; the rest
                    # would trade the flash for a too-short/too-fast cue
                    suggest("shift_for_min_gap",
                            "إزاحة البداية قليلًا حتى فجوة مريحة بين السطرين",
                            start=new_start)
                else:
                    suggest("review_min_gap",
                            "مراجعة الفجوة يدويًا — الإزاحة وحدها تقصّر السطر أو تسرّع قراءته")
            elif config.large_gap and gap > config.large_gap:
                add("large_gap", "info", "فجوة كبيرة — احتمال كلام فائت",
                    round(gap, 2), config.large_gap)

        # --- text shape / reading speed ---
        if not visible.strip():
            add("empty_text", "error", "سطر فارغ")
        if profile and script_total >= 8 and expected_share is not None \
                and expected_share < 0.5:
            # A declared-language cue written mostly in another script is
            # usually untranslated text or a wrong language tag. Eight
            # letters and a majority threshold keep foreign proper names
            # and terms from flooding real files (measured on the corpus).
            add("script_mismatch", "warning",
                f"أغلب حروف السطر ليست بخط {profile.name_ar} المعلنة — "
                "احتمال نص غير مترجم أو وسم لغة غلط",
                round(expected_share, 2), 0.5)
            suggest("review_script_mismatch",
                    "مراجعة لغة السطر وترجمته — لا تغيير آلي")
        longest = max((display_columns(l) for l in lines), default=0)
        if longest > config.max_chars_per_line:
            add("line_too_long", "warning", "سطر أطول من الحد",
                longest, config.max_chars_per_line)
            if _has_markup(cue.text):
                # rewrapping raw markup can break tags/overrides: human edit
                suggest("review_rewrap_markup", "إعادة تقسيم يدوية — النص فيه تنسيق لا يُلمس آليًا")
            else:
                wrapped = _wrap(cue.text, config.max_chars_per_line, config.max_lines)
                if wrapped != cue.text and _wrap_fits(wrapped, config):
                    suggest("rewrap", "إعادة تقسيم السطر على سطرين متوازنين", text=wrapped)
                else:
                    # does not fit two lines (incl. zh/ja where _wrap
                    # returns the text unchanged): actual timed split
                    suggest_split()
        if len(lines) > config.max_lines:
            add("too_many_lines", "warning", "أكثر من سطرين على الشاشة",
                len(lines), config.max_lines)
            if _has_markup(cue.text):
                suggest("review_rewrap_markup", "إعادة تقسيم يدوية — النص فيه تنسيق لا يُلمس آليًا")
            else:
                wrapped = _wrap(cue.text, config.max_chars_per_line, config.max_lines)
                if wrapped != cue.text and _wrap_fits(wrapped, config):
                    suggest("rewrap", "إعادة تقسيم السطر على سطرين متوازنين", text=wrapped)
                else:
                    suggest_split()
        if duration > 0 and cps > config.max_cps:
            add("reading_too_fast", "warning", "سرعة قراءة عالية (حروف/ثانية)",
                round(cps, 1), config.max_cps)
            full = suggest_timing_extension(
                "extend_for_reading",
                max(config.min_duration, chars / config.max_cps),
                "مدّ العرض حتى سرعة قراءة مريحة")
            if not full:
                suggest("shorten_or_split", "اختصار النص أو تقسيمه — بمراجعة بشرية")
        if (duration > 0 and wpm > config.max_wpm
                and (profile is None or profile.space_delimited)):
            add("wpm_too_fast", "info", "سرعة قراءة عالية (كلمة/دقيقة)",
                round(wpm), config.max_wpm)

        # --- text hygiene (measured rare on real files, not style) ---
        if _unbalanced_brackets(cue.text):
            add("unbalanced_brackets", "warning",
                "أقواس أو علامات اقتباس غير متوازنة في السطر")
            suggest("review_brackets", "مراجعة الأقواس — لا إغلاق آلي")
        if _unbalanced_markup(cue.text):
            add("unbalanced_markup", "warning",
                "وسوم تنسيق أو تجاوزات ASS غير مغلقة في السطر")
            suggest("review_markup", "مراجعة التنسيق — لا إغلاق آلي")
        if any(ch in cue.text for ch in "\u202d\u202e"):
            # bidi overrides can make the shown order differ from the
            # stored text; zero on the real corpus, never published style
            add("bidi_override", "warning",
                "حروف تجاوز اتجاه (bidi override) في النص — العرض قد يختلف عن المخزن")
            suggest("review_bidi_override",
                    "مراجعة حروف الاتجاه — لا حذف آلي")
        if "�" in cue.text or any(
                ord(ch) < 32 and ch not in "\n\t" for ch in cue.text):
            add("broken_characters", "warning",
                "حروف مكسورة الترميز أو حروف تحكم في النص")
            suggest("review_broken_characters",
                    "مراجعة الحروف المكسورة — احتمال ترميز تالف")
        if len(lines) == 2 and display_columns(lines[0]) >= 20 \
                and len(lines[1].split()) == 1 \
                and display_columns(lines[1]) <= 4:
            add("orphan_line", "info",
                "سطر ثانٍ يتيم: كلمة قصيرة وحدها تحت سطر طويل",
                display_columns(lines[1]), 4)
            if not _has_markup(cue.text):
                wrapped = _wrap(cue.text, config.max_chars_per_line,
                                config.max_lines)
                if wrapped != cue.text and _wrap_fits(wrapped, config):
                    suggest("rewrap", "إعادة تقسيم متوازنة تزيل السطر اليتيم",
                            text=wrapped)

        # --- consistency / style hygiene (probe-measured rare) ---
        flat_visible = " ".join(visible.split())
        if flat_visible and not any(ch.isalnum() for ch in flat_visible):
            # punctuation/music only: shows on screen, says nothing
            add("punctuation_only", "warning",
                "سطر ترقيم أو رموز فقط بلا كلام")
            suggest("review_punctuation_only",
                    "مراجعة سطر الرموز — لا حذف آلي")
        if _EXCESSIVE_PUNCT.search(visible):
            add("excessive_punctuation", "info",
                "ترقيم مفرط متكرر في السطر")
            if not _has_markup(cue.text):
                cleaned = re.sub(r"([!?؟])\1{2,}", r"\1", cue.text)
                cleaned = re.sub(r"\.{4,}|…{2,}", "…", cleaned)
                if cleaned != cue.text:
                    suggest("normalize_punctuation",
                            "تخفيف الترقيم المفرط إلى علامة واحدة — بمراجعة",
                            text=cleaned)
            else:
                suggest("review_punctuation",
                        "مراجعة الترقيم يدويًا — النص فيه تنسيق")
        if profile and profile.script in _CASED_SCRIPTS:
            letters = [ch for ch in visible if ch.isalpha()]
            # >=3 words: an acronym or SDH label alone is not shouting;
            # measured 0.28/100 on real files. Review only — names and
            # deliberate emphasis must not be lower-cased by a machine.
            if len(letters) >= 12 and len(visible.split()) >= 3 \
                    and all(ch.isupper() for ch in letters):
                add("all_caps", "info",
                    "السطر كله بحروف كبيرة — أصعب في القراءة")
                suggest("review_all_caps",
                        "مراجعة الحروف الكبيرة — لا تغيير حالة آلي")
        if profile and len(lines) >= 2:
            fw = LINE_END_FUNCTION_WORDS.get(profile.tag)
            if fw:
                tail = re.findall(r"[^\W\d_]+", lines[0].casefold())
                if tail and tail[-1] in fw:
                    add("line_ends_function_word", "info",
                        "السطر الأول ينتهي بكلمة وظيفية معلّقة — كسر سطر سيئ")
                    if not _has_markup(cue.text):
                        wrapped = _wrap(cue.text, config.max_chars_per_line,
                                        config.max_lines)
                        wtail = re.findall(
                            r"[^\W\d_]+",
                            wrapped.split("\n")[0].casefold())
                        if wrapped != cue.text and _wrap_fits(wrapped, config) \
                                and not (wtail and wtail[-1] in fw):
                            suggest("rewrap",
                                    "إعادة تقسيم لا تترك كلمة وظيفية معلّقة",
                                    text=wrapped)
        if cue.text != cue.text.strip() or "\t" in cue.text \
                or "  " in cue.text.replace("\n", " "):
            add("space_hygiene", "info",
                "مسافات زائدة أو تاب في النص")
            if not _has_markup(cue.text):
                cleaned = "\n".join(
                    re.sub(r"[ \t]{2,}", " ", ln).strip()
                    for ln in cue.text.split("\n")).strip()
                if cleaned and cleaned != cue.text:
                    suggest("normalize_spaces",
                            "تنظيف المسافات الزائدة — بمراجعة", text=cleaned)
            else:
                suggest("review_spaces",
                        "مراجعة المسافات يدويًا — النص فيه تنسيق")

        # --- merge a flashing cue with its neighbour ---
        if i + 1 < len(cues) and configs[i + 1] == config and \
                (profiles[i + 1] is None and profile is None or
                 profiles[i + 1] is not None and profile is not None
                 and profiles[i + 1].tag == profile.tag):
            merged = _merge_candidate(cues, i, config, profile)
            if merged is not None:
                add("mergeable_short_cues", "info",
                    "سطر قصير جدًا يمكن دمجه مع جاره بلا كسر حدود القراءة",
                    round(min(duration, cues[i + 1].end - cues[i + 1].start), 2),
                    config.min_duration)
                suggest("merge_cues",
                        f"دمج السطرين {i + 1} و{i + 2} في سطر واحد "
                        f"({merged.start:.2f}–{merged.end:.2f}ث) — بمراجعة",
                        cues=(merged,), consumed=i + 1)

        # --- repetition ---
        if i and cue.text.strip():
            sim = SequenceMatcher(None, _norm(cues[i - 1].text), _norm(cue.text)).ratio()
            if sim >= config.repeat_similarity:
                add("repeated_line", "warning", "تكرار شبه مطابق للسطر السابق",
                    round(sim, 2), config.repeat_similarity)
                suggest("review_duplicate", "مراجعة حذف التكرار — لا حذف تلقائي")

        # --- confidence ---
        if cue.confidence is None:
            if flat_values:
                # mixed file: name the unmeasured cues; all-unmeasured is
                # one file-level info above
                add("confidence_unmeasured", "info", "ثقة غير مقاسة لهذا السطر")
        elif not math.isfinite(cue.confidence) or not 0.0 <= cue.confidence <= 1.0:
            add("confidence_out_of_range", "error", "ثقة خارج 0..1",
                cue.confidence if math.isfinite(cue.confidence) else None)
        elif cue.confidence < config.low_confidence:
            add("low_confidence", "warning", "ثقة منخفضة — يحتاج مراجعة استماع",
                cue.confidence, config.low_confidence)
        if flat and cue.confidence is not None:
            add("flat_confidence", "warning",
                "نفس الثقة على كل السطور — احتمال سطور مخترعة", cue.confidence)

        # --- incomplete translation ---
        if cue.source_text is not None:
            src, tgt = visible_text(cue.source_text).strip(), visible.strip()
            if src and not tgt:
                add("translation_missing", "error", "ترجمة مفقودة")
            elif src and _norm(src) == _norm(tgt) and any(
                    ch.isalpha() for ch in src):
                add("translation_identical", "warning", "الترجمة مطابقة للمصدر")
            elif src and len(tgt) < len(src) * config.min_translation_ratio:
                add("translation_too_short", "warning", "ترجمة أقصر من نصف المصدر",
                    len(tgt), round(len(src) * config.min_translation_ratio))
            if src and tgt and len(src) >= 20:
                key = _norm(src)
                first = _first_translation.get(key)
                if first is None:
                    _first_translation[key] = (i, _norm(tgt))
                elif first[1] != _norm(tgt):
                    add("inconsistent_translation", "info",
                        f"نفس سطر المصدر تُرجم بشكل مختلف عن السطر "
                        f"{first[0] + 1} — راجع اتساق المصطلحات")
                    suggest("review_inconsistent_translation",
                            "مراجعة اتساق الترجمة — الاختلاف قد يكون مقصودًا بالسياق")
            src_nums, tgt_nums = _numbers(src), _numbers(tgt)
            if src_nums and (len(src_nums) != len(tgt_nums) or any(
                    not (a & b) for a, b in zip(src_nums, tgt_nums))):
                add("numbers_mismatch", "warning", "أرقام المصدر لا تطابق الترجمة")
            src_tokens = protected_tokens(cue.source_text)
            tgt_tokens = protected_tokens(cue.text)
            if src_tokens != tgt_tokens:
                # Multiset, not order: a language may legitimately move
                # {name} earlier in the sentence, but dropping, renaming,
                # duplicating or inventing one breaks the rendered line.
                missing = sorted((src_tokens - tgt_tokens).elements())
                added = sorted((tgt_tokens - src_tokens).elements())
                parts = []
                if missing:
                    parts.append("مفقود: " + "، ".join(missing[:4]))
                if added:
                    parts.append("زائد: " + "، ".join(added[:4]))
                add("protected_tokens_mismatch", "warning",
                    "رموز محمية لا تطابق المصدر (" + "؛ ".join(parts) + ")",
                    sum((src_tokens - tgt_tokens).values())
                    + sum((tgt_tokens - src_tokens).values()), 0)
                suggest("review_protected_tokens",
                        "مراجعة الرموز المحمية يدويًا — لا استبدال آلي")

    return report


def apply_approved(cues: list[LineCue], report: QualityReport,
                   approved_ids: set[str], cancel=None) -> list[LineCue]:
    """Apply only explicitly approved suggestions; unknown ids are refused.

    The id binds the exact cue content and proposal it was issued for, so
    that binding is re-verified against the cues handed in here: a stale
    report applied to edited (or fewer) cues refuses as unknown, never
    overwrites the edit by index. A review-only suggestion has nothing to
    apply and refuses on every surface, as the panel already did."""
    cues = list(cues)
    by_id = {s.id: s for s in report.suggestions}
    unknown = approved_ids - by_id.keys()
    if unknown:
        raise ValueError(
            f"unknown_suggestion_ids:{sorted(unknown, key=repr)}")
    for sid in sorted(approved_ids):
        s = by_id[sid]
        last = s.consumed_cue_index if s.consumed_cue_index is not None \
            else s.cue_index
        if not 0 <= s.cue_index < len(cues) \
                or not s.cue_index <= last < len(cues):
            raise ValueError(f"unknown_suggestion_ids:{[sid]}")
        span = [cues[s.cue_index]] + ([cues[s.consumed_cue_index]]
                                      if s.consumed_cue_index is not None
                                      else [])
        basis = repr((span, s.proposed_text, s.proposed_start,
                      s.proposed_end, s.proposed_cues)).encode("utf-8")
        digest = hashlib.sha256(basis).hexdigest()[:10]
        if sid != f"{s.cue_index}:{s.code}@{digest}":
            raise ValueError(f"unknown_suggestion_ids:{[sid]}")
        if all(v is None for v in (s.proposed_text, s.proposed_start,
                                   s.proposed_end, s.proposed_cues)):
            raise ValueError(f"review_only_not_applyable:{sid}")
    # Two approved suggestions writing different values to the same field
    # of the same cue must refuse, never resolve by set iteration order.
    # A replacement (temporal split of one cue, merge of two) conflicts
    # with any other approved write or replacement touching its span.
    writes: dict[tuple[int, str], object] = {}
    replacements: dict[int, tuple[LineCue, ...]] = {}
    replaced_span: set[int] = set()
    for sid in sorted(approved_ids):
        s = by_id[sid]
        if s.proposed_cues is not None:
            last = s.consumed_cue_index if s.consumed_cue_index is not None \
                else s.cue_index
            span = set(range(s.cue_index, last + 1))
            if span & replaced_span or any(idx in span for idx, _ in writes):
                raise ValueError(
                    f"conflicting_suggestions:{s.cue_index}:replacement")
            replacements[s.cue_index] = s.proposed_cues
            replaced_span |= span
            continue
        if s.cue_index in replaced_span and any(
                v is not None for v in (s.proposed_text, s.proposed_start,
                                        s.proposed_end)):
            raise ValueError(
                f"conflicting_suggestions:{s.cue_index}:replacement")
        for fname, value in (("text", s.proposed_text),
                             ("start", s.proposed_start),
                             ("end", s.proposed_end)):
            if value is None:
                continue
            key = (s.cue_index, fname)
            if key in writes and writes[key] != value:
                raise ValueError(f"conflicting_suggestions:{s.cue_index}:{fname}")
            writes[key] = value
    out: list[LineCue] = []
    for idx, cue in enumerate(cues):
        _poll_cancel(cancel, idx)
        if idx in replacements:
            out.extend(replacements[idx])
            continue
        if idx in replaced_span:
            continue  # consumed by an approved merge
        out.append(replace(
            cue,
            text=writes.get((idx, "text"), cue.text),
            start=writes.get((idx, "start"), cue.start),
            end=writes.get((idx, "end"), cue.end),
        ))
    return out
