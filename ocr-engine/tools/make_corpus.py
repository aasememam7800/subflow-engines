"""Build a labelled test corpus of rendered images.

Every image has known ground-truth text, so accuracy is measured rather than
asserted. Conditions cover what the engine is for: clean scans, light text on
dark video frames, small text, low contrast, skew, blur, noise and outlined
video subtitles."""
from __future__ import annotations

import os
import sys
from pathlib import Path as _Path
sys.path.insert(0, str(_Path(__file__).resolve().parent.parent))
ROOT = _Path(__file__).resolve().parent.parent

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
    "japanese": [str(_ROOT / "fonts" / "NotoSansJP-Regular.otf"),
                 str(_ROOT / "fonts" / "NotoSansCJKjp-Regular.otf")],
    "korean": [str(_ROOT / "fonts" / "NotoSansKR-Regular.ttf"),
               str(_ROOT / "fonts" / "NotoSansCJKkr-Regular.otf")],
    "chinese": [str(_ROOT / "fonts" / "NotoSansSC-Regular.otf"),
                str(_ROOT / "fonts" / "NotoSansCJKsc-Regular.otf")],
    "devanagari": [str(_ROOT / "fonts" / "NotoSansDevanagari-Regular.ttf"),
                   "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf",
                   str(WINDOWS_FONTS / "mangal.ttf"),
                   str(WINDOWS_FONTS / "nirmala.ttf")],
}


def _first_existing(candidates):
    for candidate in candidates:
        if Path(candidate).exists():
            return candidate
    return ""


# One character per script, used to decide whether a face can draw it. The family
# candidate list stays FIRST: a deliberate choice beats a fallback. The fallback exists
# because the candidate list is a statement about particular machines - it named no
# Japanese, Korean or Chinese face on a box that had DroidSansFallbackFull all along, so
# missing_fonts() reported three scripts missing and was believed. A tool that reads its
# own list and reports the result as a fact about the machine is the same defect as a
# reader that trusts a stale claim.
SCRIPT_PROBE = {"latin": "A", "arabic": "\u0645", "french": "\u00e9",
                "german": "\u00df", "turkish": "\u011f", "spanish": "\u00f1",
                "japanese": "\u3042", "korean": "\uac00", "chinese": "\u4f60",
                "devanagari": "\u0915"}
# Two characters no font has a glyph for, and they are not the same character: a face
# may draw its last-resort glyph for one and a plain box for the other. Comparing
# against one of them was enough to accept DroidSansFallbackFull for Hangul, where it
# draws a box for U+AC00 and nothing at all for U+FFFF - so every Korean page in the
# corpus was fourteen hollow boxes read as zeros. Both are compared now.
NOTDEF = ("\uffff", "\ue000")


def _font_files() -> list:
    roots = []
    if sys.platform == "win32":
        windir = os.environ.get("WINDIR") or r"C:\Windows"
        roots.append(os.path.join(windir, "Fonts"))
        local = os.environ.get("LOCALAPPDATA")
        if local:
            roots.append(os.path.join(local, "Microsoft", "Windows", "Fonts"))
    else:
        roots += ["/usr/share/fonts", "/usr/local/share/fonts",
                  os.path.expanduser("~/.fonts"), str(_ROOT / "fonts")]
    out = []
    for root in roots:
        for base, _dirs, files in os.walk(root):
            for name in files:
                if name.lower().endswith((".ttf", ".ttc", ".otf", ".otc")):
                    out.append(os.path.join(base, name))
    return sorted(out)


def _draw(font, char: str) -> bytes:
    from PIL import Image, ImageDraw
    image = Image.new("L", (64, 64), 0)
    ImageDraw.Draw(image).text((4, 4), char, fill=255, font=font)
    return image.tobytes()


def _covers(path: str, char: str) -> bool:
    """Draws this character, rather than only its missing-glyph box.

    Checked against every notdef reference, not one: a face that draws a box for the
    probe character and nothing for U+FFFF passes a single comparison while carrying
    no glyph at all."""
    try:
        font = ImageFont.truetype(path, 48)
        drawn = _draw(font, char)
        if not any(drawn):
            return False
        return all(drawn != _draw(font, missing) for missing in NOTDEF)
    except Exception:
        return False


def _fallback_font(script: str) -> str:
    probe = SCRIPT_PROBE.get(script)
    if not probe:
        return ""
    for path in _font_files():
        if _covers(path, probe):
            return path
    return ""


def _resolve(script: str) -> tuple:
    chosen = _first_existing(CANDIDATES.get(script, []))
    if chosen:
        return chosen, "candidate"
    return _fallback_font(script), "fallback"


_RESOLVED = {script: _resolve(script) for script in CANDIDATES}
FONTS = {script: path for script, (path, _how) in _RESOLVED.items()}
FONT_SOURCE = {script: how for script, (_path, how) in _RESOLVED.items()}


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


def _digest(path: str) -> str:
    import hashlib
    try:
        with open(path, "rb") as handle:
            return hashlib.sha256(handle.read()).hexdigest()
    except OSError:
        return ""


def missing_fonts():
    return sorted(script for script, path in FONTS.items() if not path)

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
    return ImageFont.truetype(font_path(script), size)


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



def _recorded_path(path: Path) -> str:
    """How the manifest records an image: relative to the tree, never absolute.

    A manifest that carries the machine's absolute path makes a rebuild on another
    machine produce a different manifest for byte-identical pages - a record that
    changes when nothing changed, and one that a reader cannot follow inside an
    extracted archive. A target outside the tree is recorded by its name, because
    there is no tree-relative form to record."""
    try:
        return Path(path).resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return Path(path).name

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
                face = font_path(script)
                manifest.append({
                    "file": _recorded_path(path),
                    "name": name,
                    "script": script,
                    "condition": condition,
                    "text": text,
                    "size": [img.width, img.height],
                    # the face is part of what a measurement is a measurement of: a
                    # table built on NotoSansJP and one built on DroidSansFallbackFull
                    # are tables of different pages, and a reader comparing them needs
                    # to know that without guessing
                    "font": Path(face).name,
                    "font_sha256": _digest(face),
                    "font_source": FONT_SOURCE.get(script, ""),
                })
    (root / "sources.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2),
                                        encoding="utf-8")
    return manifest


if __name__ == "__main__":
    import sys
    target = sys.argv[1] if len(sys.argv) > 1 else "corpus"
    scripts = sys.argv[2].split(",") if len(sys.argv) > 2 else None
    conditions = sys.argv[3].split(",") if len(sys.argv) > 3 else None
    items = build(target, scripts=scripts, conditions=conditions)
    print(f"wrote {len(items)} images to {target}")
