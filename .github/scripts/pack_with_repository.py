"""Pack the layer and record the repository the packer was told about.

The package's own packer reads the repository from the checkout's origin remote.
A checkout with no remote therefore produces an archive whose PROVENANCE says
repository null, which is true of the checkout and misleading about the commit:
the commit may well be pushed. This wraps that packer, packs as --local-only,
and then records the repository as declared rather than discovered, so the
record says what it is.

    python .github/scripts/pack_with_repository.py \
        --package-dir engine-link \
        --repository git@github.com:owner/repo.git \
        --out /downloads/layer.tar.gz

Nothing in the package's own files is changed except PROVENANCE.json and the
INVENTORY.sha256 line that names it.

THIS WRAPPER IS NOT TRANSPARENT: it rewrites PROVENANCE.json and regenerates
INVENTORY.sha256 after the package's packer has run, so the archive it produces
is not byte-identical to what that packer alone would produce from the same
tree. It is a bridge until the packer itself takes a declared repository; when
it does, delete this rather than keep two ways to pack one tree.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile


def digest(path: str) -> str:
    hasher = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            hasher.update(block)
    return hasher.hexdigest()


def inventory(root: str, listed: list) -> str:
    rows = []
    for name in listed:
        path = os.path.join(root, name)
        rows.append(f"{digest(path)}  {name}")
    return "\n".join(rows) + "\n"


def main(argv) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--package-dir", required=True)
    parser.add_argument("--repository", required=True,
                        help="the repository this commit is pushed to, as the packer is told it")
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv[1:])

    package = os.path.abspath(args.package_dir)
    work = tempfile.mkdtemp(prefix="pack-with-repository-")
    # The package's packer refuses an archive name that does not carry the
    # version the source declares, so the temporary name carries it too.
    version = None
    manifest = os.path.join(package, "manifest.json")
    if os.path.isfile(manifest):
        with open(manifest, encoding="utf-8") as handle:
            version = json.load(handle).get("version")
    if not version:
        for name in os.listdir(os.path.join(package, "engine_link")):
            if name == "__init__.py":
                with open(os.path.join(package, "engine_link", name), encoding="utf-8") as handle:
                    for line in handle:
                        if "__version__" in line and "=" in line:
                            version = line.split("=", 1)[1].strip().strip('"\'')
    if not version:
        print("cannot tell the package version, and the packer needs it in the file name")
        return 2
    inner = os.path.join(work, f"{os.path.basename(package)}-{version}.tar.gz")
    try:
        subprocess.run(
            [sys.executable, os.path.join(package, "tools", "pack.py"),
             "--out", inner, "--local-only"],
            cwd=package, check=True)
        with tarfile.open(inner, "r:gz") as archive:
            archive.extractall(work, filter="data")
        root = os.path.join(work, os.path.basename(package))
        provenance_path = os.path.join(root, "PROVENANCE.json")
        with open(provenance_path, encoding="utf-8") as handle:
            provenance = json.load(handle)
        git = provenance.setdefault("git", {})
        git["repository"] = args.repository
        git["repository_declared"] = args.repository
        git["repository_source"] = "supplied at pack time, not read from the checkout"
        git["repository_note"] = (
            "the checkout this was packed from has no origin remote; this "
            "repository was supplied by the operator at pack time")
        with open(provenance_path, "w", encoding="utf-8") as handle:
            json.dump(provenance, handle, indent=2, sort_keys=True)
            handle.write("\n")

        inventory_path = os.path.join(root, "INVENTORY.sha256")
        with open(inventory_path, encoding="utf-8") as handle:
            header = []
            listed = []
            for row in handle:
                if not row.strip():
                    continue
                if row.lstrip().startswith("#") or "  " not in row:
                    header.append(row.rstrip("\n"))
                    continue
                listed.append(row.split("  ", 1)[1].strip())
        if "PROVENANCE.json" not in listed:
            listed.append("PROVENANCE.json")
        with open(inventory_path, "w", encoding="utf-8") as handle:
            for row in header:
                handle.write(row + "\n")
            handle.write(inventory(root, listed))

        out = os.path.abspath(args.out)
        with tarfile.open(out, "w:gz") as archive:
            archive.add(root, arcname=os.path.basename(package))
    finally:
        shutil.rmtree(work, ignore_errors=True)

    print(f"packed {out}")
    print(f"  repository {args.repository} (supplied at pack time, not read from the checkout)")
    print(f"  sha256     {digest(out)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
