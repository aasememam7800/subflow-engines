"""Does the model read Arabic-Indic digits, or does page segmentation break them?

Renders the digit strings the page corpus uses, reads each one on its own at
three segmentation modes, and records expected against observed. If the model
cannot read ١٢٣٤ on a clean single line, no segmentation choice will save it.

    python3 tools/check_digits.py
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

import font_id
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from ocr_engine.imageops import prepare  # noqa: E402
from ocr_engine.tesseract import Tesseract  # noqa: E402

# The record names the font, not the path, and the same file is carried in the
# repository, so the tool finds it wherever it runs: the runner is Windows and has
# no /usr/share/fonts, which is where run 52595924056 died ("OSError: cannot open
# resource" from ImageFont.truetype). The committed asset is the same Noto Sans
# Arabic the system path holds, and font_id.identify reads the identity out of the
# file itself, so the record cannot claim a font these bytes are not.
FONT_CANDIDATES = [
    ROOT / "tests" / "assets" / "fonts" / "NotoSansArabic-Regular.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf",
]


def _font() -> str:
    for candidate in FONT_CANDIDATES:
        if Path(candidate).exists():
            return str(candidate)
    raise SystemExit("no Noto Sans Arabic font found: looked in "
                     + ", ".join(str(c) for c in FONT_CANDIDATES))
CASES = [
    ("digits_only", "١٢٣٤"),
    ("digits_with_unit", "١٢٣٤ جنيهًا"),
    ("digits_in_sentence", "المبلغ ١٢٣٤ جنيهًا مصريًا"),
    ("latin_date", "2026/12/26"),
]
PSMS = [7, 6, 3]


def _image(name: str, text: str, font) -> "Image.Image":
    """The case's image: the pinned one when it is there, otherwise drawn here.

    Drawing Arabic through PIL needs libraqm for direction and language, and
    Pillow's Windows wheels ship without it - run 52597088438 died at
    draw.text on exactly that. The images are inputs, not measurements, so the
    four of them are rendered once where raqm exists, pinned by the inputs
    archive, and the runner measures over those bytes with its own tesseract.
    Without the pinned file the tool still draws, which is what a machine with
    raqm does.
    """
    pinned = ROOT / ".cache" / "digits" / f"{name}.png"
    if pinned.exists():
        return Image.open(pinned).convert("RGB")
    img = Image.new("RGB", (900, 100), (255, 255, 255))
    ImageDraw.Draw(img).text((880, 50), text, font=font, fill=(0, 0, 0),
                             anchor="rm", direction="rtl", language="ar")
    return img


def main() -> int:
    engine = Tesseract()
    path = _font()
    font = ImageFont.truetype(path, 48)
    rows = []
    for name, text in CASES:
        for psm in PSMS:
            img = _image(name, text, font)
            got = engine.ocr(prepare(img).image, lang="ara", psm=psm)
            rows.append({"case": name, "expected": text, "psm": psm,
                         "observed": got["text"], "confidence": round(got["conf"], 1),
                         "exact": got["text"] == text})
    out = ROOT / "reports" / "digits_ar.json"
    out.write_text(json.dumps({"font": font_id.identify(path), "lang": "ara", "cases": rows, **stamp()},
                              indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    for row in rows:
        print(f"{row['case']:20s} psm {row['psm']}  {row['observed']!r:38s} "
              f"conf {row['confidence']:5.1f}  exact={row['exact']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
