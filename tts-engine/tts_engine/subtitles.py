"""Reading and writing subtitle files, and the text clean-up the engine needs."""
from __future__ import annotations

import re
from typing import List, Optional, Tuple

from .models import Cue

_TS = r"(?:(?P<h{0}>\d{{1,3}}):)?(?P<m{0}>\d{{1,2}}):(?P<s{0}>\d{{2}})[,.](?P<ms{0}>\d{{1,3}})"
_TS_RE = re.compile(_TS.format("a") + r"\s*-->\s*" + _TS.format("b") + r"(?P<rest>.*)$")
_INDEX_RE = re.compile(r"^\s*\d+\s*$")
_MARKUP_ASS = re.compile(r"\{\\[^}]*\}")
# only real subtitle tags; "< 10 and 20 >" and "<Enter>" must survive
_MARKUP_VTT_TS = re.compile(r"<\d{1,3}:\d{2}:\d{2}[.,]\d{3}>|<\d{2}:\d{2}[.,]\d{3}>")
_MARKUP_TAG = re.compile(
    r"</?(?:i|b|u|s|em|strong|font|ruby|rt|c|v|lang)(?:\.[^<>]*|\s[^<>]*)?>|<br\s*/?>",
    re.IGNORECASE)

ENCODINGS = ("utf-8-sig", "cp1256", "cp1252")
# A sound description, not speech: [موسيقى], [تصفيق], (music), ♪. Speaking one
# makes the voice say "music" over the music, which is worse than silence.
_SOUND_DESCRIPTION = re.compile(r"\[[^\]]*\]|【[^】]*】|♪+")
# A cue that is nothing but a parenthetical is a description as well ("(music)").
# Parentheses inside a cue that also has speech are left alone: they may be
# something a person says.
_ONLY_PARENTHETICAL = re.compile(r"^\([^()]*\)$|^（[^（）]*）$")
# A subtitle track longer than 99 hours is not a subtitle file.
MAX_HOURS = 99


class SubtitleFormatError(ValueError):
    """A subtitle file this engine refuses, with a code the app can branch on."""

    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code = code
        self.detail = detail


def _fmt_stamp(ms: int) -> str:
    h, rest = divmod(max(0, ms), 3600000)
    mi, rest = divmod(rest, 60000)
    sec, frac = divmod(rest, 1000)
    return f"{h:02d}:{mi:02d}:{sec:02d},{frac:03d}"


def _to_ms(m: re.Match, tag: str) -> int:
    h = int(m.group("h" + tag) or 0)
    mi = int(m.group("m" + tag))
    s = int(m.group("s" + tag))
    ms = int((m.group("ms" + tag) or "0").ljust(3, "0")[:3])
    return ((h * 60 + mi) * 60 + s) * 1000 + ms


def _arabic_chars(text: str) -> int:
    return sum(1 for ch in text if "\u0600" <= ch <= "\u06ff")


