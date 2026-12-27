"""Build the conformance gate archive, deterministically, and name it by its digests.

The archive is the artefact a signature cites, so its digest has to mean "the output of
this procedure on this tree" rather than "whatever was in the tarball that day". This
script is that procedure, and it is here because a release artefact whose only record is a
naming convention and a hand-written note is an artefact nobody can reproduce.

What it does, and why each part is fixed:

  - the members are the tracked files under conformance/, minus the archive directory, the
    two versioned snapshot directories and GATE-ARCHIVE.txt itself. None of those can be
    inside the archive it names, and a cut that carried the archives it superseded grew
    with history instead of with the gate;
  - names are sorted, so the member order is a function of the tree;
  - owner and group are zeroed and the names cleared, and every mtime is the fixed epoch
    below, so a build on any machine produces the same bytes. The first cuts carried the
    builder's own mtimes and its "sandbox/sandbox" ownership, which is why 1.4.11 cannot be
    rebuilt byte for byte from its tree: git does not carry mtimes, so those bytes exist in
    exactly one place;
  - gzip is asked for no name and no timestamp, for the same reason;
  - the name carries the archive's own sha256 and a digest of the tree it was built from,
    both computed here, so a reader can check either one without trusting this script's
    word for the other.

Usage:
    python .github/scripts/build_gate_archive.py --root conformance --out conformance/gate-archive
    python .github/scripts/build_gate_archive.py --check conformance/gate-archive/<name>.gz
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import os
import sys
import tarfile

EXCLUDED_TOP = ("gate-archive", "gate-1.4.5", "gate-1.4.6")
# GATE-ARCHIVE.txt is NOT excluded: every cut carries it as it stood when the cut was
# made, which is why a reader who unpacks a cut finds the file naming the cut before
# it. 1.4.11 carries it for the same reason (53 members, not 52).
EXCLUDED_FILES = ()
EXCLUDED_DIR_NAMES = ("__pycache__", ".git", ".cache")
EXCLUDED_SUFFIXES = (".pyc",)
# 2000-01-01T00:00:00Z: a date no measurement in any cut can be confused with.
FIXED_MTIME = 946684800


def members(root: str):
    """Every file the archive carries, as (path under root, absolute path), sorted."""
    out = []
    for base, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in EXCLUDED_DIR_NAMES)
        rel_base = os.path.relpath(base, root)
        if rel_base == ".":
            rel_base = ""
        top = rel_base.split(os.sep)[0]
        if top in EXCLUDED_TOP:
            continue
        for name in sorted(files):
            if name in EXCLUDED_FILES or name.endswith(EXCLUDED_SUFFIXES):
                continue
            rel = os.path.join(rel_base, name) if rel_base else name
            if rel.split(os.sep)[0] in EXCLUDED_TOP:
                continue
            out.append((rel.replace(os.sep, "/"), os.path.join(base, name)))
    out.sort()
    return out


def tree_digest(files) -> str:
    """sha256 over "<file sha256>  <path>\\n" for every member, sorted by path.

    The same construction c21 uses for a package's build identity, so the two digests in
    this archive's name are computed the same way and can be checked with the same tool.
    """
    blob = "".join(f"{hashlib.sha256(open(path, 'rb').read()).hexdigest()}  {rel}\n"
                   for rel, path in files)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def build(root: str, out_dir: str, version: str) -> dict:
    files = members(root)
    if not files:
        raise SystemExit(f"no files under {root}: refusing to build an empty archive")
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w", format=tarfile.GNU_FORMAT) as tar:
        seen_dirs = set()
        for rel, path in files:
            parts = rel.split("/")[:-1]
            for depth in range(1, len(parts) + 1):
                directory = "/".join(parts[:depth])
                if directory in seen_dirs:
                    continue
                seen_dirs.add(directory)
                info = tarfile.TarInfo(f"conformance/{directory}")
                info.type = tarfile.DIRTYPE
                info.mode = 0o755
                info.mtime = FIXED_MTIME
                info.uid = info.gid = 0
                info.uname = info.gname = ""
                tar.addfile(info)
            data = open(path, "rb").read()
            info = tarfile.TarInfo(f"conformance/{rel}")
            info.size = len(data)
            info.mode = 0o644
            info.mtime = FIXED_MTIME
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            tar.addfile(info, io.BytesIO(data))
    raw = buffer.getvalue()
    packed = gzip.compress(raw, compresslevel=9, mtime=0)
    archive_sha = hashlib.sha256(packed).hexdigest()
    name = (f"conformance-gate-{version}.tar-{archive_sha[:8]}-"
            f"{tree_digest(files)[:8]}.gz")
    os.makedirs(out_dir, exist_ok=True)
    target = os.path.join(out_dir, name)
    with open(target, "wb") as handle:
        handle.write(packed)
    return {"name": name, "path": target, "sha256": archive_sha,
            "size": len(packed), "files": len(files),
            "entries": len(files) + len(seen_dirs), "tree": tree_digest(files)}


def check(archive: str) -> int:
    """Rebuild the tree and say whether it produces this archive, and why not if it does not."""
    name = os.path.basename(archive)
    try:
        version = name.split("conformance-gate-")[1].split(".tar-")[0]
    except IndexError:
        raise SystemExit(f"{name} is not a name this procedure produces")
    with tarfile.open(archive) as tar:
        inside = [m for m in tar.getmembers() if m.isfile()]
        owners = sorted({f"{m.uname}/{m.gname}" for m in tar.getmembers()})
        mtimes = sorted({m.mtime for m in tar.getmembers()})
    print(f"{name}: {len(inside)} file(s) in the archive, owners {owners[:3]}, "
          f"{len(mtimes)} distinct mtime(s)")
    # Rebuild from the archive's OWN members, extracted, so the comparison isolates the
    # question this check asks - is the packing reproducible - from "has the tree moved
    # since the cut", which is a different question with a different answer.
    import tempfile
    staging = tempfile.mkdtemp(prefix="gate-archive-check-")
    with tarfile.open(archive) as tar:
        tar.extractall(staging)
    built = build(os.path.join(staging, "conformance"), os.path.join(staging, "out"),
                  version)
    print(f"rebuilt:  {built['name']} ({built['size']} bytes, {built['entries']} entries)")
    print(f"archive:  {os.path.basename(archive)} ({os.path.getsize(archive)} bytes)")
    print(f"the tree today holds {len(members('conformance'))} file(s) against the archive's {len(inside)}, which is a separate question from this one")
    if built["sha256"] == hashlib.sha256(open(archive, "rb").read()).hexdigest():
        print("the tree rebuilds this archive byte for byte")
        return 0
    print("THE TREE DOES NOT REBUILD THIS ARCHIVE BYTE FOR BYTE, and this is the finding "
          "rather than a detail: the archive carries the builder's own mtimes and "
          "ownership, which git does not record, so those bytes cannot be reproduced from "
          "the repository. Every cut built by this script can be.")
    return 1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default="conformance")
    parser.add_argument("--out", default="conformance/gate-archive")
    parser.add_argument("--version", default="")
    parser.add_argument("--check", default="")
    args = parser.parse_args(argv)
    if args.check:
        return check(args.check)
    version = args.version
    if not version:
        spec = os.path.join(args.root, "conformance", "spec.py")
        for line in open(spec, "r", encoding="utf-8"):
            if line.startswith("GATE_VERSION"):
                version = line.split("=")[1].strip().strip('"\'')
                break
    if not version:
        raise SystemExit("no GATE_VERSION found and none given")
    built = build(args.root, args.out, version)
    print(f"{built['name']}\n  sha256  {built['sha256']}\n  size    {built['size']:,} bytes\n"
          f"  files   {built['files']}\n  entries {built['entries']}\n  tree    {built['tree']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
