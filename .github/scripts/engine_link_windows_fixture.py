"""Point the layer's own test fixtures at a Windows directory.

The layer validates that inputs exist, so its suite pins a handful of real
files at fixed POSIX paths: tests/conftest.py:45-47 lists /tmp/in.txt and
friends, and tests/test_adversarial.py uses /tmp/in.txt directly. On Windows
"/tmp/in.txt" is not a path, so the suite cannot pass there unchanged.

This rewrites "/tmp/" to a directory under the runner's temp folder, with
forward slashes, which Windows accepts, and creates every file the fixtures
name. It changes the tests and not the package, and it prints what it changed so
a suite result on Windows is never mistaken for a verdict on the layer's own
files.
"""
from __future__ import annotations

import os
import sys
import tempfile

PACKAGE = "engine-link"
TESTS = os.path.join(PACKAGE, "tests")
FIXTURE = os.path.join(tempfile.gettempdir(), "engine-link-fixture")
BASE = FIXTURE.replace("\\", "/") + "/"

# the files the fixtures name, and what a plausible content is for each
FILES = {
    "in.txt": "the layer's own text fixture\n",
    "x.txt": "the layer's own second text fixture\n",
    "a.png": None,
    "b.png": None,
    "one.json": '{"one": 1}\n',
    "two.json": '{"two": 2}\n',
    "clip.mp4": None,
    "in.mp4": None,
    "in.ogg": None,
}


def png_bytes() -> bytes:
    """A 1x1 PNG, so an image input is a real image and not a placeholder."""
    import base64
    return base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmM"
        "IQAAAABJRU5ErkJggg==")


def main() -> int:
    if not os.path.isdir(TESTS):
        print(f"no tests directory at {TESTS!r}: nothing to adapt")
        return 1
    os.makedirs(FIXTURE, exist_ok=True)
    for name, text in FILES.items():
        path = os.path.join(FIXTURE, name)
        if text is None:
            with open(path, "wb") as handle:
                handle.write(png_bytes() if name.endswith(".png")
                             else b"\x00" * 1024)
        else:
            with open(path, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
    print(f"fixture files written under {FIXTURE!r}")

    changed = 0
    for name in sorted(os.listdir(TESTS)):
        if not name.endswith(".py"):
            continue
        path = os.path.join(TESTS, name)
        with open(path, encoding="utf-8") as handle:
            body = handle.read()
        found = body.count("/tmp/")
        if not found:
            continue
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(body.replace("/tmp/", BASE))
        print(f"  {path}: {found} fixed path(s) pointed at the fixture directory")
        changed += found
    print(f"adapted {changed} fixed path(s) across the suite; this adaptation is the "
          f"runner's, not the package's")
    return 0


if __name__ == "__main__":
    sys.exit(main())