def _looks_like_damaged_utf8(raw: bytes) -> bool:
    """UTF-8 with a few bad bytes, not a legacy code page.

    A genuine cp1256 file turns almost every byte above 0x7f into a replacement
    character when read as UTF-8; a UTF-8 file with one stray byte loses one.
    """
    if not raw:
        return False
    text = raw.decode("utf-8", errors="replace")
    if not text:
        return False
    bad = text.count("\ufffd")
    return bad > 0 and bad <= max(1, len(text) // 200)


def read_subtitle_file(path: str, encoding: Optional[str] = None) -> Tuple[str, str, Optional[str]]:
    """Read a subtitle file in whatever encoding it was saved in.

    Order: UTF-16 by BOM (Notepad's "Unicode"), strict UTF-8, UTF-8 with a few
    damaged bytes (replaced, warned), then cp1256/cp1252 chosen by content.
    A UTF-8 Arabic file read as cp1256 is mojibake that still looks like Arabic,
    so the damaged-UTF-8 check runs before the legacy code pages.
    """
    with open(path, "rb") as fh:
        raw = fh.read()
    if encoding:
        # An explicit encoding wins over every guess. A file that does not decode
        # in it is refused by name, because guessing here would hide the mistake.
        name = encoding.strip().lower()
        try:
            return raw.decode(name), name, f"subtitle decoded as {name}, as asked"
        except (LookupError, UnicodeDecodeError) as exc:
            raise SubtitleFormatError(
                "bad_encoding",
                f"{path} does not decode as {name}: {exc}. Pass an encoding the file was "
                f"saved in, or leave it unset to let the engine detect it") from exc
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        return raw.decode("utf-16"), "utf-16", "subtitle decoded as UTF-16 (byte order mark)"
    try:
        return raw.decode("utf-8-sig"), "utf-8-sig", None
    except UnicodeDecodeError:
        pass
    if _looks_like_damaged_utf8(raw):
        text = raw.decode("utf-8", errors="replace")
        bad = text.count("\ufffd")
        return text, "utf-8/replace", f"subtitle is UTF-8 with {bad} damaged byte(s); replaced"
    candidates = []
    for enc in ("cp1256", "cp1252"):
        try:
            candidates.append((enc, raw.decode(enc)))
        except UnicodeDecodeError:
            continue
    if candidates:
        enc, text = max(candidates, key=lambda c: (_arabic_chars(c[1]), c[0] == "cp1252"))
        return text, enc, f"subtitle decoded as {enc}, not UTF-8"
    text = raw.decode("utf-8", errors="replace")
    return text, "utf-8/replace", "subtitle had undecodable bytes; replaced"


def _check_stamp(m: re.Match, tag: str, line_no: int, line: str) -> int:
    """One timestamp, validated. A value no clock can show is refused by name."""
    hours = int(m.group("h" + tag) or 0)
    minutes = int(m.group("m" + tag))
    seconds = int(m.group("s" + tag))
    if hours > MAX_HOURS:
        raise SubtitleFormatError(
            "bad_timestamp",
            f"line {line_no}: {line.strip()!r} has {hours} hours, past the {MAX_HOURS} "
            f"hour limit for one subtitle file")
    for name, value, limit in (("minutes", minutes, 59), ("seconds", seconds, 59)):
        if value > limit:
            raise SubtitleFormatError(
                "bad_timestamp",
                f"line {line_no}: {line.strip()!r} has {value} {name}; a timestamp carries "
                f"0-{limit}")
    return _to_ms(m, tag)


def parse_subtitles(text: str) -> List[Cue]:
    """Parse SRT or WebVTT text into cues.

    Tolerant of a BOM, CRLF, a missing blank line between cues, missing cue
    numbers, and WebVTT cue settings after the arrow. Cues are numbered by
    position, because a file may repeat or skip its own numbers.
    """
    if not text:
        return []
    text = text.replace("\ufeff", "").replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    stamps = []
    for i, line in enumerate(lines):
        if "-->" not in line:
            continue
        m = _TS_RE.search(line)
        if m:
            stamps.append((i, m))
    cues: List[Cue] = []
    for pos, (line_no, m) in enumerate(stamps):
        next_no = stamps[pos + 1][0] if pos + 1 < len(stamps) else len(lines)
        body = [l.strip() for l in lines[line_no + 1:next_no]]
        while body and not body[-1]:
            body.pop()
        if pos + 1 < len(stamps) and len(body) > 1 and _INDEX_RE.match(body[-1]):
            body.pop()  # the next cue's number, not text
        body = [l for l in body if l]
        if not body:
            continue
        start = _check_stamp(m, "a", line_no + 1, lines[line_no])
        end = _check_stamp(m, "b", line_no + 1, lines[line_no])
        if end < start:
            raise SubtitleFormatError(
                "bad_timestamp",
                f"line {line_no + 1}: cue ends before it starts "
                f"({_fmt_stamp(start)} -> {_fmt_stamp(end)})")
        cues.append(Cue(index=len(cues) + 1, start_ms=start,
                        end_ms=max(start, end), text="\n".join(body)))
    return cues


def sanitize_cues(cues: List[Cue]) -> Tuple[List[Cue], List[str]]:
    """Sort, renumber, drop empties and stop cues from overlapping.

    Subtitle files in the wild overlap; two cues claiming the same instant leave
    the second one no room at all, which would force it to 1 ms.
    """
    warnings: List[str] = []
    ordered = sorted(cues, key=lambda c: (c.start_ms, c.index))
    out: List[Cue] = []
    for cue in ordered:
        text = cue.text.strip()
        if not text:
            warnings.append(f"cue {cue.index}: empty text, dropped")
            continue
        if not _MARKUP_TAG.sub("", _MARKUP_ASS.sub("", text)).strip():
            warnings.append(f"cue {cue.index}: only styling, nothing to speak")
            continue
        without_description = " ".join(_SOUND_DESCRIPTION.sub(" ", text).split())
        # What is left once a description is removed, ignoring punctuation only
        # for the emptiness test: a line of "..." is not speech either.
        speakable = without_description.strip(" .,!?؟…-\u060c\u061b")
        if speakable and _ONLY_PARENTHETICAL.match(speakable):
            speakable = ""
        if not speakable:
            warnings.append(f"cue {cue.index}: a sound description ({text.strip()[:40]}), "
                            f"not speech, dropped")
            continue
        if without_description != " ".join(text.split()):
            # a description followed by real speech: speak the speech only, and
            # keep the cue's own punctuation as written
            warnings.append(f"cue {cue.index}: sound description removed from the spoken "
                            f"text ({text.strip()[:40]})")
            text = without_description
        start, end = cue.start_ms, max(cue.end_ms, cue.start_ms)
        if out and start < out[-1].end_ms:
            warnings.append(f"cue {cue.index}: started {out[-1].end_ms - start} ms inside "
                            f"cue {out[-1].index}, moved to its end")
            start = out[-1].end_ms
        if end <= start:
            # a cue that started inside the previous one still gets its own time
            end = start + max(1, cue.duration_ms)
            warnings.append(f"cue {cue.index}: no room left, moved to {start} ms and kept its length")
        out.append(Cue(index=len(out) + 1, start_ms=start, end_ms=end, text=text))
    return out, warnings


def detect_format(text: str) -> str:
    head = text.lstrip("\ufeff \t\n")[:60].upper()
    return "vtt" if head.startswith("WEBVTT") else "srt"


def strip_markup(text: str) -> str:
    """Remove subtitle styling so it is not read out loud.

    Only real tags are removed: "< 10 and 20 >" and "use <Enter> now" keep their
    angle brackets because they are text, not styling.
    """
    cleaned = _MARKUP_ASS.sub(" ", text)
    cleaned = _MARKUP_VTT_TS.sub(" ", cleaned)  # our own karaoke VTT is not speech
    cleaned = _MARKUP_TAG.sub(" ", cleaned)
    cleaned = cleaned.replace("\u200f", "").replace("\u200e", "")
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    return cleaned.strip()


def wrap_text(text: str, max_chars: int = 42, max_lines: int = 2) -> str:
    """Wrap at max_chars, aiming for max_lines.

    Width is a hard limit. If the text cannot fit in max_lines at that width
    (one very long word, or more words than fit), more lines are returned rather
    than a line wider than asked for: a subtitle renderer can still draw it, and
    a silently wider line breaks the layout the caller asked for.
    """
    words = " ".join(text.split()).split(" ")
    if not words or not words[0]:
        return ""
    width = max(1, max_chars)
    lines: List[str] = []
    current = ""
    for word in words:
        pieces = ([word] if len(word) <= width
                  else [word[i:i + width] for i in range(0, len(word), width)])
        for pos, piece in enumerate(pieces):
            if not current:
                current = piece
            elif pos == 0 and len(current) + 1 + len(piece) <= width:
                current += " " + piece
            elif pos > 0 and len(current) + len(piece) <= width:
                current += piece
            else:
                lines.append(current)
                current = piece
    if current:
        lines.append(current)
    return "\n".join(lines)


def fmt_srt(ms: int) -> str:
    ms = max(0, int(ms))
    h, rem = divmod(ms, 3600000)
    m, rem = divmod(rem, 60000)
    s, milli = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{milli:03d}"


def fmt_vtt(ms: int) -> str:
    return fmt_srt(ms).replace(",", ".")


def write_srt(cues: List[Cue], wrap: int = 42) -> str:
    out = []
    for i, cue in enumerate(cues, 1):
        text = wrap_text(cue.text, wrap) if wrap else cue.text
        out.append(f"{i}\n{fmt_srt(cue.start_ms)} --> {fmt_srt(cue.end_ms)}\n{text}\n")
    return "\n".join(out)


def write_karaoke_vtt(cues: List[Cue], words_by_cue) -> str:
    """WebVTT with inline word timestamps (<00:00:01.000>) per cue.

    A cue with no word timings (for example one that failed to synthesize) is
    still written, as plain text, so the VTT never loses a line the SRT keeps.
    """
    out = ["WEBVTT", ""]
    for cue in cues:
        words = words_by_cue.get(cue.index) or []
        out.append(f"{fmt_vtt(cue.start_ms)} --> {fmt_vtt(cue.end_ms)}")
        if words:
            out.append(" ".join(f"<{fmt_vtt(w.start_ms)}>{w.text}" for w in words))
        else:
            out.append(cue.text.replace("\n", " "))
        out.append("")
    return "\n".join(out)


def check_timeline(cues: List[Cue]) -> List[str]:
    problems = []
    prev = None
    for cue in cues:
        if cue.end_ms < cue.start_ms:
            problems.append(f"cue {cue.index}: ends before it starts")
        elif cue.end_ms == cue.start_ms:
            problems.append(f"cue {cue.index}: has no duration")
        if prev is not None and cue.start_ms < prev.start_ms:
            problems.append(f"cue {cue.index}: starts before cue {prev.index}")
        if prev is not None and cue.start_ms < prev.end_ms:
            problems.append(f"cue {cue.index}: overlaps cue {prev.index} by {prev.end_ms - cue.start_ms} ms")
        prev = cue
    return problems
