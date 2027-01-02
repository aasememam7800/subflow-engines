"""Line Quality Engine — subtitle file IO and CLI (SRT / WebVTT).

The engine checks cues; this layer is how a real file reaches it and how
an approved fix leaves it, so device trial and the later host binding
use the same path instead of a throwaway script:

- ``check`` reads an SRT/VTT file (optionally a source file aligned by
  cue index for translation checks) and reports issues/suggestions.
  Exit 0 = no errors, 1 = errors present, 2 = named refusal.
- ``apply`` writes a *new* file with only the explicitly approved
  suggestion ids applied. The input is never overwritten, unknown or
  conflicting ids refuse by name, and nothing is auto-fixed.
- ``languages`` lists the 20 program languages the engine supports.

Parsing is strict where silence would corrupt: bad encoding, a malformed
timing line, an empty file, a missing blank separator between cues (the
next cue would fold silently into this cue's text), or a source/target
cue-count mismatch all refuse with a named error and line number instead
of guessing.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from dataclasses import replace
from pathlib import Path

from .line_quality import LineCue, analyze, apply_approved, supported_languages

_TIMING = re.compile(
    r"^\s*(\d+):(\d{2}):(\d{2})[,.](\d{1,3})\s*-->\s*"
    r"(\d+):(\d{2}):(\d{2})[,.](\d{1,3})(\s+.*)?$")
_TIMING_SHORT = re.compile(
    r"^\s*(\d+):(\d{2})[,.](\d{1,3})\s*-->\s*"
    r"(\d+):(\d{2})[,.](\d{1,3})(\s+.*)?$")


class SubtitleIOError(ValueError):
    """Named refusal: ``code: detail`` — never a silent guess."""


def _seconds(h, m, s, ms):
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms.ljust(3, "0")) / 1000


def _parse_timing(line):
    m = _TIMING.match(line)
    if m:
        g = m.groups()
        # minutes/seconds fields >= 60 are malformed, never normalised;
        # an absurd hour field is a named parse error, not an overflow
        if len(g[0]) > 6 or len(g[4]) > 6:
            return None
        if max(int(g[1]), int(g[2]), int(g[5]), int(g[6])) >= 60:
            return None
        return _seconds(*g[:4]), _seconds(*g[4:8])
    m = _TIMING_SHORT.match(line)  # WebVTT allows MM:SS.mmm
    if m:
        g = m.groups()
        if len(g[0]) > 8 or len(g[3]) > 8:
            return None
        if max(int(g[1]), int(g[4])) >= 60:
            return None
        return _seconds(0, *g[:3]), _seconds(0, *g[3:6])
    return None


def parse_subtitles(text: str, fmt: str | None = None) -> list[LineCue]:
    """Parse SRT or WebVTT text into cues. ``fmt``: 'srt'|'vtt'|None=sniff."""
    if text.startswith("\ufeff"):
        text = text[1:]
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if fmt is None:
        fmt = "vtt" if lines and lines[0].startswith("WEBVTT") else "srt"
    if fmt not in ("srt", "vtt"):
        raise SubtitleIOError(f"unsupported_format:{fmt}")
    cues: list[LineCue] = []
    i = 0
    if fmt == "vtt":
        if not lines or not lines[0].startswith("WEBVTT"):
            raise SubtitleIOError("missing_webvtt_header:line 1")
        i = 1
    while i < len(lines):
        line = lines[i].strip()
        if not line:
            i += 1
            continue
        if fmt == "vtt" and (line.startswith(("NOTE", "STYLE", "REGION"))):
            while i < len(lines) and lines[i].strip():
                i += 1
            continue
        timing = _parse_timing(line)
        if timing is None:
            # SRT index number or VTT cue identifier: only legal directly
            # before a timing line.
            if i + 1 < len(lines) and _parse_timing(lines[i + 1].strip()):
                i += 1
                timing = _parse_timing(lines[i].strip())
            else:
                raise SubtitleIOError(
                    f"parse_error:line {i + 1}: expected timing, got {line!r}")
        start, end = timing
        i += 1
        body = []
        while i < len(lines) and lines[i].strip():
            # A timing line, or an index/identifier line directly before
            # one, inside the body means the blank separator between
            # cues is missing: refuse by name instead of folding the
            # next cue into this cue's text and losing it silently.
            if body and (_parse_timing(lines[i].strip()) is not None
                         or (i + 1 < len(lines)
                             and _parse_timing(lines[i + 1].strip())
                             is not None)):
                raise SubtitleIOError(
                    f"missing_cue_separator:line {i + 1}: cue at "
                    f"{start:.3f}s is not separated from the next cue "
                    "by a blank line")
            body.append(lines[i].rstrip())
            i += 1
        if not body:
            raise SubtitleIOError(
                f"parse_error:line {i}: cue at {start:.3f}s has no text")
        cues.append(LineCue(start=start, end=end, text="\n".join(body)))
    if not cues:
        raise SubtitleIOError("empty_subtitle_file:no cues found")
    return cues


def read_subtitles(path) -> list[LineCue]:
    p = Path(path)
    suffix = p.suffix.lower().lstrip(".")
    fmt = {"srt": "srt", "vtt": "vtt"}.get(suffix)
    if fmt is None:
        raise SubtitleIOError(
            f"unsupported_format:{suffix or '(none)'} (expected .srt or .vtt)")
    try:
        raw = p.read_bytes()
    except OSError as e:
        raise SubtitleIOError(f"unreadable_file:{p}: {e.strerror or e}")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        raise SubtitleIOError(
            f"invalid_encoding:{p}: not UTF-8 (byte {e.start}); "
            "convert the file first, nothing was guessed")
    return parse_subtitles(text, fmt)


def _stamp(seconds: float, sep: str) -> str:
    # Split before scaling so a huge finite timing cannot overflow
    # through inf on its way to an integer.
    whole = int(max(0.0, seconds) // 1)
    ms = int(round((max(0.0, seconds) - whole) * 1000))
    if ms == 1000:
        whole, ms = whole + 1, 0
    h, rem = divmod(whole, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


def format_subtitles(cues: list[LineCue], fmt: str = "srt") -> str:
    if fmt not in ("srt", "vtt"):
        raise SubtitleIOError(f"unsupported_format:{fmt}")
    # Refuse a cue the file cannot carry instead of clamping its timing
    # to zero, crashing on infinity, or writing a blank line that makes
    # the output unparseable while claiming it verified.
    for n, cue in enumerate(cues):
        timing_ok = all(isinstance(v, (int, float))
                        and not isinstance(v, bool) and math.isfinite(v)
                        for v in (cue.start, cue.end))
        if not timing_ok or cue.start < 0 or cue.end <= cue.start:
            raise SubtitleIOError(
                f"unwritable_cue:{n}:invalid_timing "
                f"{cue.start!r}..{cue.end!r}")
        if not isinstance(cue.text, str) or not cue.text.strip() \
                or "\r" in cue.text \
                or any(not line.strip() for line in cue.text.split("\n")):
            raise SubtitleIOError(
                f"unwritable_cue:{n}:empty_or_blank_line_text")
    sep = "," if fmt == "srt" else "."
    blocks = []
    if fmt == "vtt":
        blocks.append("WEBVTT")
    for n, cue in enumerate(cues, 1):
        head = f"{n}\n" if fmt == "srt" else ""
        blocks.append(
            f"{head}{_stamp(cue.start, sep)} --> {_stamp(cue.end, sep)}\n"
            f"{cue.text}")
    return "\n\n".join(blocks) + "\n"


def write_subtitles(cues: list[LineCue], path) -> None:
    p = Path(path)
    fmt = {"srt": "srt", "vtt": "vtt"}.get(p.suffix.lower().lstrip("."))
    if fmt is None:
        raise SubtitleIOError(
            f"unsupported_format:{p.suffix or '(none)'} (expected .srt or .vtt)")
    p.write_text(format_subtitles(cues, fmt), encoding="utf-8")


def with_source(cues, source_cues):
    """Attach source text by cue index; a count mismatch refuses by name
    rather than aligning by guesswork."""
    if len(cues) != len(source_cues):
        raise SubtitleIOError(
            f"source_cue_count_mismatch:target {len(cues)} cues vs "
            f"source {len(source_cues)} cues; alignment by index refused")
    return [replace(c, source_text=s.text)
            for c, s in zip(cues, source_cues)]


def report_dict(cues, report, language=None) -> dict:
    return {
        "engine": "line-quality-engine",
        "language": language,
        "cue_count": len(cues),
        "counts": report.counts,
        "score": report.score,
        "issues": [
            {"cue_index": i.cue_index, "code": i.code,
             "severity": i.severity, "detail": i.detail,
             "measured": i.measured, "limit": i.limit}
            for i in report.issues],
        "suggestions": [
            {"id": s.id, "cue_index": s.cue_index, "code": s.code,
             "description_ar": s.description_ar,
             "requires_review": s.requires_review,
             "applicable": bool(
                 s.proposed_text is not None or s.proposed_start is not None
                 or s.proposed_end is not None or s.proposed_cues)}
            for s in report.suggestions],
    }


def _load(args):
    cues = read_subtitles(args.file)
    if getattr(args, "source", None):
        cues = with_source(cues, read_subtitles(args.source))
    return cues


def _ensure_utf8_stdio() -> None:
    """Arabic CLI output must not crash a legacy Windows console.

    Device trial 2027-01-02: on Aasem's Windows 11 PC over SSH the
    console encoding was cp1252, so ``languages``/``check`` died with
    ``'charmap' codec can't encode`` (exit 2) before printing anything.
    The report language is Arabic by design; force UTF-8 on the real
    stdio streams (replace, never crash) instead of depending on the
    console code page or PYTHONUTF8 being set.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass


