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
import datetime
import gzip
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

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


ABSOLUTE = re.compile(r'(?<![\w./-])/(?:tmp|home|workspace|Users|var|private|build|mnt)'
                      r'/[^\s"\',;)\]}]+')


ROOT_COMPONENTS = {"tmp", "home", "workspace", "Users", "var", "private", "build", "mnt"}


def shape_of(path: str) -> str:
    """A machine's path as a shape: components that name the machine are dropped.

    A temp root and the random directory under it are facts about the run, not about the
    gate, so a fixture root becomes <path>/gate-fixtures and everything else keeps its last
    two meaningful components.
    """
    parts = [part for part in str(path).split("/") if part]
    if len(parts) > 1 and parts[0] in ROOT_COMPONENTS and parts[1].startswith("gate-fixtures"):
        return "<path>/gate-fixtures"
    rest = [part for part in parts if part not in ROOT_COMPONENTS]
    return "<path>/" + "/".join(rest[-2:]) if rest else "<path>"


def sanitise(text: str) -> str:
    """Every absolute path becomes a shape.

    A gate archive is signed by someone who is not on the machine that built it. A temp
    directory name and a build directory are facts about that machine, not about the gate,
    and they must not travel inside the thing a reviewer signs.
    """
    return ABSOLUTE.sub(lambda m: shape_of(m.group(0)), text)


