"""Rewrite the named files with LF endings, or say they already had them.

Windows writes text mode, and this repository is `* -text`, so a file a pack
step generates there keeps its CRLF. Committed, that reads as a whole-file
change against every earlier cut - 3522 insertions and 3049 deletions on the
language-declaration branch, almost all of it line endings - and a reviewer
cannot see the change under the churn.

The bytes the packers hash are these files, so they are normalised before a
packer runs rather than after: a manifest normalised after packing would no
longer be the manifest inside the archive it describes.

Exit status is the answer: 0 means every named file ends in LF now, non-zero
means one could not be read or written.
"""

from __future__ import annotations

import sys
from pathlib import Path


def main(argv: list[str]) -> int:
    if not argv:
        print("usage: lf_paths.py <file> [file ...]", file=sys.stderr)
        return 1
    changed = []
    for name in argv:
        path = Path(name)
        try:
            data = path.read_bytes()
        except OSError as error:
            print(f"REFUSED: {name} could not be read: {error}", file=sys.stderr)
            return 1
        new = data.replace(b"\r\n", b"\n")
        if new == data:
            continue
        try:
            path.write_bytes(new)
        except OSError as error:
            print(f"REFUSED: {name} could not be written: {error}", file=sys.stderr)
            return 1
        changed.append(name)
    if changed:
        print("LF: " + ", ".join(changed))
    else:
        print("LF: every named file already ended in LF")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