def main(argv=None) -> int:
    _ensure_utf8_stdio()
    ap = argparse.ArgumentParser(
        prog="line-quality-engine",
        description="Line Quality Engine — فحص جودة سطور الترجمة (SRT/VTT)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("check", "apply"):
        p = sub.add_parser(name)
        p.add_argument("file")
        p.add_argument("--lang", default=None,
                       help="program language tag, e.g. ar, en, pt-BR")
        p.add_argument("--source", default=None,
                       help="source subtitle file, aligned by cue index")
        if name == "check":
            p.add_argument("--json", action="store_true")
        else:
            p.add_argument("--approve", nargs="+", required=True,
                           metavar="ID",
                           help="suggestion ids explicitly approved")
            p.add_argument("--out", required=True,
                           help="new output file (.srt/.vtt); input untouched")
    sub.add_parser("languages")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "languages":
            for lang in supported_languages():
                print(f"{lang['tag']}\t{lang['name_ar']}")
            return 0
        cues = _load(args)
        report = analyze(cues, language=args.lang)
        if args.cmd == "check":
            data = report_dict(cues, report, args.lang)
            if args.json:
                print(json.dumps(data, ensure_ascii=False, indent=2))
            else:
                c = data["counts"]
                print(f"Line Quality Engine: {len(cues)} سطرًا — "
                      f"أخطاء {c['error']}، تحذيرات {c['warning']}، "
                      f"ملاحظات {c['info']}، نتيجة فرز {data['score']}")
                for issue in data["issues"]:
                    where = ("الملف كله" if issue["cue_index"] < 0
                             else f"سطر {issue['cue_index'] + 1}")
                    print(f"  [{issue['severity']}] {where}: "
                          f"{issue['code']} — {issue['detail']}")
                for s in data["suggestions"]:
                    print(f"  اقتراح {s['id']}: {s['description_ar']}")
            return 1 if report.counts["error"] else 0
        # apply: explicit approval only, input never overwritten
        out_path = Path(args.out).resolve()
        if out_path == Path(args.file).resolve():
            raise SubtitleIOError(
                "output_equals_input:refusing to overwrite the input file")
        if args.source and out_path == Path(args.source).resolve():
            raise SubtitleIOError(
                "output_equals_source:refusing to overwrite the "
                "source file")
        if out_path.exists():
            raise SubtitleIOError(
                "output_exists:refusing to overwrite an existing file; "
                "choose a new output path")
        fixed = apply_approved(cues, report, set(args.approve))
        write_subtitles(fixed, args.out)
        after = analyze(fixed, language=args.lang)
        print(f"طُبق {len(set(args.approve))} اقتراحًا بموافقة صريحة؛ "
              f"الناتج {args.out} ({len(fixed)} سطرًا)، "
              f"الباقي: أخطاء {after.counts['error']}، "
              f"تحذيرات {after.counts['warning']}")
        return 0
    except (SubtitleIOError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except OSError as e:
        print(f"error: output_unwritable:{e.filename or ''}: "
              f"{e.strerror or e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
