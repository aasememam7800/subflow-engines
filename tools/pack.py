"""Pack the package with provenance and an inventory, and refuse to lie about it.

    python tools/pack.py --out /downloads/engine-link-1.3.13.tar.gz

The archive carries two files that describe it from inside, so they travel with
the bytes rather than beside them:

    PROVENANCE.json   the commit, the branch, the date, and the version
                      constants read out of the source at pack time
    INVENTORY.sha256  one line per shipped file, sorted, in the format
                      `sha256sum -c` reads

A reviewer's whole step is then: extract, `sha256sum -c INVENTORY.sha256`.

Three things stop a pack rather than being recorded and shrugged at:

  * the working tree is not clean, because an archive is what gets signed and a
    signed archive should come from a commit rather than from whatever happened
    to be on disk;
  * the archive's name does not carry the version the source declares;
  * `IMPLEMENTED_CONTRACT_VERSION` disagrees with the effective contract version
    stated in CONTRACT.md.

A fourth thing stops a delivery pack: a checkout with no `origin` remote. A
commit nobody else can fetch is not provenance, it is a guarantee pointing at
nothing. There are two honest ways past it and one dishonest one:

  * `--repository URL` records the URL the operator asserts the commit lives at,
    and says in its own field that it was supplied at pack time rather than read
    from the checkout. A human assertion is a weaker claim than a fact the packer
    discovered, and the record has to show which one a reader is getting;
  * `--local-only` packs anyway, with `repository: null`, a note that the commit
    exists only on this machine, and a line in the archive's own README saying it
    is not a release.

Anything else refuses, because a silent fallback is the dishonest one.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

if str(pathlib.Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from mutation_marker import (refusal as lock_refusal,  # noqa: E402
                             release_lock as release_run_lock,
                             restore as restore_interrupted_mutations,
                             take_lock as take_run_lock)

ROOT = pathlib.Path(__file__).resolve().parent.parent
PACKAGE = "engine-link"
SKIP_DIRS = {"__pycache__", ".pytest_cache", ".git"}
# The files an engine writes into its state directory. All three in one directory
# is run state and never package content: it is what a run leaves behind when its
# state root pointed inside the checkout, and the one class of junk this packer
# would otherwise ship happily.
STATE_FILES = ("capability.json", "audit.json", "measurements.json")
SKIP_SUFFIXES = {".pyc", ".pyo"}


def resolve_interrupted_mutations() -> None:
    """Undo a killed mutation run, or refuse to pack until someone looks.

    A committed mutation is a clean tree, so the dirty-tree refusal below cannot see it, and
    the packer would trust bytes a harness wrote by accident. This runs before anything
    reads the tree: what the marker can resolve is resolved and named, and what it cannot (a
    file that changed since the mutation was written) stops the pack rather than being
    guessed at.
    """

    restored, left_alone = restore_interrupted_mutations()
    for path in restored:
        print(f"restored {path}, left changed by an interrupted mutation run")
    if left_alone:
        named = "; ".join(f"{path}: {why}" for path, why in left_alone)
        fail(f"an interrupted mutation run left files changed and this cannot be undone "
             f"automatically: {named}. Look at each one - `git diff` says what it holds - "
             f"and put the tree back; the marker is kept, so this refuses again until the "
             f"files match their originals.")


def fail(message: str) -> None:
    print(f"pack refuses: {message}", file=sys.stderr)
    raise SystemExit(2)


def git_or_none(*args: str):
    result = subprocess.run(["git", "-C", str(ROOT), *args],
                            capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else None


def git(*args: str) -> str:
    result = subprocess.run(["git", "-C", str(ROOT), *args],
                            capture_output=True, text=True)
    if result.returncode != 0:
        fail(f"git {' '.join(args)}: {result.stderr.strip()}")
    return result.stdout.strip()


def version_constants() -> tuple:
    """Read the numbers out of the source rather than repeating them here."""

    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    import engine_link
    from engine_link import contract

    return (engine_link.__version__, contract.IMPLEMENTED_CONTRACT_VERSION,
            tuple(contract.SUPPORTED_CONTRACT_VERSIONS))


def effective_contract_version() -> str:
    text = (ROOT / "CONTRACT.md").read_text(encoding="utf-8")
    found = re.search(r"^Effective contract version: `([^`]+)`", text, re.M)
    if not found:
        fail("CONTRACT.md has no 'Effective contract version: `x.y`' line to check")
    return found.group(1)


def shipped_files() -> list:
    files = []
    for path in sorted(ROOT.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(ROOT)
        if any(part in SKIP_DIRS for part in relative.parts):
            continue
        if path.suffix in SKIP_SUFFIXES:
            continue
        files.append(relative)
    return files


def state_directories(root: pathlib.Path) -> list:
    """Directories in this tree that hold an engine's whole state trio."""

    found = []
    for path in sorted(root.rglob("*")):
        if not path.is_dir() or any(part in SKIP_DIRS for part in path.parts):
            continue
        names = {child.name for child in path.iterdir() if child.is_file()}
        if all(name in names for name in STATE_FILES):
            found.append(path)
    return found


