"""The twelve Windows-only questions, named, and which of them this tree can answer.

The list comes from the hand that made the ocr r52 fixes: twelve places where
"verified on Linux" is not evidence, three of them in code r52 introduced. Each item
is one test in ocr-engine/tests/test_windows_contract.py, named w01 through w12, so a
reader of a run page can tell which question was answered and which was not.

The step this feeds is armed on the CODE rather than on a version number. If the tree
carries `input_damaged`, the checklist file must exist and every one of the twelve must
have a test, and this exits non-zero naming each item that has none. If the tree does
not carry it, the twelve are printed as unrun with the reason and this exits zero:
the cut that carries them is not in this repository yet, and a step that silently ran
nothing would be the vacuity the 1.4.10 record warns about - a green that covers
nothing looks exactly like a green that covers something.

Usage: python .github/scripts/windows_checklist.py [--tree ocr-engine]
"""
from __future__ import annotations

import argparse
import os
import re
import sys

# the marker r52 introduced, and the reason this step can tell an old tree from a new one
ARMED_MARKER = "input_damaged"

ITEMS = [
    (1, "a state folder that cannot be written is a named refusal, driven by an ACL "
        "deny-write rather than a read-only attribute"),
    (2, "a file another process holds open is input_unreadable, not internal_error"),
    (3, "a truncated image is a decode failure with no filename, still input_unreadable"),
    (4, "work-directory cleanup when a killed child still holds a handle"),
    (5, "paths over 260 characters, drive letters, UNC, reserved device names, "
        "trailing dots and case-only collisions"),
    (6, "the realpath containment clause, which resolves junctions and 8.3 names "
        "differently on Windows"),
    (7, "atomic writes and os.replace against an open handle"),
    (8, "tesseract spawn cost, stderr encoding, and the path to the binary"),
    (9, "the video path under the spawn start method, with frames still open"),
    (10, "text outputs written as utf-8 regardless of console code page, Arabic "
         "through the shipped traineddata"),
    (11, "the bytecode guard and any mtime assumption in the mutation table"),
    (12, "the refusal path the suite skips on nt, driven by a cmd or bat stub"),
]
TEST = re.compile(r"^def (test_w(\d\d)_\w+)\(", re.MULTILINE)


def carries_marker(tree: str) -> bool:
    for base, dirs, files in os.walk(tree):
        dirs[:] = [d for d in dirs if d not in ("__pycache__", ".git")]
        for name in files:
            if not name.endswith(".py"):
                continue
            try:
                with open(os.path.join(base, name), "r", encoding="utf-8",
                          errors="replace") as handle:
                    if ARMED_MARKER in handle.read():
                        return True
            except OSError:
                continue
    return False


def covered(path: str) -> dict:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            text = handle.read()
    except OSError:
        return {}
    found = {}
    for name, number in TEST.findall(text):
        found.setdefault(int(number), []).append(name)
    return found


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tree", default="ocr-engine")
    args = parser.parse_args(argv)
    file_path = os.path.join(args.tree, "tests", "test_windows_contract.py")
    armed = carries_marker(args.tree)
    found = covered(file_path)
    print(f"the twelve Windows questions, against {args.tree}")
    print(f"  the tree carries {ARMED_MARKER}: {'yes' if armed else 'no'}")
    print(f"  the checklist file: {file_path} "
          f"({'present' if found else 'absent'})")
    missing = []
    for number, question in ITEMS:
        names = found.get(number) or []
        if names:
            print(f"  w{number:02d} ran        {names[0]}")
        else:
            missing.append(number)
            print(f"  w{number:02d} not run    {question}")
    named = sum(len(names) for names in found.values())
    print(f"  {len(ITEMS)} items, {named} test(s) named for them "
          f"({len(ITEMS) - len(missing)} item(s) with a test, {len(missing)} without)")
    if not armed:
        print("  not armed: this tree does not carry input_damaged, so none of the "
              "twelve ran and this job's green says nothing about them")
        return 0
    if not missing:
        print("  armed: the twelve ran, and the step after this one runs them on their "
              "own and prints their count")
    if missing:
        for number in missing:
            print(f"::error::w{number:02d} has no test in {file_path}, and this tree "
                  f"carries {ARMED_MARKER}, so the question is unasked")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
