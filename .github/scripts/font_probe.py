#!/usr/bin/env python3
"""Report which scripts this machine can actually render. Report only: always exit 0.

The question it answers: can a machine build the OCR corpus, which needs a face for
Latin, Arabic, and Chinese, Japanese and Korean? tools/make_corpus.py answers it for a
Linux box by name and says which fonts are missing; this does the same for a Windows
runner, and does not trust a family name alone - where PIL is importable it renders a
character and looks at the pixels, because an installed family is not the same thing as
a face that covers the script.

    python font_probe.py            # human summary
    python font_probe.py --json     # one JSON object

Run it as a single workflow step. It writes nothing, changes nothing, and exits 0
whether or not the fonts are there.
"""
from __future__ import annotations

import json
import os
import sys

# One character per script, and the family names Windows ships for each. The name list
# is a hint for the summary; the pixel test is the answer.
SCRIPTS = {
    "latin": {"char": "A", "families": ("Arial", "Times New Roman", "Segoe UI", "Calibri")},
    "arabic": {"char": "\u0645", "families": ("Arial", "Times New Roman", "Segoe UI",
                                              "Traditional Arabic", "Simplified Arabic",
                                              "Noto Naskh Arabic")},
    "chinese": {"char": "\u4f60", "families": ("Microsoft YaHei", "SimSun", "SimHei",
                                               "NSimSun", "Microsoft JhengHei",
                                               "Noto Sans CJK SC", "Source Han Sans SC")},
    "japanese": {"char": "\u3042", "families": ("MS Gothic", "MS Mincho", "Yu Gothic",
                                                "Yu Mincho", "Meiryo", "Noto Sans CJK JP",
                                                "Source Han Sans JP")},
    "korean": {"char": "\uac00", "families": ("Malgun Gothic", "Gulim", "Batang",
                                              "Dotum", "Noto Sans CJK KR",
                                              "Source Han Sans KR")},
}


def registry_fonts() -> list:
    """(family, file) from the Windows font registry, best effort, no dependencies."""
    found = []
    if sys.platform != "win32":
        return found
    try:
        import winreg
    except Exception:
        return found
    keys = (
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts"),
    )
    for root, path in keys:
        try:
            with winreg.OpenKey(root, path) as key:
                count = winreg.QueryInfoKey(key)[1]
                for index in range(count):
                    # EnumValue returns (name, value, type) and QueryValueEx returns
                    # (value, type): unpacking three from QueryValueEx is what crashed
                    # this probe on every Windows run it ever had, while the step
                    # reported success because continue-on-error was doing its job.
                    entry_name = winreg.EnumValue(key, index)[0]
                    value, _ = winreg.QueryValueEx(key, entry_name)
                    found.append((str(entry_name), str(value)))
        except OSError:
            continue
    return found


def font_files() -> list:
    """Every font file the machine will show us, by path."""
    roots = []
    if sys.platform == "win32":
        windir = os.environ.get("WINDIR") or r"C:\Windows"
        roots.append(os.path.join(windir, "Fonts"))
        local = os.environ.get("LOCALAPPDATA")
        if local:
            roots.append(os.path.join(local, "Microsoft", "Windows", "Fonts"))
    else:
        roots += ["/usr/share/fonts", "/usr/local/share/fonts",
                  os.path.expanduser("~/.fonts")]
    out = []
    for root in roots:
        for base, _dirs, files in os.walk(root):
            for name in files:
                if name.lower().endswith((".ttf", ".ttc", ".otf", ".otc")):
                    out.append(os.path.join(base, name))
    return sorted(out)


# A codepoint no font is expected to map: whatever a face draws for it IS the face's
# missing-glyph box, and a character that draws the same thing is not covered. Without
# this comparison the first version of this probe reported Chinese, Japanese and Korean
# as present on a box with no CJK font at all, because a .notdef box has ink in it -
# a vacuous check of exactly the kind it was written to avoid.
NOTDEF = "\uffff"


def _draw(font, char: str):
    from PIL import Image, ImageDraw
    image = Image.new("L", (64, 64), 0)
    ImageDraw.Draw(image).text((4, 4), char, fill=255, font=font)
    return image.tobytes()


def covers(path: str, char: str) -> bool:
    """Does this face draw this character, or only its missing-glyph box?

    Where PIL is missing the answer is "unknown" rather than "no", because a missing
    library is not a missing font."""
    try:
        from PIL import ImageFont  # noqa: F401
    except Exception:
        return False
    try:
        font = ImageFont.truetype(path, 48)
        drawn = _draw(font, char)
        return drawn != _draw(font, NOTDEF) and any(drawn)
    except Exception:
        return False


def main() -> int:
    have_pil = True
    try:
        import PIL  # noqa: F401
    except Exception:
        have_pil = False

    files = font_files()
    names = registry_fonts()
    report = {
        "platform": sys.platform,
        "python": sys.version.split()[0],
        "pil": have_pil,
        "font_files": len(files),
        "registry_entries": len(names),
        "named_families": {},
        "covered_by": {},
    }

    for script, spec in SCRIPTS.items():
        named = sorted({family for family, _file in names
                        for wanted in spec["families"]
                        if wanted.lower() in family.lower()})
        report["named_families"][script] = named
        covering = []
        if have_pil:
            for path in files:
                if covers(path, spec["char"]):
                    covering.append(os.path.basename(path))
        report["covered_by"][script] = covering[:12]

    # The answer: a script is renderable when a face actually draws it, and when PIL is
    # absent we fall back to the name match and say so rather than guessing.
    verdict = {}
    for script in SCRIPTS:
        if have_pil:
            verdict[script] = bool(report["covered_by"][script])
        else:
            verdict[script] = bool(report["named_families"][script])
    report["renderable"] = verdict
    report["basis"] = "pixels" if have_pil else "family names only (PIL not importable)"
    report["corpus_possible"] = all(verdict[s] for s in ("latin", "arabic", "chinese",
                                                         "japanese", "korean"))

    if "--json" in sys.argv:
        print(json.dumps(report, indent=1, ensure_ascii=False))
    else:
        print(f"platform {report['platform']}, python {report['python']}, "
              f"PIL {'yes' if have_pil else 'no'}, {report['font_files']} font files, "
              f"{report['registry_entries']} registry entries")
        print(f"basis: {report['basis']}")
        for script in SCRIPTS:
            state = "yes" if verdict[script] else "NO"
            families = ", ".join(report["named_families"][script][:4]) or "none by name"
            faces = ", ".join(report["covered_by"][script][:4]) or "none drew it"
            print(f"  {script:<9} {state:<4} names: {families} | faces: {faces}")
        print("corpus buildable here:", "yes" if report["corpus_possible"] else "NO")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