def digest(path: pathlib.Path) -> str:
    hasher = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            hasher.update(block)
    return hasher.hexdigest()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, help="where the archive goes")
    parser.add_argument("--repository", default=None,
                        help="the URL this commit can be fetched from, when the "
                             "checkout has no origin remote. Recorded as supplied "
                             "at pack time, not as read from the checkout.")
    parser.add_argument("--local-only", action="store_true",
                        help="pack from a checkout with no origin remote, and say so "
                             "in the archive")
    args = parser.parse_args(argv)
    if not take_run_lock():
        fail(f"{lock_refusal()}, so this tree can be changing under the packer: a run "
             f"that is mid-entry has a file mutated on disk, and a copy taken now can "
             f"carry bytes that are in no commit while PROVENANCE says the tree was "
             f"clean. Pack again when the lock is free.")
    try:
        return pack(args)
    finally:
        release_run_lock()


def pack(args) -> int:
    resolve_interrupted_mutations()
    out = pathlib.Path(args.out).expanduser().resolve()

    version, implemented, supported = version_constants()
    declared = effective_contract_version()
    if implemented != declared:
        fail(f"IMPLEMENTED_CONTRACT_VERSION is {implemented!r} and CONTRACT.md "
             f"declares {declared!r}")
    if version not in out.name:
        fail(f"the archive name {out.name!r} does not carry the version the source "
             f"declares ({version})")

    strays = state_directories(ROOT)
    if strays:
        listing = "\n  ".join(str(path.relative_to(ROOT)) for path in strays[:10])
        fail("this tree contains engine state, which is run output and not package "
             f"content:\n  {listing}\nDelete it, and point --state somewhere outside "
             "the checkout next time.")

    commit = git("rev-parse", "HEAD")
    dirty = git("status", "--porcelain")
    if dirty:
        listing = "\n  ".join(dirty.splitlines()[:10])
        fail("the working tree is not clean, and an archive that names a commit "
             "while carrying uncommitted bytes reads as a guarantee it cannot keep:"
             f"\n  {listing}")
    branch = git("rev-parse", "--abbrev-ref", "HEAD")
    commit_date = git("log", "-1", "--format=%cI")
    label = git("describe", "--tags", "--always")
    origin = git_or_none("remote", "get-url", "origin")
    repository = origin
    if origin is not None:
        repository_source = "origin"
        repository_note = None
    elif args.repository:
        repository = args.repository
        repository_source = "supplied at pack time"
        repository_note = ("the checkout has no origin remote; the operator supplied "
                           "this URL at pack time, so it is an assertion rather than "
                           "something the packer read")
    elif args.local_only:
        repository = None
        repository_source = "none"
        repository_note = ("no origin remote: this commit exists only on the machine "
                           "that packed this archive, and a reviewer cannot fetch it")
    else:
        fail("this checkout has no origin remote, so PROVENANCE.json could only name "
             "a commit that exists on this machine. Pass --repository URL if you know "
             "where it lives, or --local-only if that is what you mean, and the "
             "archive will say so in its README.")
    packed_at = subprocess.run(["date", "-u", "+%Y-%m-%dT%H:%M:%SZ"],
                               capture_output=True, text=True).stdout.strip()

    with tempfile.TemporaryDirectory(prefix="pack-") as staging_text:
        staging = pathlib.Path(staging_text)
        root = staging / PACKAGE
        for relative in shipped_files():
            target = root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / relative, target)

        provenance = {
            "package": PACKAGE,
            "version": version,
            "contract": {"implemented": implemented, "supported": list(supported),
                         "declared_in": "CONTRACT.md"},
            "git": {"commit": commit, "label": label, "branch": branch,
                    "commit_date": commit_date, "dirty": False,
                    # Where the commit lives, the same URL as a declared claim, and
                    # where that claim came from: a reader has to be able to tell a
                    # fact the packer read from an assertion an operator made.
                    "repository": repository,
                    "repository_declared": repository,
                    "repository_source": repository_source,
                    "repository_note": repository_note},
            "packed_at": packed_at,
            "packer": "tools/pack.py",
            "python": sys.version.split()[0],
        }
        if repository is None:
            readme = root / "README.md"
            notice = (
                "\n> **Built from a local checkout.** This archive was packed from a\n"
                "> working copy with no origin remote, so the commit named in\n"
                "> PROVENANCE.json exists only on the machine that built it. It is not\n"
                "> fetchable, and it should not be treated as a release.\n")
            readme.write_text(readme.read_text(encoding="utf-8") + notice,
                              encoding="utf-8")

        (root / "PROVENANCE.json").write_text(
            json.dumps(provenance, indent=2, sort_keys=True) + "\n", encoding="utf-8")

        # Paths are relative to the package root, so the check runs from inside
        # the extracted directory: extract, cd engine-link, then
        # `sha256sum -c INVENTORY.sha256`.
        lines = ["# paths are relative to the package root: cd engine-link first"]
        for path in sorted(root.rglob("*")):
            if not path.is_file() or path.name == "INVENTORY.sha256":
                continue
            relative = path.relative_to(root).as_posix()
            lines.append(f"{digest(path)}  {relative}")
        (root / "INVENTORY.sha256").write_text("\n".join(lines) + "\n",
                                               encoding="utf-8")

        out.parent.mkdir(parents=True, exist_ok=True)
        with tarfile.open(out, "w:gz") as archive:
            archive.add(root, arcname=PACKAGE)

    print(f"packed {out}")
    print(f"  version    {version}  (contract {implemented}, reads {', '.join(supported)})")
    print(f"  commit     {commit}  ({branch}, {commit_date}, label {label})")
    print(f"  repository {repository or 'none: packed --local-only'}"
          f"  ({repository_source})")
    print(f"  files      {len(lines)}")
    print(f"  sha256     {digest(out)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
