"""What the file index looks like on this platform, for one file.

The layer compares the identity it reads from an open descriptor (`os.fstat`)
with the identity it reads from the name afterwards (`os.stat`). Where the two
platforms disagree about whether that identity exists, the comparison has to
know the difference between "no index" and "another file", and the only way to
know which one this platform does is to print it.

    python tools/stat_probe.py                # a temp file and a deep path
    python tools/stat_probe.py out.txt ...    # files you name

For each file: `st_dev` and `st_ino` from the name, `st_dev` and `st_ino` from
the descriptor, whether they are equal, the size both ways, and the path length.
A zero inode on the name's side with a real one on the descriptor's is the
"no index" case; two non-zero and different is the "another file" case.
"""

from __future__ import annotations

import os
import sys
import tempfile


def report(label: str, path: str) -> None:
    print(f"--- {label}")
    print(f"    path          {path}")
    print(f"    length        {len(path)}")
    print(f"    os.name       {os.name}   platform {sys.platform}   python {sys.version.split()[0]}")
    real = os.path.realpath(path)
    print(f"    realpath      {real}")
    print(f"    realpath ==   {real == path}")
    name = os.stat(path)
    # The same flag the layer passes. This probe only asks the descriptor for its
    # identity and never reads bytes, so text mode would not change its numbers
    # today; it is here so the call has one shape wherever it appears, and so the
    # next person to copy it copies the binary one.
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0))
    try:
        held = os.fstat(descriptor)
    finally:
        os.close(descriptor)
    print(f"    stat          st_dev={name.st_dev} st_ino={name.st_ino} st_size={name.st_size}")
    print(f"    fstat         st_dev={held.st_dev} st_ino={held.st_ino} st_size={held.st_size}")
    same = (name.st_dev, name.st_ino) == (held.st_dev, held.st_ino)
    print(f"    identical     {same}")
    print(f"    index present name={bool(name.st_dev and name.st_ino)} "
          f"descriptor={bool(held.st_dev and held.st_ino)}")


def deep_path(root: str) -> str:
    """A path past 260 characters, which is where Windows stops querying the index."""

    directory = root
    while len(os.path.join(directory, "leaf.txt")) < 280:
        directory = os.path.join(directory, "d" * 40)
    os.makedirs(directory, exist_ok=True)
    return os.path.join(directory, "leaf.txt")


def main(argv: list[str]) -> int:
    if argv:
        for path in argv:
            report(os.path.basename(path), path)
        return 0
    root = tempfile.mkdtemp(prefix="stat-probe-")
    short = os.path.join(root, "leaf.txt")
    with open(short, "w", encoding="utf-8") as handle:
        handle.write("one line\n")
    report("short temp path", short)
    long = deep_path(root)
    with open(long, "w", encoding="utf-8") as handle:
        handle.write("one line\n")
    report("deep temp path (past 260)", long)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