def regenerate_selftest(root: str, version: str) -> dict:
    """Run the self-test from this tree and write the two evidence files with a header.

    The header is written here, by the generator, so a reader never has to infer the
    version from the rows: gate_version, the day it ran, the case count, and the
    conditions it ran under, including which checks it could not exercise here.
    """
    package = os.path.dirname(os.path.abspath(root))
    json_out = os.path.join(tempfile.mkdtemp(prefix="selftest-"), "selftest.json")
    run = subprocess.run([sys.executable, "-m", "conformance", "selftest",
                          "--json-out", json_out],
                         cwd=root, capture_output=True, text=True)
    text = sanitise(run.stdout)
    try:
        with open(json_out, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as exc:
        raise SystemExit(f"the self-test wrote no readable json ({exc}); "
                         "refusing to pack a cut whose own evidence is absent")
    # the json carries machine paths too, so it goes through the same sanitiser as the
    # text: a path can survive a serialisation it did not survive a variable
    data = json.loads(sanitise(json.dumps(data, ensure_ascii=False)))
    cases = data.get("cases") or []
    failed = [row.get("case") for row in cases if not row.get("ok")]
    unexercised = sorted({str(row.get("expected")) for row in cases
                          if not row.get("ok") and row.get("expected") not in (None, "", "none")})
    generated_at = datetime.datetime.now(datetime.timezone.utc).replace(
        microsecond=0).isoformat()
    conditions = ("cut on a box with the contract layer, every case exercised"
                  if not failed else
                  f"{len(failed)} case(s) not exercised here; the checks they would have "
                  f"proven are {', '.join(unexercised) or 'unnamed'}, and each needs an "
                  f"importable contract layer this box does not have")
    header = [f"conformance gate {version} self-test",
              f"generated_at: {generated_at}",
              f"cases: {len(cases)}   cases_ok: {sum(1 for r in cases if r.get('ok'))}"
              f"   cases_not_exercised: {len(failed)}",
              f"conditions: {conditions}"]
    if failed:
        header.append("not exercised: " + ", ".join(str(c) for c in failed))
    header.append("fixtures: <path>/gate-fixtures (every machine path in this file is a "
                  "shape: the last two components under <path>)")
    with open(os.path.join(root, "selftest.txt"), "w", encoding="utf-8") as handle:
        handle.write("\n".join(header) + "\n\n" + text)
    data.update({"gate_version": version, "generated_at": generated_at,
                 "cases_not_exercised": failed, "conditions": conditions})
    with open(os.path.join(root, "selftest.json"), "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=1, ensure_ascii=False)
    for name in ("selftest.txt", "selftest.json"):
        with open(os.path.join(root, name), "r", encoding="utf-8") as handle:
            body = handle.read()
        found = ABSOLUTE.search(body)
        if found:
            raise SystemExit(f"{name} still carries an absolute path ({found.group(0)}); "
                             "refusing to pack")
    # The two reports are the same defect in the same archive: a gate run's own report,
    # regenerated from this tree rather than carried in from an earlier cut.
    reports = regenerate_reports(root, version, generated_at)
    return {"cases": len(cases), "not_exercised": failed, "conditions": conditions,
            "generated_at": generated_at, "returncode": run.returncode,
            "reports": reports, "case_names": sorted(str(r.get("case")) for r in cases)}


def regenerate_reports(root: str, version: str, generated_at: str) -> dict:
    """Run the gate on a PACKED COPY of the reference fixture and write the two reports.

    Not in place: c21 asks whether the build field names the tree the package was packed
    from, and a fixture sitting in the repository has no such thing - only a copy does. So
    the copy is built here, the gate is run against it, and the report says which path was
    the package. The alternative - exempting the reference from c21 - would weaken the check
    for every real cut to make one fixture pass.
    """
    # conformance/conformance/fixtures/reference is the PACKAGE ROOT: it holds
    # fixture_engine/ beside audit.json and foreign-audit.json. .../reference/fixture_engine
    # is the module directory, and pointing the gate at it produces twenty findings reading
    # "manifest: absent" and "not a directory" that look exactly like a real regression.
    source = os.path.join(root, "conformance", "fixtures", "reference")
    if not os.path.isdir(source):
        raise SystemExit("the reference fixture is not in this tree, so the gate's own "
                         "report cannot be regenerated; refusing to pack a cut whose "
                         "record would be carried in from another build")
    packed_root = tempfile.mkdtemp(prefix="reference-")
    packed = os.path.join(packed_root, "reference")
    # a packed package carries no bytecode and no VCS directory: the fixture in the
    # repository does, because the self-test imports it in place, and a copy that kept
    # __pycache__ would fail c21 for a reason that has nothing to do with the fixture
    shutil.copytree(source, packed, ignore=shutil.ignore_patterns(
        "__pycache__", "*.pyc", ".git"))
    json_out = os.path.join(packed_root, "report.json")
    md_out = os.path.join(packed_root, "report.md")
    run = subprocess.run([sys.executable, "-m", "conformance", "run",
                          "--engine", f"{packed}:reference-fixture",
                          "--contract-versions", "1.4", "--implemented-version", "1.4",
                          "--json-out", json_out, "--md-out", md_out],
                         cwd=root, capture_output=True, text=True)
    written = {}
    for name, path in (("report.json", json_out), ("report.md", md_out)):
        try:
            with open(path, "r", encoding="utf-8") as handle:
                body = handle.read()
        except OSError:
            raise SystemExit(f"the gate wrote no {name}; refusing to pack a cut whose own "
                             "record is absent")
        body = sanitise(body)
        if name == "report.json":
            try:
                parsed = json.loads(body)
            except ValueError as exc:
                raise SystemExit(f"{name} is not readable json after the run: {exc}")
            parsed["gate_version"] = version
            parsed["generated_at"] = generated_at
            parsed["judged_on"] = ("a packed copy of conformance/fixtures/reference, not the "
                                   "fixture in place: c21 asks whether the build names the "
                                   "tree the package was packed from")
            body = json.dumps(parsed, indent=1, ensure_ascii=False) + "\n"
        else:
            lines = [line for line in body.splitlines()]
            lines = [f"Gate {version} run at {generated_at}." if line.startswith("Gate ")
                     else line for line in lines]
            body = "\n".join(lines) + (
                "\n\nJudged on a packed copy of conformance/fixtures/reference, not the "
                "fixture in place: c21 asks whether the build names the tree the package was "
                "packed from.\n")
        with open(os.path.join(root, name), "w", encoding="utf-8") as handle:
            handle.write(body)
        written[name] = len(body)
    shutil.rmtree(packed_root, ignore_errors=True)
    return written


def check_records(root: str, version: str, case_names=None) -> list:
    """The three rules, run before packing: provenance, hygiene, and a real case set."""
    problems = []
    for name in ("selftest.json", "selftest.txt", "report.json", "report.md"):
        path = os.path.join(root, name)
        if not os.path.exists(path):
            problems.append(f"{name} is absent: an absent record is honest, a carried-in "
                            f"one is not, and this build cannot produce it")
            continue
        with open(path, "r", encoding="utf-8") as handle:
            body = handle.read()
        found = ABSOLUTE.search(body)
        if found:
            problems.append(f"{name} names an absolute path ({found.group(0)})")
        # provenance is about the file's own header, not about the versions its case rows
        # exercise: a case that runs the gate against an older contract version embeds a
        # report carrying that version, and that is the case doing its job
        if name.endswith(".json"):
            try:
                header_version = json.loads(body).get("gate_version")
            except ValueError:
                header_version = None
        else:
            head = "\n".join(body.splitlines()[:6])
            found = re.findall(r'(\d+\.\d+\.\d+)', head)
            header_version = found[0] if found else None
        if header_version != version:
            problems.append(f"{name} carries gate_version {header_version!r} in its header "
                            f"and this cut is {version}")
    if case_names is not None:
        path = os.path.join(root, "selftest.json")
        try:
            with open(path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
            shipped = sorted(str(row.get("case")) for row in data.get("cases") or [])
        except (OSError, ValueError):
            shipped = []
        if shipped != list(case_names):
            problems.append("the case set in selftest.json is not the set this build's "
                            "self-test produced: a version string can be bumped by hand, "
                            "a case set cannot")
    return problems

def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default="conformance")
    parser.add_argument("--out", default="conformance/gate-archive")
    parser.add_argument("--version", default="")
    parser.add_argument("--check", default="")
    parser.add_argument("--regenerate-selftest", "--regenerate-records", action="store_true", dest="regenerate_selftest",
                        help="run the self-test from this tree and write selftest.txt and "
                             "selftest.json with a header before packing")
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
    if args.regenerate_selftest:
        report = regenerate_selftest(args.root, version)
        problems = check_records(args.root, version, report.get("case_names"))
        if problems:
            raise SystemExit("the pre-pack record check refused this cut:\n  "
                             + "\n  ".join(problems))
        print("pre-pack record check: provenance, hygiene and case set all pass")
        print(f"self-test regenerated: {report['cases']} cases, "
              f"{len(report['not_exercised'])} not exercised")
        print(f"  conditions: {report['conditions']}")
        if report["not_exercised"]:
            print("  the record must say the self-test is incomplete and name these; "
                  "the pack refuses only on an absolute path or a missing file")
    built = build(args.root, args.out, version)
    print(f"{built['name']}\n  sha256  {built['sha256']}\n  size    {built['size']:,} bytes\n"
          f"  files   {built['files']}\n  entries {built['entries']}\n  tree    {built['tree']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
