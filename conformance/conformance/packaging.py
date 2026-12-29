"""Build the shipped archive, and prove the archive is what it says it is.

Two defects this exists to prevent, both seen in the field: a stale __pycache__
inside the tarball makes an unpacked copy print an older version than the source
it shipped, and a report whose header names the wrong build cannot be used as
evidence of which build ran. So: no bytecode in the archive, and the archive is
unpacked into a clean directory and asked its version before it is accepted.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

SOURCE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP_DIRS = {"__pycache__", ".pytest_cache", ".git", ".mypy_cache"}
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
        info.mtime = 0; info.uid = info.gid = 0
        info.uname = info.gname = ""
        info.mode = 0o755 if info.isdir() or info.mode & 0o111 else 0o644
        return info

    with open(target, "wb") as raw, gzip.GzipFile(
            filename="", mode="wb", fileobj=raw, mtime=0) as gz, \
            tarfile.open(fileobj=gz, mode="w",
                         format=tarfile.GNU_FORMAT) as archive:
        archive.add(SOURCE, arcname=name, recursive=False, filter=keep)
        for base_dir, dirs, files in os.walk(SOURCE):
            dirs.sort()
            for entry in sorted(dirs + files):
                full = os.path.join(base_dir, entry)
                rel = os.path.relpath(full, SOURCE).replace(os.sep, "/")
                archive.add(full, arcname=f"{name}/{rel}",
                            recursive=False, filter=keep)
    return target


def verify(target: str) -> str:
    """No bytecode inside, and the unpacked copy prints the version it shipped."""
    with tarfile.open(target, "r:gz") as archive:
        names = archive.getnames()
        bad = [n for n in names if "__pycache__" in n or n.endswith(SKIP_SUFFIXES)]
        if bad:
            raise SystemExit("the archive carries bytecode: " + ", ".join(bad[:5]))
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
