"""packages/ carries the cuts their builders signed, and each builder says so in its own line.

The defect this exists for: the engine-link job tested packages/formats-engine.tar.gz and
reported a formats failure. That archive was r48 at build 1.3.2+fde38766f0f2 while the signed
cut was nine revisions newer, so the red was true about the bytes and silent about the cut.

EXPECTED.json alone cannot catch that: it is one file that says what is in packages/, so a
stale archive passes a check against its own record. What closes it is a second statement per
engine, written by that engine's builder in the same commit that updates packages/, saying
which cut and digest were SIGNED. One file per engine rather than one shared file, because
three builders editing one file is a three-way merge on the thing we are trying to pin, and
the first conflicted merge produces a line nobody wrote.

The five predicates, each one a defect seen today:
  1. the archive EXPECTED.json names is present;
  2. its digest equals the digest packages/signed/<engine>.json records;
  3. the build inside the archive equals the build that file records;
  4. EXPECTED.json's cut is not OLDER than the signed cut, compared as cut numbers;
  5. a signature for a cut with no archive in packages/ is a failure, not a warning.

What it does not do: it does not check that the signature is genuine, and it does not state
what the tests found. It states what was signed, and it fails when the subject is older than
the signature - a stale copy fails as a stale copy instead of passing as a test of something
else.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import tarfile
import zipfile


def manifest_inside(path: str) -> dict:
    """The manifest a package carries, read from the archive rather than a directory.

    The ROOT manifest.json, and a candidate is only taken when it parses to an object.
    Both halves are a defect seen on 2026-12-28: the ocr archive carries
    corpus/manifest.json before the root one, that file is a LIST of 80 corpus entries,
    and the first version of this function returned it - so the job died with
    AttributeError: 'list' object has no attribute 'get' instead of saying anything about
    the cut. A package's manifest is the object at its root; a member that parses to
    anything else is a data file that happens to share the name.
    """
    name = os.path.basename(path)
    try:
        if name.endswith(".zip"):
            with zipfile.ZipFile(path) as archive:
                for member in archive.namelist():
                    if member.endswith("manifest.json") and member.count("/") <= 2:
                        try:
                            found = json.loads(archive.read(member).decode("utf-8"))
                        except ValueError:
                            continue
                        if isinstance(found, dict):
                            return found
        else:
            with tarfile.open(path) as archive:
                for member in archive.getmembers():
                    if member.isfile() and member.name.endswith("manifest.json") \
                            and member.name.count("/") <= 2:
                        handle = archive.extractfile(member)
                        if handle is None:
                            continue
                        try:
                            found = json.loads(handle.read().decode("utf-8"))
                        except ValueError:
                            continue
                        if isinstance(found, dict):
                            return found
    except (OSError, ValueError, tarfile.TarError, zipfile.BadZipFile) as exc:
        return {"_error": f"{type(exc).__name__}: {exc}"}
    return {"_error": "no member of the archive is a manifest.json object"}


def cut_number(text) -> int:
    """r48 -> 48. A cut is compared as a number, never by a file's mtime."""
    match = re.search(r"(\d+)", str(text or ""))
    return int(match.group(1)) if match else -1


def read_json(path: str):
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle), ""
    except (OSError, ValueError) as exc:
        return None, f"{type(exc).__name__}: {exc}"


def main(argv) -> int:
    root = argv[1] if len(argv) > 1 else "packages"
    expected_path = os.path.join(root, "EXPECTED.json")
    expected, problem = read_json(expected_path)
    if expected is None:
        print(f"{expected_path} could not be read ({problem}), so nothing here says which "
              f"bytes the checks judge")
        return 2
    engines = expected.get("engines") or {}
    if not engines:
        print(f"{expected_path} names no engine")
        return 2
    signed_dir = os.path.join(root, "signed")
    problems, summary = [], []
    for engine, entry in sorted(engines.items()):
        archive_path = os.path.join(root, entry.get("file", ""))
        if not os.path.isfile(archive_path):
            problems.append(f"{engine}: {expected_path} names {entry.get('file')!r} and it is "
                            f"not in {root}/")
            continue
        digest = hashlib.sha256(open(archive_path, "rb").read()).hexdigest()
        if digest != str(entry.get("sha256") or "").lower():
            problems.append(f"{engine}: {entry['file']} hashes to {digest} and "
                            f"{expected_path} names {entry.get('sha256')} for "
                            f"{entry.get('cut')}")
            continue
        inside = manifest_inside(archive_path)
        if not isinstance(inside, dict):
            inside = {"_error": f"the manifest inside read as {type(inside).__name__}"}
        if inside.get("_error"):
            problems.append(f"{engine}: {entry['file']} could not be read: {inside['_error']}")
            continue
        build = str(inside.get("build") or "")
        if build and build != str(entry.get("build") or ""):
            problems.append(f"{engine}: {entry['file']} carries build {build} and "
                            f"{expected_path} names {entry.get('build')} for "
                            f"{entry.get('cut')}")
            continue
        signed_path = os.path.join(signed_dir, f"{engine}.json")
        signed, problem = read_json(signed_path)
        if signed is None:
            problems.append(f"{engine}: there is no signed line at {signed_path} ({problem}), "
                            f"so nothing states which cut {entry['file']} is the signature "
                            f"for; {expected_path} names {entry.get('cut')}")
            continue
        signed_cut = signed.get("cut")
        signed_digest = str(signed.get("sha256") or "").lower()
        signed_build = str(signed.get("build") or "")
        if signed_digest and signed_digest != digest:
            problems.append(f"{engine}: {entry['file']} hashes to {digest} and "
                            f"{signed_path} records the signed digest {signed_digest} for "
                            f"{signed_cut}")
        if signed_build and signed_build != build:
            problems.append(f"{engine}: {entry['file']} carries build {build} and "
                            f"{signed_path} records {signed_build} for {signed_cut}")
        if cut_number(entry.get("cut")) < cut_number(signed_cut):
            problems.append(f"{engine}: {expected_path} names {entry.get('cut')} and the "
                            f"signature is for {signed_cut}: the subject in {root}/ is OLDER "
                            f"than the cut that was signed, so a job testing it reports on "
                            f"bytes nobody is releasing")
        if not signed.get("signature_recorded_at"):
            problems.append(f"{engine}: {signed_path} does not say where the signature is "
                            f"recorded; a durable locator is what makes the line checkable "
                            f"by someone who is not in this conversation")
        summary.append(f"{engine} {entry.get('cut')} sha256 {digest[:12]} build "
                       f"{build or '(not declared)'}")
    # predicate 5: a signature with no archive to match it
    if os.path.isdir(signed_dir):
        for name in sorted(os.listdir(signed_dir)):
            if not name.endswith(".json"):
                continue
            engine = name[:-5]
            if engine not in engines:
                problems.append(f"{signed_dir}/{name} signs a cut for {engine!r} and "
                                f"{expected_path} has no archive for it")
    else:
        problems.append(f"there is no {signed_dir}/ directory, so no builder has recorded "
                        f"which cut their archive is the signature for")
    for line in summary:
        print(line)
    if problems:
        print("")
        print("PACKAGES/ IS NOT THE CUTS THEIR BUILDERS SIGNED, and this is the finding rather "
              "than a detail: a job that tests one of these archives reports on bytes nobody "
              "is releasing. Each line below names the file, the digest it has and the digest "
              "the record names.")
        for problem in problems:
            print(f"  {problem}")
        return 1
    print("")
    print(f"every file in {root}/ is the cut its builder signed: " + ", ".join(
        f"{engine} {entry.get('cut')}" for engine, entry in sorted(engines.items())))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
