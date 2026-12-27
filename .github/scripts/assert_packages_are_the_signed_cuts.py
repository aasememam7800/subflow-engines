"""Each file in packages/ is the cut its own record names, and says so in one place.

The defect this exists for: the engine-link job tested packages/formats-engine.tar.gz and
reported a formats failure. That archive was r48 - manifest build 1.3.2+fde38766f0f2, and
packages/EXPECTED.json said "cut r48" in its own words - while the signed cut was nine
revisions newer. So the red was true about the bytes and silent about the cut, which is the
same shape as a Windows job testing whatever main carried: a test reporting on a tree nobody
is releasing.

A rule with no check is a note. This is the check: every file packages/ names must hash to
the digest the record names, and the build inside the archive must be the build the record
names. A stale copy then fails as a stale copy rather than passing as a test of something
else. It runs offline against the tree it was checked out from, because an offline job that
tests an archive shipped in the tree is reproducible and one that fetches at test time tests
the network as well.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tarfile
import zipfile


def manifest_inside(path: str) -> dict:
    """The manifest a package carries, read from the archive rather than from a directory."""
    name = os.path.basename(path)
    try:
        if name.endswith(".zip"):
            with zipfile.ZipFile(path) as archive:
                for member in archive.namelist():
                    if member.endswith("manifest.json") and member.count("/") <= 2:
                        return json.loads(archive.read(member).decode("utf-8"))
        else:
            with tarfile.open(path) as archive:
                for member in archive.getmembers():
                    if member.isfile() and member.name.endswith("manifest.json") \
                            and member.name.count("/") <= 2:
                        handle = archive.extractfile(member)
                        if handle is not None:
                            return json.loads(handle.read().decode("utf-8"))
    except (OSError, ValueError, tarfile.TarError, zipfile.BadZipFile) as exc:
        return {"_error": f"{type(exc).__name__}: {exc}"}
    return {}


def main(argv) -> int:
    root = argv[1] if len(argv) > 1 else "packages"
    record_path = os.path.join(root, "EXPECTED.json")
    with open(record_path, encoding="utf-8") as handle:
        record = json.load(handle)
    engines = record.get("engines") or {}
    if not engines:
        print(f"{record_path} names no engine, so nothing here says which bytes the checks judge")
        return 2
    problems, stale = [], []
    for engine, entry in sorted(engines.items()):
        path = os.path.join(root, entry.get("file", ""))
        if not os.path.isfile(path):
            problems.append(f"{engine}: {record_path} names {entry.get('file')!r} and it is "
                            f"not in {root}/")
            continue
        digest = hashlib.sha256(open(path, "rb").read()).hexdigest()
        named = str(entry.get("sha256") or "").lower()
        cut = entry.get("cut") or "a cut it does not name"
        if digest != named:
            problems.append(f"{engine}: {entry['file']} hashes to {digest} and {record_path} "
                            f"names {named} for {cut}")
            continue
        inside = manifest_inside(path)
        if inside.get("_error"):
            problems.append(f"{engine}: {entry['file']} could not be read: {inside['_error']}")
            continue
        build = str(inside.get("build") or "")
        if build and build != str(entry.get("build") or ""):
            problems.append(f"{engine}: the archive is {entry['file']} and carries build "
                            f"{build}, while {record_path} names {entry.get('build')} for {cut}")
            continue
        print(f"{engine}: {entry['file']} is {cut}, sha256 {digest[:12]}, build "
              f"{build or '(not declared)'}")
        if str(entry.get("status") or "").startswith("signed") and cut:
            stale.append((engine, cut))
    if problems:
        print("")
        print("PACKAGES/ IS NOT THE CUTS ITS OWN RECORD NAMES, and this is the finding rather "
              "than a detail: a job that tests one of these archives reports on bytes nobody "
              "is releasing, which is how a Windows red about r48 was read as a red about the "
              "signed cut.")
        for problem in problems:
            print(f"  {problem}")
        return 1
    print("")
    print(f"every file in {root}/ is the cut {record_path} names: "
          + ", ".join(f"{engine} {cut}" for engine, cut in stale))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
