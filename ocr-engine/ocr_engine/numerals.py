"""A second look at numerals, because a wrong number is worse than a lost word.

The Arabic model reads Arabic-Indic digits as Latin look-alikes (١٢٣٤ comes back
as ١1١, and inside a sentence as 1116). What is tried here, in order, is the set
of repairs tesseract offers for that: a digits-only character whitelist, numeric
classification mode, and a per-glyph pass. Only the Latin-digit case survives
those, so the repair below is deliberately narrow: a run of Latin digits that the
second read agrees with on length, at higher confidence, is substituted; anything
else is left exactly as the first read gave it. Nothing here guesses a digit.
"""
from __future__ import annotations

import re

from PIL import Image

# The ten Latin and the ten Arabic-Indic digits, plus the separators a number
# carries: a date or a decimal point must survive a digits-only read.
WHITELIST = "0123456789٠١٢٣٤٥٦٧٨٩/.,:-"
DIGIT_RUN = re.compile(r"[0-9٠-٩]{2,}")
CONF_GAIN = 5.0          # a repair must beat the first read, not tie with it
MAX_REPAIRS = 4          # per page; each one costs three tesseract calls
MAX_ORIGINAL_CONF = 80.0  # a confident first read is left exactly as it was


def _crop(image: Image.Image, row: dict, pad: int = 4) -> Image.Image:
    left = max(0, row["left"] - pad)
    top = max(0, row["top"] - pad)
    right = min(image.width, row["left"] + row["width"] + pad)
    bottom = min(image.height, row["top"] + row["height"] + pad)
    return image.crop((left, top, right, bottom))


def repair_rows(image: Image.Image, rows: list[dict], tess, lang: str,
                max_repairs: int = MAX_REPAIRS,
                cancel=None) -> tuple[list[dict], list[dict]]:
    """Return (rows, repairs). A row's text is replaced only where the second
    read is longer-or-equal in digits, equal in length, and more confident.

    A cancel travels through here too: a repair is two more recogniser calls per
    row, and they were the same untouchable minutes the page pass was."""
    from .errors import Cancelled
    repairs: list[dict] = []
    budget = max_repairs
    for row in rows:
        if budget <= 0:
            break
        if callable(cancel) and cancel():
            raise Cancelled("the read was cancelled before a numeral repair")
        text = row.get("text") or ""
        run = DIGIT_RUN.search(text)
        if not run:
            continue
        if row.get("conf", 0.0) >= MAX_ORIGINAL_CONF:
            # the first read was confident; rewriting digits it already got right
            # is how a repair turns a good page into a wrong one
            continue
        budget -= 1
        crop = _crop(image, row)
        first = tess.ocr(crop, lang=lang, psm=7, cancel=cancel,
                         extra=("-c", f"tessedit_char_whitelist={WHITELIST}"))
        # a repair is only applied when a second, differently segmented read of the
        # same region gives the same digits: an unchecked rewrite is not a repair
        second = tess.ocr(crop, lang=lang, psm=6, cancel=cancel,
                          extra=("-c", f"tessedit_char_whitelist={WHITELIST}"))
        candidate = first
        digits = re.sub(r"[^0-9]", "", first.get("text") or "")
        confirm = re.sub(r"[^0-9]", "", second.get("text") or "")
        if not digits or digits != confirm:
            continue
        if len(digits) != len(run.group(0)):
            continue
        if candidate.get("conf", 0.0) < row.get("conf", 0.0) + CONF_GAIN:
            continue
        replaced = text[:run.start()] + digits + text[run.end():]
        if replaced == text:
            continue
        repairs.append({"was": text, "now": replaced,
                        "conf_before": round(row.get("conf", 0.0), 1),
                        "conf_after": round(candidate["conf"], 1),
                        "confirmed_by": "a second read at psm 6 gave the same digits"})
        row["text"] = replaced
        row["conf"] = candidate["conf"]
        row["repaired"] = True
    return rows, repairs
