"""Lines from word boxes, reading order, and frame-to-cue grouping."""
from __future__ import annotations

import re

from .text import edit_distance, fold, is_rtl_text, similarity
from .types import BBox, Cue, Line, Word


def lines_from_rows(rows: list[dict]) -> list[Line]:
    """Group word rows (as parsed from tesseract TSV) into lines, keeping the
    recogniser's own word order inside each line. Tesseract already emits RTL
    words in logical order, so this module never reverses them."""
    groups: dict[tuple[int, int, int], list[Word]] = {}
    order: list[tuple[int, int, int]] = []
    for row in rows:
        text = (row.get("text") or "").strip()
        if not text:
            continue
        key = (row.get("block", 0), row.get("par", 0), row.get("line", 0))
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(
            Word(
                text=text,
                conf=float(row.get("conf", 0.0)),
                bbox=BBox(int(row.get("left", 0)), int(row.get("top", 0)),
                          int(row.get("width", 0)), int(row.get("height", 0))),
            )
        )
    lines: list[Line] = []
    for key in order:
        words = groups[key]
        text = " ".join(w.text for w in words)
        weight = sum(max(1, len(w.text)) for w in words)
        conf = sum(w.conf * max(1, len(w.text)) for w in words) / max(1, weight)
        lines.append(
            Line(
                text=text,
                conf=conf,
                bbox=BBox.union([w.bbox for w in words]),
                words=words,
                direction="rtl" if is_rtl_text(text) else "ltr",
            )
        )
    return lines


def order_lines(lines: list[Line], tolerance_ratio: float = 0.6) -> list[Line]:
    """Reading order: top to bottom, then left-to-right for LTR lines and
    right-to-left for RTL lines on the same visual row."""
    if not lines:
        return []
    heights = sorted(max(1, ln.bbox.height) for ln in lines)
    tolerance = max(1.0, heights[len(heights) // 2] * tolerance_ratio)
    rows: list[list[Line]] = []
    for line in sorted(lines, key=lambda ln: ln.bbox.top):
        if rows and abs(line.bbox.top - rows[-1][0].bbox.top) <= tolerance:
            rows[-1].append(line)
        else:
            rows.append([line])
    ordered: list[Line] = []
    for row in rows:
        rtl = sum(1 for ln in row if ln.direction == "rtl") > len(row) / 2
        ordered.extend(sorted(row, key=lambda ln: ln.bbox.left, reverse=rtl))
    return ordered


_DIGITS = re.compile(r"[0-9٠-٩۰-۹]+")
NEGATIONS = {"not", "no", "never", "cannot", "cant", "dont",
             "doesn't", "doesnt", "isn't", "isnt", "won't", "wont", "aren't",
             "arent", "ain't", "ain't", "nothing", "none",
             "لا", "لم", "ليس", "ليست", "ما", "غير"}


def _negations(text: str) -> int:
    text = text.replace("\u2019", "'").replace("\u02bc", "'")
    """How many negation words a reading carries. A cue whose negation count
    changes is a different subtitle, however similar the rest of it is."""
    folded = fold(text.replace("'", "").replace("\u2019", ""))
    return sum(1 for word in folded.split() if word in NEGATIONS)


def _word_is_ocr_noise(previous: str, current: str) -> bool:
    """One word re-read with a recognition slip, not a different word.

    A single-character edit in a word of four or more characters is the
    shape of OCR noise ("helo" for "hello"). A changed short word is
    never noise on this evidence alone: "can"/"cant", "go"/"no" and
    their Arabic equivalents are real subtitle changes, and the
    negation and digit guards in _same_cue run before this check."""
    if previous == current:
        return True
    if min(len(previous), len(current)) < 4:
        return False
    if abs(len(previous) - len(current)) > 1:
        return False
    return edit_distance(previous, current) <= 1


def _same_words(previous: str, current: str) -> bool:
    """The same line re-read, word by word, after folding.

    Folding already absorbs diacritics, tatweel, Arabic letter variants
    and punctuation, so what is left is compared as words: the same
    number of words, at most one word in four differing, and every
    differing word a one-character slip. A spacing-only difference
    ("sub title" re-read as "subtitle") is the same line. Anything
    else - a word replaced, added or dropped - is a text change and
    starts a new cue: splitting a cue is visible and recoverable,
    swallowing one deletes it."""
    before = fold(previous).split()
    after = fold(current).split()
    if before == after:
        return True
    if "".join(before) == "".join(after):
        return True
    if len(before) != len(after):
        return False
    differing = [(old, new) for old, new in zip(before, after) if old != new]
    if len(differing) > max(1, len(before) // 4):
        return False
    return all(_word_is_ocr_noise(old, new) for old, new in differing)


def _same_cue(previous: str, current: str, min_similarity: float) -> bool:
    """Two readings are the same cue only if they are close *and* agree on every
    number and on every word. Similarity alone merged "It costs 1500 dollars."
    with 1600 and "I can do it tomorrow." with "I can't", and the merge kept the
    higher-confidence reading, so the wrong price survived. It also merged a
    long line whose only change was one word - "The first subtitle line is
    shown on the screen tonight." into the same line with "second" - because
    whole-line similarity stays above the threshold when the line is long.
    The word check is what the docstring always claimed and the code did
    not do."""
    if similarity(previous, current) < min_similarity:
        return False
    if _DIGITS.findall(previous) != _DIGITS.findall(current):
        return False
    if _negations(previous) != _negations(current):
        return False
    return _same_words(previous, current)


def frames_to_cues(
    frames: list[tuple[float, str, float]],
    *,
    min_similarity: float = 0.90,
    min_conf: float = 45.0,
    min_duration: float = 0.25,
    min_chars: int = 2,
    max_gap_factor: float = 3.0,
    min_single_conf: float = 60.0,
) -> list[Cue]:
    """Group consecutive frame readings into timed cues.

    `frames` is (timestamp_seconds, text, confidence) in time order. Consecutive
    readings that are the same text up to OCR noise form one cue; the cue takes
    the highest-confidence reading as its text."""
    if not frames:
        return []
    times = [t for t, _, _ in frames]
    gaps = [b - a for a, b in zip(times, times[1:]) if b > a]
    step = sorted(gaps)[len(gaps) // 2] if gaps else 0.5

    max_gap = step * max_gap_factor
    groups: list[dict] = []
    for t, text, conf in frames:
        text = (text or "").strip()
        if not text:
            continue
        same_reading = (groups
                        and _same_cue(groups[-1]["best_text"], text, min_similarity))
        if same_reading and t - groups[-1]["end"] > max_gap:
            same_reading = False  # the text went away and came back: two cues
        if same_reading:
            group = groups[-1]
            group["end"] = t + step
            group["frames"] += 1
            if conf > group["best_conf"]:
                group["best_conf"], group["best_text"] = conf, text
            group["confs"].append(conf)
        else:
            groups.append({
                "start": t, "end": t + step, "best_text": text,
                "best_conf": conf, "frames": 1, "confs": [conf],
            })

    cues: list[Cue] = []
    for group in groups:
        text = group["best_text"]
        conf = sum(group["confs"]) / len(group["confs"])
        duration = group["end"] - group["start"]
        if len(text) < min_chars or conf < min_conf or duration < min_duration:
            continue
        if group["frames"] == 1 and conf < min_single_conf:
            # a lone frame is the shape noise takes: a reading seen once has to be
            # more confident than one the neighbouring frames agree with
            continue
        cues.append(Cue(start=group["start"], end=group["end"], text=text,
                        conf=conf, frames=group["frames"]))

    return cues
