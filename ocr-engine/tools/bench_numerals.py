"""Does a second, digits-only read repair Arabic numerals? Measure four ways.

The trap this exists to avoid: if the reference is written in Latin digits, a
correct repair of ١٥٠٠ to 1500 scores 0.2667 against a reference "as written" and
0.0000 against a digit-equivalent one. A repair can then improve the published
number without the reading improving at all. So every case is scored twice:

  as written      the characters the page carries, which is what a reader sees
  by value        numerals compared by value, so ٥ and 5 are the same numeral

and each of those with the repair off and on. A case whose glyphs are missing
from the font is flagged, because a tofu box measures nothing.

    python3 tools/bench_numerals.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

try:  # run as a script (tools/ is sys.path[0]) or imported as tools.<name>
    from _stamp import stamp  # noqa: E402
except ImportError:  # pragma: no cover - the import path decides
    from tools._stamp import stamp  # noqa: E402
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import font_id
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from ocr_engine import numerals  # noqa: E402
from ocr_engine.imageops import prepare  # noqa: E402
from ocr_engine.pipeline import OcrConfig, Reader  # noqa: E402
from ocr_engine.text import cer, digit_equivalent_cer  # noqa: E402

ARABIC = "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf"
LATIN = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
# (text, font). The Arabic font has no slash glyph: it renders .notdef, so a date
# written with slashes is drawn in the Latin font or not measured at all.
CASES = [
    ("١٢٣٤", ARABIC),
    ("١٢٣٤ جنيهًا", ARABIC),
    ("المبلغ ١٢٣٤ جنيهًا مصريًا", ARABIC),
    ("1500", LATIN),
    ("2026-12-26", LATIN),
    ("المبلغ 1500 جنيهًا مصريًا", ARABIC),
]


def _render(text: str, font_path: str, size: int = 48) -> Image.Image:
    font = ImageFont.truetype(font_path, size)
    img = Image.new("RGB", (1000, 100), (255, 255, 255))
    ImageDraw.Draw(img).text((980, 50), text, font=font, fill=(0, 0, 0), anchor="rm",
                             direction="rtl", language="ar")
    return img


def _missing_glyphs(text: str, font_path: str) -> list[str]:
    """Characters the font draws as .notdef. Compared against U+FFFF, which no
    font has, so the tofu box is the reference shape."""
    font = ImageFont.truetype(font_path, 48)

    def ink(ch: str) -> int:
        img = Image.new("L", (120, 120), 255)
        ImageDraw.Draw(img).text((20, 20), ch, font=font, fill=0)
        return int((np.array(img) < 128).sum())

    tofu = ink("\uffff")
    return [ch for ch in dict.fromkeys(text) if ch != " " and ink(ch) == tofu]


def main() -> int:
    reader = Reader(OcrConfig(lang="ara"))
    tess = reader.tesseract
    rows = []
    for text, font_path in CASES:
        img = _render(text, font_path)
        prepared = prepare(img).image
        first = tess.ocr(prepared, lang="ara", psm=6)
        repaired_rows, repairs = numerals.repair_rows(
            prepared, [dict(r) for r in first["rows"]], tess, "eng")
        after = " ".join(r["text"] for r in repaired_rows)
        rows.append({
            "expected": text, "font": font_id.identify(font_path), "first": first["text"],
            "after_repair": after, "repairs": repairs,
            "missing_glyphs": _missing_glyphs(text, font_path),
            "cer": {"no_repair_as_written": round(cer(text, first["text"]), 4),
                    "repair_as_written": round(cer(text, after), 4),
                    "no_repair_by_value": round(digit_equivalent_cer(text, first["text"]), 4),
                    "repair_by_value": round(digit_equivalent_cer(text, after), 4)},
        })

    page = ROOT / ".cache" / "pages" / "ar_0_clean.png"
    page_rows = []
    if page.exists():
        for flag in (False, True):
            result = Reader(OcrConfig(lang="ara", repair_numerals=flag)).image(str(page))
            page_rows.append({"repair_numerals": flag, "text": result.text,
                              "repairs": result.pages[0].meta.get("numeric_repairs", [])})

    out = ROOT / "reports" / "numerals_repair.json"
    out.write_text(json.dumps({"cases": rows, "page": page_rows, **stamp()}, indent=1,
                              ensure_ascii=False) + "\n", encoding="utf-8")
    for row in rows:
        print(f"{row['expected']!r:34s} first {row['first']!r:24s} "
              f"after {row['after_repair']!r:24s} repairs {len(row['repairs'])} "
              f"tofu {row['missing_glyphs']} cer {row['cer']}")
    for row in page_rows:
        print(f"page repair={row['repair_numerals']}: {len(row['repairs'])} repairs, "
              f"last line {row['text'].splitlines()[-1]!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
