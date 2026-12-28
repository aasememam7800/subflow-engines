"""Build a labelled test corpus of rendered images.

Every image has known ground-truth text, so accuracy is measured rather than
asserted. Conditions cover what the engine is for: clean scans, light text on
dark video frames, small text, low contrast, skew, blur, noise and outlined
video subtitles."""
from __future__ import annotations

import sys
from pathlib import Path as _Path
sys.path.insert(0, str(_Path(__file__).resolve().parent.parent))

import json
import random
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

_ROOT = Path(__file__).resolve().parent.parent
WINDOWS_FONTS = Path(r"C:\Windows\Fonts")
LATIN_CANDIDATES = [str(_ROOT / "fonts" / "DejaVuSans.ttf"),
                    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                    str(WINDOWS_FONTS / "arial.ttf"),
                    "/System/Library/Fonts/Supplemental/Arial.ttf"]
# Arial is the Arabic fallback on purpose: it carries Arabic glyphs and it is the one
# font present on every Windows machine.
ARABIC_CANDIDATES = [str(_ROOT / "fonts" / "NotoSansArabic-Regular.ttf"),
                     "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf",
                     str(WINDOWS_FONTS / "arial.ttf"),
                     "/System/Library/Fonts/Supplemental/Arial.ttf"]
CANDIDATES = {
    "latin": LATIN_CANDIDATES, "arabic": ARABIC_CANDIDATES,
    "french": LATIN_CANDIDATES, "german": LATIN_CANDIDATES,
    "turkish": LATIN_CANDIDATES, "spanish": LATIN_CANDIDATES,
    "japanese": [str(_ROOT / "fonts" / "NotoSansJP-Regular.otf")],
    "korean": [str(_ROOT / "fonts" / "NotoSansKR-Regular.ttf")],
    "chinese": [str(_ROOT / "fonts" / "NotoSansSC-Regular.otf")],
}


def _first_existing(candidates):
    for candidate in candidates:
        if Path(candidate).exists():
            return candidate
    return ""


FONTS = {script: _first_existing(candidates)
         for script, candidates in CANDIDATES.items()}


def font_path(script):
    """The font for this script, or a named failure listing every path tried.

    A fixed path is a statement about one machine: the Linux paths made this builder
    fail on Windows with "cannot open resource", which arrived as forty errors in a
    suite run rather than one message saying which font was missing."""
    chosen = FONTS.get(script)
    if chosen:
        return chosen
    raise FileNotFoundError(
        f"no font for {script}: the corpus fixtures need one and none of these exists "
        f"here: " + ", ".join(CANDIDATES.get(script, [])))


def missing_fonts():
    return sorted(script for script, path in FONTS.items() if not path)


def _font_files():
    """Every font file named here that exists on this machine, in candidate order.

    The page cache records a face by file name, and a name is not a path: the same
    face lives in a different directory on every operating system. A reader holding
    only the name asks this list where it lives now."""
    seen = []
    for candidates in CANDIDATES.values():
        for candidate in candidates:
            if Path(candidate).exists() and candidate not in seen:
                seen.append(candidate)
    return seen


# One string per script, chosen to be drawn from that script's own letters. It is the
# question asked of a face: can you draw this, yourself, or do you answer with a box?
SCRIPT_PROBE = {
    "latin": "AaBb",
    "arabic": "\u0645\u0631\u062d\u0628\u0627",
    "japanese": "\u65e5\u672c\u8a9e",
    "korean": "\ud55c\uad6d\uc5b4",
    "chinese": "\u4e2d\u6587\u5b57",
}

# Two notdef references, because one is not enough: a fallback face can draw a box for
# one code point it lacks and nothing at all for another, so a single reference accepts
# the box as a glyph. U+FFFF is unassigned in every font; U+E000 is private use and is
# unassigned in every font that does not ship icons.
_NOTDEF = ("\uffff", "\ue000")
_PROBE_SIZE = 48


def _glyph_bitmap(font, char):
    mask = font.getmask(char)
    return mask.size, bytes(mask)


def _covers(font_file, text):
    """Whether this face draws every character of `text` itself, not with a placeholder.

    A face that has no glyph for a character does not fail: it draws .notdef, which is
    usually a hollow box and occasionally nothing at all. Both look like ink to a check
    that only asks whether something was drawn, so the question here is whether the
    bitmap equals the face's own notdef - either of the two references - or is empty.
    """
    font = ImageFont.truetype(str(font_file), _PROBE_SIZE)
    references = {_glyph_bitmap(font, char) for char in _NOTDEF}
    for char in text:
        if char.isspace():
            continue
        bitmap = _glyph_bitmap(font, char)
        if bitmap in references or not any(bitmap[1]):
            return False
    return True

