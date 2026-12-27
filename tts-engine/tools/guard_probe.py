#!/usr/bin/env python3
"""Prove the four widened guards have teeth, in the shape each was blind to.

Three states per case: GREEN, RED, INVALID (the run produced no outcome, e.g. a collection
error) - a guard that cannot tell a crash from a pass is the failure it catches, one layer up.
"""
import os
import shutil
import subprocess
import sys
import tempfile

DEFAULT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def run(tree, node):
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", node],
                          capture_output=True, text=True, cwd=tree)
    text = done.stdout + done.stderr
    if not any(word in text for word in ("passed", "failed", "error")):
        return "INVALID", text.strip().splitlines()[-1:] or ["no output"]
    if done.returncode == 0:
        return "GREEN", ""
    return "RED", [l for l in text.splitlines() if l.startswith(("FAILED", "E "))][:2]


def append(tree, name, text):
    path = os.path.join(tree, name)
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(text)


def replace(tree, name, old, new, count=1):
    path = os.path.join(tree, name)
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    if old not in text:
        raise SystemExit("snippet not found in %s: %r" % (name, old[:50]))
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text.replace(old, new, count))


def hyphenated_undocumented(tree):
    # every occurrence, so the renamed code is gone from the emitted set entirely
    replace(tree, "tts_engine/contract.py", 'error("readback"', 'error("brand-new-code"', -1)


def hyphenated_documented(tree):
    hyphenated_undocumented(tree)
    replace(tree, "ENGINE-NOTES.md", "`readback`", "`brand-new-code`")


def unc_in_the_record(tree):
    """A UNC path in the record the test actually reads, with its ran_in marker intact."""
    import json
    path = os.path.join(tree, "records", "mutation-table.json")
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    data.setdefault("entries", []).append(
        {"id": "PROBE", "detail": "\\\\server\\share\\notes\\run.txt"})
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)
        fh.write("\n")


def raised_code_undocumented(tree):
    """A hyphenated code raised by an exception class: the shape the collector could not see."""
    replace(tree, "tts_engine/subtitles.py",
            'raise SubtitleFormatError(\n                "bad_encoding",',
            'raise SubtitleFormatError(\n                "raised-new-code",')


CASES = [
    ("a hyphenated undocumented emitted code", hyphenated_undocumented,
     "tests/test_r3.py::test_every_emitted_error_code_is_documented", "RED"),
    ("the same code with its document row renamed to match", hyphenated_documented,
     "tests/test_r3.py::test_every_emitted_error_code_is_documented", "GREEN"),
    ("a hyphenated code raised by an exception class", raised_code_undocumented,
     "tests/test_r3.py::test_every_emitted_error_code_is_documented", "RED"),
    ("a UNC path in a shipped record's free text",
     unc_in_the_record,
     "tests/test_records.py", "RED"),
    ("a two-letter region fragment back in the tree",
     lambda t: append(t, "tts_engine/_region_aa.py", "VALUE = 1\n"),
     "tests/test_review3.py::test_the_archive_holds_only_those_kinds_of_file", "RED"),
    ("a permissive licence file named MIT.txt at the root",
     lambda t: append(t, "MIT.txt", "Permission is hereby granted, free of charge...\n"),
     "tests/test_licence.py::test_no_permissive_licence_file_sneaks_in", "RED"),
]


def main(argv):
    root = os.path.abspath(argv[1]) if len(argv) > 1 else DEFAULT_ROOT
    failures = 0
    print("probing", root)
    for title, mutate, node, expected in CASES:
        tree = tempfile.mkdtemp(prefix="guard-probe-")
        try:
            target = os.path.join(tree, "tts_engine")
            shutil.copytree(root, target, ignore=shutil.ignore_patterns(
                "__pycache__", ".git", "out", "*.pyc"))
            mutate(target)
            state, detail = run(target, node)
            ok = state == expected
            failures += 0 if ok else 1
            print(("ok    " if ok else "FAIL  ") + title + ": " + state
                  + ("" if ok else "  " + str(detail)))
        finally:
            shutil.rmtree(tree, ignore_errors=True)
    print("%d case(s) did not behave as the criterion requires" % failures)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
