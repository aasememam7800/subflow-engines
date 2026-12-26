"""Every text-mode open() in this package names its encoding.

A test that reads a file without naming an encoding reads it in the platform
default: utf-8 on most Linux boxes, cp1252 on an en-US Windows one. The failure
that produced this tool was an Arabic report read that way, which decoded on Linux
and raised on Windows, so the same suite passed in one place and failed in another
for a reason that had nothing to do with the engine.

A grep for `open(` finds binary modes, calls whose encoding is on a continuation
line, and prose inside docstrings - sixteen lines of which five were not calls at
all. So the check parses instead: every call to open() in a shipped .py that is
text mode and carries no `encoding=` keyword is a finding, named by file and line.

Run it directly, or through the test that calls scan():
    python3 tools/encoding_scan.py
"""
import ast
import os
import sys

SKIP_DIRS = {"__pycache__", ".pytest_cache", ".git", "out"}


def _mode(node):
    mode = "r"
    if len(node.args) > 1 and isinstance(node.args[1], ast.Constant):
        mode = node.args[1].value
    for keyword in node.keywords:
        if keyword.arg == "mode" and isinstance(keyword.value, ast.Constant):
            mode = keyword.value.value
    return str(mode)


def scan(root):
    """[(path, line)] for every text-mode open() with no encoding, sorted."""
    findings = []
    for base, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for name in sorted(files):
            if not name.endswith(".py"):
                continue
            path = os.path.join(base, name)
            with open(path, encoding="utf-8") as fh:
                source = fh.read()
            for node in ast.walk(ast.parse(source)):
                if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                        and node.func.id == "open"):
                    continue
                if "encoding" in {k.arg for k in node.keywords}:
                    continue
                if "b" in _mode(node):
                    continue
                findings.append((os.path.relpath(path, root), node.lineno))
    return sorted(findings)


def main(argv=None):
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    findings = scan(root)
    for path, line in findings:
        print(f"{path}:{line}: a text-mode open() with no encoding")
    print(f"{len(findings)} finding(s)")
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