TEXTS = {
    "latin": [
        "The quick brown fox jumps over 13 lazy dogs.",
        "Subtitle engine version 4 is ready for review.",
        "Meeting moved to Thursday at 9:30 in room 214.",
    ],
    "arabic": [
        "مرحبا بكم في هذا الفيديو التعليمي",
        "الاجتماع يوم الخميس الساعة التاسعة والنصف",
        "هذا النص مكتوب على الشاشة لاختبار القراءة",
    ],
    "japanese": [
        "これは画面に表示されたテキストです",
        "会議は木曜日の午前九時半からです",
    ],
    "korean": [
        "이것은 화면에 표시된 텍스트입니다",
        "회의는 목요일 오전 아홉 시 반입니다",
    ],
    "french": [
        "Le sous-titre français est prêt pour la révision.",
        "La réunion est déplacée à jeudi, neuf heures et demie.",
    ],
    "german": [
        "Der Untertitel ist fertig für die Prüfung.",
        "Die Besprechung ist am Donnerstag um halb zehn.",
    ],
    "turkish": [
        "Altyazı inceleme için hazır durumda.",
        "Toplantı perşembe günü saat dokuz buçukta.",
    ],
    "spanish": [
        "El subtítulo está listo para la revisión.",
        "La reunión es el jueves a las nueve y media.",
    ],
    "chinese": [
        "这是屏幕上的文字，用来测试识别。",
        "会议改到星期四上午九点半。",
    ],
}

DEFAULT_LANGUAGES = ("latin", "arabic", "japanese", "korean")

CONDITIONS = [
    "clean", "dark", "small", "low_contrast", "rotated", "blurred", "noisy", "outlined",
]

RTL = {"arabic"}


def _font(script: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(FONTS[script], size)


def _draw_text(img: Image.Image, text: str, script: str, *, size: int,
               fill=(0, 0, 0), stroke_width: int = 0, stroke_fill=None) -> None:
    draw = ImageDraw.Draw(img)
    font = _font(script, size)
    rtl = script in RTL
    if rtl:
        draw.text((img.width - 40, img.height // 2), text, font=font, fill=fill,
                  anchor="rm", direction="rtl", language="ar",
                  stroke_width=stroke_width, stroke_fill=stroke_fill)
    else:
        draw.text((40, img.height // 2), text, font=font, fill=fill,
                  anchor="lm", stroke_width=stroke_width, stroke_fill=stroke_fill)


def render(text: str, script: str, condition: str, seed: int = 0) -> Image.Image:
    size = 44 if script != "japanese" else 40
    if condition == "small":
        size = 16
    if condition == "low_contrast":
        size = 40
    height = {"small": 70}.get(condition, 200)
    width = 1280
    img = Image.new("RGB", (width, height), (255, 255, 255))
    if condition == "dark":
        img = Image.new("RGB", (width, height), (12, 12, 16))
        _draw_text(img, text, script, size=size, fill=(245, 245, 245))
    elif condition == "low_contrast":
        _draw_text(img, text, script, size=size, fill=(186, 186, 186))
    elif condition == "outlined":
        img = Image.new("RGB", (width, height), (38, 58, 92))
        _draw_text(img, text, script, size=40, fill=(255, 255, 255),
                   stroke_width=3, stroke_fill=(0, 0, 0))
    elif condition == "rotated":
        _draw_text(img, text, script, size=40)
        img = img.rotate(4.0, resample=Image.BICUBIC, fillcolor=(255, 255, 255), expand=True)
    elif condition == "blurred":
        _draw_text(img, text, script, size=40)
        img = img.filter(ImageFilter.GaussianBlur(1.4))
    elif condition == "noisy":
        _draw_text(img, text, script, size=40)
        rng = np.random.default_rng(seed)
        arr = np.asarray(img).astype(np.int16)
        arr += rng.normal(0, 16, arr.shape).astype(np.int16)
        img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
    else:  # clean, small
        _draw_text(img, text, script, size=size)
    return img


def build(root: str | Path, *, scripts: list[str] | None = None,
          conditions: list[str] | None = None, seed: int = 7) -> list[dict]:
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    scripts = scripts or list(DEFAULT_LANGUAGES)
    conditions = conditions or CONDITIONS
    manifest: list[dict] = []
    random.seed(seed)
    for script in scripts:
        for index, text in enumerate(TEXTS[script]):
            for condition in conditions:
                name = f"{script}_{index}_{condition}.png"
                img = render(text, script, condition, seed=seed + index)
                path = root / name
                img.save(path)
                manifest.append({
                    "file": str(path),
                    "name": name,
                    "script": script,
                    "condition": condition,
                    "text": text,
                    "size": [img.width, img.height],
                })
    (root / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2),
                                        encoding="utf-8")
    return manifest


if __name__ == "__main__":
    import sys
    target = sys.argv[1] if len(sys.argv) > 1 else "corpus"
    scripts = sys.argv[2].split(",") if len(sys.argv) > 2 else None
    conditions = sys.argv[3].split(",") if len(sys.argv) > 3 else None
    items = build(target, scripts=scripts, conditions=conditions)
    print(f"wrote {len(items)} images to {target}")
