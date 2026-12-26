"""Every dependency a requirements file names has to import, right now.

A mis-pathed requirements file installs nothing and the failure then shows up
three steps later as an import wall in the package, which reads like a package
defect. This makes the install step say what it read and prove it worked, so a
later wall can only be the package.

Usage: assert_imports.py PATH/TO/requirements.txt
"""
from __future__ import annotations

import importlib
import os
import re
import sys

# the distribution name is not always the module name
MODULE_OF = {
    "pillow": "PIL",
    "pypdfium2": "pypdfium2",
    "numpy": "numpy",
    "pytest": "pytest",
    "pyyaml": "yaml",
    "beautifulsoup4": "bs4",
    "python-dateutil": "dateutil",
    "edge-tts": "edge_tts",
}


def module_for(name: str) -> str:
    """The distribution name is not always the module name.

    A name with a dash is a distribution: `edge-tts` installs `edge_tts`. The
    first version of this script imported the distribution name literally and
    reported a dependency that had installed cleanly as missing.
    """
    known = MODULE_OF.get(name.lower())
    if known:
        return known
    return name.replace("-", "_")


def names(path: str) -> list:
    found = []
    with open(path, encoding="utf-8") as handle:
        for row in handle:
            row = row.split("#", 1)[0].strip()
            if not row:
                continue
            match = re.match(r"^([A-Za-z0-9_.\-]+)", row)
            if match:
                found.append(match.group(1))
    return found


def main(argv) -> int:
    if len(argv) < 2:
        print("usage: assert_imports.py requirements.txt")
        return 2
    path = os.path.abspath(argv[1])
    if not os.path.isfile(path):
        print(f"no requirements file at {path!r}: nothing to assert")
        return 1
    print(f"dependencies read from {path!r}")
    bad = 0
    for name in names(path):
        module = module_for(name)
        try:
            loaded = importlib.import_module(module)
        except Exception as exc:                  # noqa: BLE001 - evidence
            print(f"  {name} -> import {module} FAILED: {type(exc).__name__}: {exc}")
            bad += 1
            continue
        where = getattr(loaded, "__file__", None) or "built in"
        version = getattr(loaded, "__version__", None)
        print(f"  {name} -> import {module} ok"
              + (f" {version}" if version else "")
              + f" at {where}")
    print("every declared dependency imports" if not bad
          else f"{bad} declared dependency(ies) did not import")
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
