"""What an app sees when it asks the OCR engine where tesseract is.

Four cases, each printing the outcome by name rather than by inference:

  default        what a normal Windows install gives it
  package_local  the copy the app ships beside the package, which must win over
                 the system one
  none           nothing anywhere: the engine must refuse with its named error
  explicit_bad   a path the caller gave that is not a file: a caller error, not
                 a reason to fall back silently

Run from the ocr-engine directory.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys

sys.path.insert(0, os.getcwd())

from ocr_engine.tesseract import TesseractError, find_binary  # noqa: E402

PACKAGE_ROOT = os.getcwd()


def report(case, func):
    try:
        print(f"{case}: found {func()}", flush=True)
    except TesseractError as exc:
        print(f"{case}: refused TesseractError: {exc}", flush=True)
    except Exception as exc:  # noqa: BLE001 - evidence
        print(f"{case}: raised {type(exc).__name__}: {exc}", flush=True)


def main() -> int:
    report("default", find_binary)
    report("explicit_bad", lambda: find_binary(os.path.join(PACKAGE_ROOT, "no-such-tesseract.exe")))

    # the copy the app ships beside the package
    system = None
    try:
        system = find_binary()
    except TesseractError:
        pass
    if system:
        vendor = os.path.join(PACKAGE_ROOT, "vendor")
        os.makedirs(vendor, exist_ok=True)
        install_dir = os.path.dirname(system)
        copied = 0
        for name in os.listdir(install_dir):
            source = os.path.join(install_dir, name)
            target = os.path.join(vendor, name)
            if os.path.isfile(source):
                try:
                    shutil.copy2(source, target)
                    copied += 1
                except OSError:
                    pass
        print(f"package_local: copied {copied} files into {vendor}", flush=True)
        report("package_local", find_binary)
    else:
        print("package_local: skipped, there is no system tesseract to copy", flush=True)

    # nothing anywhere, in a child process with a cleaned environment
    child = (
        "import os,sys;sys.path.insert(0,os.getcwd())\n"
        "from ocr_engine.tesseract import find_binary, TesseractError\n"
        "try:\n"
        "    print('found', find_binary())\n"
        "except TesseractError as exc:\n"
        "    print('refused', exc)\n")
    env = {k: v for k, v in os.environ.items()
           if k.upper() not in {"OCR_TESSERACT", "PROGRAMFILES", "PROGRAMFILES(X86)",
                                "PROGRAMW6432"}}
    env["PATH"] = os.pathsep.join(
        part for part in env.get("PATH", "").split(os.pathsep)
        if "tesseract" not in part.lower())
    completed = subprocess.run([sys.executable, "-c", child], capture_output=True,
                               text=True, env=env, cwd=PACKAGE_ROOT)
    print("none: " + (completed.stdout.strip() or completed.stderr.strip())[:400],
          flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
