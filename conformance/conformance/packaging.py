"""Build the shipped archive, and prove the archive is what it says it is.

Two defects this exists to prevent, both seen in the field: a stale __pycache__
inside the tarball makes an unpacked copy print an older version than the source
it shipped, and a report whose header names the wrong build cannot be used as
evidence of which build ran. So: no bytecode in the archive, and the archive is
unpacked into a clean directory and asked its version before it is accepted.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

SOURCE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# gate-archive is in here for the same reason __pycache__ is: an archive must be a
# function of the gate's content and nothing else. Before it was excluded, every cut
# swept the archives it superseded into itself, so 1.4.11 came out at 1,443,152 bytes
# against 1.4.10's 182,510 and the digest grew with history. A digest that grows with
# history cannot be compared across cuts, and comparing cuts is the only thing a digest
# is for.
# gate-archive, and the two older snapshots committed in the tree, are excluded for the
# same reason: they are archives of previous gates, and an archive that carries its own
# history makes the digest a function of what the gate superseded. verify() now refuses
# a cut that carries any archive inside it, so the next person who adds a snapshot
# directory finds out at cut time rather than by watching the digest grow.
SKIP_DIRS = {"__pycache__", ".pytest_cache", ".git", ".mypy_cache",
             "gate-archive", "gate-1.4.5", "gate-1.4.6"}
SKIP_SUFFIXES = (".pyc", ".pyo")


def source_version() -> str:
    with open(os.path.join(SOURCE, "conformance", "spec.py"), "r",
              encoding="utf-8") as handle:
        match = re.search(r'GATE_VERSION\s*=\s*"([^"]+)"', handle.read())
    if not match:
        raise SystemExit("GATE_VERSION not found in conformance/spec.py")
    return match.group(1)


def bytecode_in(root: str) -> list:
    found = []
    for base, dirs, files in os.walk(root):
        for name in dirs:
            if name in SKIP_DIRS and name == "__pycache__":
                found.append(os.path.relpath(os.path.join(base, name), root))
        for name in files:
            if name.endswith(SKIP_SUFFIXES):
                found.append(os.path.relpath(os.path.join(base, name), root))
    return found


def build(target: str) -> str:
    # a working tree is allowed to hold bytecode (running the tests writes it);
    # the archive is not, and verify() is what enforces that
    stale = bytecode_in(SOURCE)
    if stale:
        print(f"note: {len(stale)} bytecode paths in the working tree are excluded "
              f"from the archive")
    parent = os.path.dirname(SOURCE)
    name = os.path.basename(SOURCE)

    def keep(info: tarfile.TarInfo):
        parts = info.name.split("/")
        if any(part in SKIP_DIRS for part in parts):
            return None
        if info.name.endswith(SKIP_SUFFIXES):
            return None
        return info

    with tarfile.open(target, "w:gz") as archive:
        for entry in sorted(os.listdir(SOURCE)):
            archive.add(os.path.join(SOURCE, entry), arcname=f"{name}/{entry}",
                        filter=keep)
    return target


def verify(target: str) -> str:
    """No bytecode inside, and the unpacked copy prints the version it shipped."""
    with tarfile.open(target, "r:gz") as archive:
        names = archive.getnames()
        bad = [n for n in names if "__pycache__" in n or n.endswith(SKIP_SUFFIXES)]
        if bad:
            raise SystemExit("the archive carries bytecode: " + ", ".join(bad[:5]))
        # and no archives inside the archive: a nested archive makes the digest a
        # function of what this gate superseded rather than of what this gate is
        nested = [n for n in names
                  if n.endswith((".tar", ".tar.gz", ".tgz", ".zip", ".gz"))]
        if nested:
            raise SystemExit("the archive carries another archive: "
                             + ", ".join(nested[:5]))
        clean = tempfile.mkdtemp(prefix="gate-verify-")
        archive.extractall(clean)
    root = os.path.join(clean, os.path.basename(SOURCE))
    shipped = source_version()
    with open(os.path.join(root, "conformance", "spec.py"), "r",
              encoding="utf-8") as handle:
        match = re.search(r'GATE_VERSION\s*=\s*"([^"]+)"', handle.read())
    if not match or match.group(1) != shipped:
        raise SystemExit("the shipped spec.py does not carry the source version")
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    env.pop("PYTHONPATH", None)
    printed = subprocess.run([sys.executable, "-m", "conformance", "--version"],
                             cwd=root, capture_output=True, text=True, env=env)
    if printed.stdout.strip() != shipped:
        raise SystemExit(f"the unpacked archive prints {printed.stdout.strip()!r}, "
                         f"but shipped {shipped!r}")
    report = subprocess.run(
        [sys.executable, "-m", "conformance", "run",
         "--engine", os.path.join(root, "conformance", "fixtures", "reference") + ":ref",
         "--contract-versions", ",".join(__import__("conformance.spec",
                                                    fromlist=["x"]).SUPPORTED_CONTRACT_VERSIONS),
         "--implemented-version", __import__("conformance.spec",
                                             fromlist=["x"]).SUPPORTED_CONTRACT_VERSIONS[-1]],
        cwd=root, capture_output=True, text=True, env=env)
    header = (report.stdout or "").splitlines()[0] if report.stdout else ""
    if shipped not in header:
        raise SystemExit(f"the unpacked archive's report header is {header!r}, which "
                         f"does not name {shipped}")
    shutil.rmtree(clean, ignore_errors=True)
    return header


def digest(target: str) -> str:
    with open(target, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="conformance.packaging")
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    target = os.path.abspath(args.out)
    build(target)
    header = verify(target)
    print(f"archive: {target}")
    print(f"version: {source_version()}")
    print(f"sha256:  {digest(target)}")
    print(f"header from a clean unpack: {header}")
    return 0


if __name__ == "__main__":
    sys.exit(main())


# ONE DEFINITION OF A MACHINE PATH, AND IT LIVES IN THE TREE.
#
# The packer used to own this and the self-test grew a second version that disagreed with
# it, which is the same shape as the header sentence: two definitions of one property, one
# where a reader can see it and one where only the builder can. So the pattern and the
# shaping live here, the packer imports them, and there is nothing left to disagree.
import re as _re

ROOT_COMPONENTS = {"tmp", "home", "workspace", "Users", "var", "private", "build", "mnt"}

ABSOLUTE = _re.compile(r'(?<![\w./-])/(?:tmp|home|workspace|Users|var|private|build|mnt)'
                       r'/[^\s"\',;)\]}]+')


RANDOM_SUFFIX = _re.compile(r"[_-][a-z0-9_]{8}$")  # tempfile uses [a-z0-9_], not just [a-z0-9]


def shape_of(path: str) -> str:
    """A machine's path as a shape: components that name the machine are dropped.

    A tempfile directory also carries eight random characters, and they are as much a fact
    about the run as the temp root is: a record holding one cannot be regenerated, because
    the next run gets different characters. They are dropped from every component that keeps
    its name, which is what makes the shipped record reproducible rather than merely
    similar.
    """
    parts = [part for part in str(path).split("/") if part]
    if len(parts) > 1 and parts[0] in ROOT_COMPONENTS and parts[1].startswith("gate-fixtures"):
        return "<path>/gate-fixtures"
    rest = [part for part in parts if part not in ROOT_COMPONENTS]
    rest = [RANDOM_SUFFIX.sub("", part) for part in rest]
    return "<path>/" + "/".join(rest[-2:]) if rest else "<path>"


def shape_paths(text: str) -> str:
    """Every absolute machine path in a record becomes a shape."""
    return ABSOLUTE.sub(lambda m: shape_of(m.group(0)), text)
