"""Reading and writing subtitle files, and the text clean-up the engine needs."""
from __future__ import annotations

import re
from typing import List, Optional

from .models import Cue

_TS = r"(?:(?P<h{0}>\d{{1,3}}):)?(?P<m{0}>\d{{1,2}}):(?P<s{0}>\d{{2}})[,.](?P<ms{0}>\d{{1,3}})"
_TS_RE = re.compile(_TS.format("a") + r"\s*-->\s*" + _TS.format("b") + r"(?P<rest>.*)$")
_INDEX_RE = re.compile(r"^\s*\d+\s*$")
_MARKUP_ASS = re.compile(r"\{\\[^}]*\}")
_MARKUP_TAG = re.compile(r"<[^<>]{0,60}>")


def _to_ms(m: re.Match, tag: str) -> int:
    h = int(m.group("h" + tag) or 0)
    mi = int(m.group("m" + tag))
    s = int(m.group("s" + tag))
    ms = int((m.group("ms" + tag) or "0").ljust(3, "0")[:3])
    return ((h * 60 + mi) * 60 + s) * 1000 + ms


def parse_subtitles(text: str) -> List[Cue]:
    """Parse SRT or WebVTT text into cues.

    Tolerant of a BOM, CRLF, a missing blank line between cues, missing cue
    numbers, and WebVTT cue settings after the arrow.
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
        index: Optional[int] = None
        before = [l.strip() for l in lines[max(0, line_no - 1):line_no]]
        if before and _INDEX_RE.match(before[0]):
            index = int(before[0])
        if pos + 1 < len(stamps) and len(body) > 1 and _INDEX_RE.match(body[-1]):
            # the last line of the block is the next cue's number, not text
            body.pop()
        body = [l for l in body if l]
        if not body:
            continue
        start = _to_ms(m, "a")
        end = _to_ms(m, "b")
        cues.append(Cue(index=index if index is not None else len(cues) + 1,
                        start_ms=start, end_ms=max(start, end),
                        text="\n".join(body)))
    return cues


def detect_format(text: str) -> str:
    head = text.lstrip("\ufeff \t\n")[:60].upper()
    return "vtt" if head.startswith("WEBVTT") else "srt"


def strip_markup(text: str) -> str:
    """Remove subtitle styling so it is not read out loud."""
    cleaned = _MARKUP_ASS.sub(" ", text)
    cleaned = _MARKUP_TAG.sub(" ", cleaned)
    cleaned = cleaned.replace("\u200f", "").replace("\u200e", "")
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    return cleaned.strip()


def wrap_text(text: str, max_chars: int = 42, max_lines: int = 2) -> str:
    """Wrap a cue into at most max_lines lines, breaking on spaces."""
    text = " ".join(text.split())
    if not text:
        return ""
    if max_chars <= 0 or len(text) <= max_chars:
        return text
    words: List[str] = []
    for word in text.split(" "):
        while len(word) > max_chars:
            words.append(word[:max_chars])
            word = word[max_chars:]
        if word:
            words.append(word)
    lines: List[str] = []
    current = ""
    for word in words:
        candidate = word if not current else current + " " + word
        if len(candidate) <= max_chars:
            current = candidate
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    if max_lines and len(lines) > max_lines:
        # cannot fit in max_lines at max_chars: merge the overflow into the last line
        lines = lines[:max_lines - 1] + [" ".join(lines[max_lines - 1:])]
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


def write_karaoke_vtt(cues, words_by_cue, wrap: int = 42) -> str:
    """WebVTT with inline word timestamps (<00:00:01.000>) per cue."""
    out = ["WEBVTT", ""]
    for cue in cues:
        words = words_by_cue.get(cue.index) or []
        if not words:
            continue
        parts = []
        for w in words:
            stamp = fmt_vtt(w.start_ms)
            parts.append(f"<{stamp}>{w.text}")
        out.append(f"{fmt_vtt(cue.start_ms)} --> {fmt_vtt(cue.end_ms)}")
        out.append(" ".join(parts))
        out.append("")
    return "\n".join(out)


def check_timeline(cues: List[Cue]) -> List[str]:
    """Return human readable problems with cue ordering/overlap."""
    problems = []
    prev = None
    for cue in cues:
        if cue.end_ms < cue.start_ms:
            problems.append(f"cue {cue.index}: ends before it starts")
        if prev is not None and cue.start_ms < prev.start_ms:
            problems.append(f"cue {cue.index}: starts before cue {prev.index}")
        if prev is not None and cue.start_ms < prev.end_ms:
            problems.append(f"cue {cue.index}: overlaps cue {prev.index} by {prev.end_ms - cue.start_ms} ms")
        prev = cue
    return problems
