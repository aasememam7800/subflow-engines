"""Does Arabic fail on Windows always, or only when the path is not ASCII?

One measurement, four calls, each printing its own exit code, stderr and the
first characters of stdout. Nothing here changes the engine or the package.

  1. which tesseract the engine discovers, and its version
  2. an Arabic image read with TESSDATA_PREFIX pointing at an ASCII path
  3. the same read with TESSDATA_PREFIX pointing at a directory whose name
     contains an Arabic character
  4. the same read with the 8.3 short form of that directory

If 2 fails, Arabic does not read on this platform at all. If 2 works and 3
fails, the path is what breaks it, and 4 says whether the short form rescues it.

Run from the ocr-engine directory.
"""
from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import sys
import tempfile

PACKAGE = os.getcwd()
# the script runs from the package directory, so the package itself must be
# importable: without this the engine's own discovery cannot be asked at all
sys.path.insert(0, PACKAGE)
PROBE_ROOT = os.path.dirname(os.path.abspath(__file__))
IMAGE = os.path.join(PROBE_ROOT, "ocr-probe-fixtures", "ar.png")
ARABIC_DIR_NAME = "tessdata-عربي"


def call(label: str, args: list, tessdata: str | None) -> None:
    env = dict(os.environ)
    env.pop("TESSDATA_PREFIX", None)
    if tessdata:
        env["TESSDATA_PREFIX"] = tessdata
    print(f"{label}: TESSDATA_PREFIX={tessdata!r}")
    print(f"{label}: argv={args!r}")
    try:
        done = subprocess.run(args, capture_output=True, text=True,
                              errors="replace", env=env, timeout=180)
    except Exception as exc:                      # noqa: BLE001 - evidence
        print(f"{label}: raised {type(exc).__name__}: {exc}")
        return
    print(f"{label}: exit={done.returncode}")
    err = (done.stderr or "").strip()
    out = (done.stdout or "").strip()
    print(f"{label}: stderr={err[:600]!r}")
    print(f"{label}: stdout first 200 characters={out[:200]!r}")


def short_path(path: str) -> str:
    """The 8.3 form of a path, if this machine generates one."""
    if not hasattr(ctypes, "windll"):
        return ""
    buffer = ctypes.create_unicode_buffer(1024)
    written = ctypes.windll.kernel32.GetShortPathNameW(path, buffer, 1024)
    return buffer.value if written else ""


def main() -> int:
    print(f"package root {PACKAGE!r}")
    print(f"arabic fixture {IMAGE!r} exists={os.path.isfile(IMAGE)}")
    try:
        from ocr_engine.tesseract import find_binary
        binary = find_binary()
        print(f"the engine discovers tesseract at {binary!r}")
    except Exception as exc:                      # noqa: BLE001 - evidence
        print(f"the engine's discovery raised {type(exc).__name__}: {exc}")
        binary = shutil.which("tesseract") or ""
        if not binary:
            # a normal Windows install puts it here and does not add it to PATH
            candidate = os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"),
                                     "Tesseract-OCR", "tesseract.exe")
            if os.path.isfile(candidate):
                binary = candidate
        print(f"falling back to {binary!r}")
    if not binary:
        print("no tesseract to measure with")
        return 1

    call("version", [binary, "--version"], None)

    ascii_tessdata = os.path.join(PACKAGE, "tessdata")
    call("ascii-tessdata", [binary, IMAGE, "stdout", "-l", "ara"], ascii_tessdata)

    arabic_root = os.path.join(tempfile.gettempdir(), ARABIC_DIR_NAME)
    try:
        os.makedirs(arabic_root, exist_ok=True)
        for name in os.listdir(ascii_tessdata):
            source = os.path.join(ascii_tessdata, name)
            target = os.path.join(arabic_root, name)
            if os.path.isdir(source):
                shutil.copytree(source, target, dirs_exist_ok=True)
            else:
                shutil.copy2(source, target)
        print(f"arabic tessdata directory {arabic_root!r} exists="
              f"{os.path.isdir(arabic_root)}")
        call("arabic-tessdata", [binary, IMAGE, "stdout", "-l", "ara"], arabic_root)
        short = short_path(arabic_root)
        print(f"8.3 short form of the arabic path: {short!r}")
        if short:
            call("short-form-tessdata", [binary, IMAGE, "stdout", "-l", "ara"], short)
        else:
            print("short-form-tessdata: this machine produced no 8.3 form")
    except Exception as exc:                      # noqa: BLE001 - evidence
        print(f"arabic-path setup raised {type(exc).__name__}: {exc}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
