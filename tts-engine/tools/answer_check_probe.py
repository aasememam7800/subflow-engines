#!/usr/bin/env python3
"""Prove the answer check is a property, not a list: six cases, three states.

A case is GREEN when record_claims reports 0 findings, RED when it reports more, and INVALID
when it reports no findings line at all - a checker that died must never read as a pass, which
is the same failure as reading a green suite as a working property, one layer down.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FINDINGS = re.compile(r"^(\d+) finding\(s\)$", re.M)


def run_check(tree):
    done = subprocess.run([sys.executable, os.path.join(tree, "tools", "record_claims.py")],
                          capture_output=True, text=True, cwd=tree)
    match = FINDINGS.search(done.stdout or "")
    if not match:
        tail = (done.stdout + done.stderr).strip().splitlines()[-1:] or ["no output"]
        return "INVALID", tail
    return ("GREEN" if int(match.group(1)) == 0 else "RED"), done.stdout.strip().splitlines()[:3]


def edit(tree, name, old, new):
    path = os.path.join(tree, name)
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    if old not in text:
        raise SystemExit("the probe's snippet is not in %s: %r" % (name, old[:60]))
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text.replace(old, new, 1))


def edit_all(tree, name, old, new):
    """Every occurrence: a code written in four places is renamed in four places."""
    path = os.path.join(tree, name)
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    if old not in text:
        raise SystemExit("the probe's snippet is not in %s: %r" % (name, old[:60]))
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text.replace(old, new))


def add_cache_code_and_exemption(tree):
    edit(tree, "tts_engine/contract.py", 'CACHE_CODES = ("any-time", "next-live-query")',
         'CACHE_CODES = ("any-time", "next-live-query", "after-run")')
    edit(tree, "tools/record_claims.py", "EXEMPT_CODES = {",
         'EXEMPT_CODES = {\n    "after-run": "a probe exemption: not a code a caller branches on",')


CASES = [
    ("baseline, nothing changed", None, "GREEN"),
    ("a document row deleted", lambda t: edit(
        t, "ENGINE-NOTES.md",
        "| `costs[].codecs.video` | `no-video` |", "| `costs[].codecs.video` | "), "RED"),
    ("a declared code renamed", lambda t: edit(
        t, "tts_engine/contract.py", '"catalogue-cached",   #',
        '"catalogue-in-store",   #'), "RED"),
    ("the cache answer gains a code, documents untouched", lambda t: edit(
        t, "tts_engine/contract.py", 'CACHE_CODES = ("any-time", "next-live-query")',
        'CACHE_CODES = ("any-time", "next-live-query", "after-run")'), "RED"),
    ("an emitted error code renamed to an undocumented hyphenated one", lambda t: edit(
        t, "tts_engine/contract.py", 'error("mux"', 'error("brand-new-code"'), "RED"),
    ("a new answer code WITH an exemption carrying a reason",
     add_cache_code_and_exemption, "GREEN"),
    ("a code that reaches only a run result loses its row", lambda t: edit(
        t, "ENGINE-NOTES.md",
        "| `input_missing` | `errors[]` | an input path in the job does not exist |\n", ""), "RED"),
    ("a warning code the source emits and no vocabulary declares", lambda t: edit(
        t, "tts_engine/contract.py",
        'WARNING_CODES = ("state_lock_timeout", "state_unreadable", "state_write")',
        'WARNING_CODES = ("state_lock_timeout",)'), "RED"),
    ("a run-result code renamed everywhere it is written",
     lambda t: (edit_all(t, "tts_engine/contract.py", "input_missing", "input_nowhere"),
                edit(t, "ENGINE-NOTES.md", "| `input_missing` |", "| `input_nowhere` |")), "GREEN"),
]


def main():
    failures = 0
    for title, mutate, expected in CASES:
        tree = tempfile.mkdtemp(prefix="answer-probe-")
        try:
            target = os.path.join(tree, "tts_engine")
            shutil.copytree(ROOT, target, ignore=shutil.ignore_patterns(
                "__pycache__", ".git", "out", "*.pyc"))
            if mutate:
                mutate(target)
            state, detail = run_check(target)
            ok = state == expected
            failures += 0 if ok else 1
            print(("ok    " if ok else "FAIL  ") + title + ": " + state
                  + ("" if ok else "  " + str(detail)))
        finally:
            shutil.rmtree(tree, ignore_errors=True)
    print("%d case(s) did not behave as the criterion requires" % failures)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
