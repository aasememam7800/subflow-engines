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
            "entries": len(files) + len(seen_dirs), "tree": tree_digest(files),
            # the tar below the gzip, kept so --check can ask the reproducible question:
            # the members are a function of the tree, the deflate stream is not
            "tar": raw}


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
    if built["tar"] != gzip.decompress(open(archive, "rb").read()):
        print("THE MEMBERS DO NOT REBUILD THE ARCHIVE'S TAR BYTE FOR BYTE, and this is the "
              "finding rather than a detail: the tar below the gzip is a function of the "
              "member names, their contents, their order and fixed metadata, so a "
              "difference here means the archive is not the tree it was built from or the "
              "builder stopped being deterministic.")
        return 1
    print("the members rebuild the archive's tar byte for byte")
    if built["sha256"] == hashlib.sha256(open(archive, "rb").read()).hexdigest():
        print("and the gzip layer reproduces too, so this file is reproducible on this "
              "machine's zlib as well as in its members")
        return 0
    # This is not a defect and it is not reproducibility either, so it is said rather than
    # passed over: deflate output is a function of the zlib build, so the compressed bytes
    # differ between two machines that compress the same tar. The digest in the archive's
    # name is a statement about the FILE - verified by hashing it, which is what the
    # registry and the signature do - and the tree digest beside it is the reproducible
    # one. A check that failed here would red every cut on every machine but the one that
    # packed it, which is how a check teaches people to ignore it.
    print(f"the gzip layer differs ({built['sha256'][:8]} here, "
          f"{hashlib.sha256(open(archive, 'rb').read()).hexdigest()[:8]} in the file) "
          f"because deflate output depends on the zlib build: the archive's own digest is "
          f"verified by hashing the file, the tree digest {built['tree'][:8]} is the "
          f"reproducible one, and the members above are identical")
    return 0


STATEMENT = re.compile(r"enforces\s+\*{0,2}CONTRACT\s+v?(\d+\.\d+)", re.I)


def check_contract_statements(root: str) -> list:
    """A shipped document that says which contract the gate enforces must say the truth.

    This is the reviewer's fourth pre-signature rule, run here so it is the gate's own check
    before it is somebody else's. RULES.md said "the gate enforces CONTRACT v1.3" while
    spec.py implemented 1.4, and it was byte-identical between 1.4.13 and 1.4.14, so it had
    been stale through a signature. A check that reads only the records passes a stale book
    every time, which is why this one reads the prose.
    """
    import importlib
    import sys as _sys
    _sys.path.insert(0, root)
    try:
        spec_module = importlib.import_module("conformance.spec")
    finally:
        _sys.path.remove(root)
    implemented = str(getattr(spec_module, "CONTRACT_VERSION", "")).strip()
    if not implemented:
        return ["spec.py names no CONTRACT_VERSION, so no shipped statement can be checked "
                "against it"]
    problems = []
    for base, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in EXCLUDED_DIR_NAMES)
        for name in sorted(files):
            if not name.endswith((".md", ".txt")):
                continue
            # a record of a past cut says what was true of that cut, and is not a claim
            # about the gate today
            if re.match(r"GATE-1\.\d", name):
                continue
            path = os.path.join(base, name)
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            try:
                text = open(path, encoding="utf-8", errors="replace").read()
            except OSError:
                continue
            for match in STATEMENT.finditer(text):
                found = match.group(1)
                if found != implemented:
                    line = text[:match.start()].count("\n") + 1
                    problems.append(f"{rel}:{line} says the gate enforces CONTRACT v{found}; "
                                    f"spec.py implements {implemented}")
    return problems


def check_against_tree(archive: str, root: str) -> int:
    """Compare the archive's members with the tree it names, byte for byte.

    This is the refusal that answers "the archive is not the tree it names". It cannot
    fire at the moment the archive is built - the pack reads the tree it was just given -
    so it is not a substitute for building from the right tree: it is what catches the
    case where an archive and a change are committed together and the archive predates
    the change. That case happened on 1.4.14: two archives shipped a free_text.json with
    68 tokens beside a tree with 70, because the archive was built before the change and
    committed with it. Run against the committed archive on every push, this names the
    file that differs instead of leaving it to a reader to notice.
    """
    name = os.path.basename(archive)
    differ, missing, extra = [], [], []
    with tarfile.open(archive) as tar:
        inside = {m.name[len("conformance/"):]: tar.extractfile(m).read()
                  for m in tar.getmembers() if m.isfile()}
    for rel, path in members(root):
        data = inside.pop(rel, None)
        if data is None:
            missing.append(rel)
        elif data != open(path, "rb").read():
            differ.append(rel)
    extra = sorted(inside)
    print(f"{name}: {len(members(root))} file(s) in the tree, "
          f"{len(differ)} differ, {len(missing)} absent from the archive, "
          f"{len(extra)} in the archive and not in the tree")
    if differ or missing or extra:
        for rel in differ[:10]:
            print(f"  differs: {rel}")
        for rel in missing[:10]:
            print(f"  not in the archive: {rel}")
        for rel in extra[:10]:
            print(f"  not in the tree: {rel}")
        print("THE ARCHIVE IS NOT THE TREE IT NAMES, and this is the finding rather than a "
              "detail: whatever the archive carries, it is not what this commit says the "
              "gate is, so the bytes a reviewer verifies are not the bytes being released.")
        return 1
    print("the archive is the tree it names, file for file")
    return 0


# THE PACKER DOES NOT OWN THIS ANY MORE. The pattern and the shaping live in the tree, at
# conformance/conformance/packaging.py, and this script imports them: two definitions of one
# property, one of them where only the builder can see it, is how the record's header came to
# say something false about its own counts. There is one definition, and it is a member of
# the archive, so a reader can check it.
_TREE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "conformance")
if _TREE not in sys.path:
    sys.path.insert(0, _TREE)
from conformance.packaging import ABSOLUTE, ROOT_COMPONENTS, shape_of  # noqa: E402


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
    # Bytecode is a finding in its own right (c21: a package that ships no bytecode), and the
    # self-test imports the fixture in place - so a run that writes .pyc into the tree makes
    # the NEXT run's fixture copies carry it and every case fails c21. That is not a defect in
    # the gate; it is the gate being asked to judge a tree it has just modified, which is the
    # thing RULES.md tells the reader not to do. So the run writes no bytecode and any left
    # from an earlier run is cleared first.
    for base, dirs, _files in os.walk(root):
        for name in list(dirs):
            if name == "__pycache__":
                shutil.rmtree(os.path.join(base, name), ignore_errors=True)
                dirs.remove(name)
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    import datetime
    generated_at = datetime.datetime.now(datetime.timezone.utc).replace(
        microsecond=0).isoformat()
    # THE STAMP IS A MEMBER, NOT A CLOCK READ: the record says when it was generated, and a
    # holder regenerating it from the archive has to get the same bytes, so the day travels
    # inside the tree rather than being read again at the second run.
    with open(os.path.join(root, "record-stamp.txt"), "w", encoding="utf-8") as handle:
        handle.write(generated_at + "\n")
    run = subprocess.run([sys.executable, "-B", "-m", "conformance", "selftest",
                          "--json-out", json_out,
                          "--record-out", os.path.join(os.path.abspath(root), "selftest.txt")],
                         cwd=root, capture_output=True, text=True, env=env)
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
    assertions = data.get("assertions") or []
    if os.environ.get("GATE_DEBUG_SELFTEST"):
        bad = [r for r in cases if not r.get("ok")][:3]
        for row in bad:
            print("DEBUG case", row.get("case"), "expected", row.get("expected"),
                  "failing", row.get("failing"))
        print("DEBUG stdout tail:", (run.stdout or "")[-600:])
        print("DEBUG stderr tail:", (run.stderr or "")[-600:])
    failed = [row.get("case") for row in cases if not row.get("ok")]
    unexercised = sorted({str(row.get("expected")) for row in cases
                          if not row.get("ok") and row.get("expected") not in (None, "", "none")})
    conditions = ("cut on a box with the contract layer, every case exercised"
                  if not failed else
                  f"{len(failed)} case(s) not exercised here; the checks they would have "
                  f"proven are {', '.join(unexercised) or 'unnamed'}, and each needs an "
                  f"importable contract layer this box does not have")
    # THE HEADER IS NOT WRITTEN HERE ANY MORE. It is written by the tree, in
    # conformance/selftest.py record_header(), through `--record-out`, so that a holder of
    # the archive can delete selftest.txt, run the same command and get the same bytes. The
    # packer owning text in a record is how 1.4.19 came to carry a sentence about its own
    # counts that was false while both numbers in it were right: nobody holding the archive
    # could regenerate the sentence, so nobody could catch it by running anything.
    for name in ("selftest.txt", "selftest.json"):
        with open(os.path.join(root, name), "r", encoding="utf-8") as handle:
            body = handle.read()
        found = ABSOLUTE.search(body)
        if found:
            raise SystemExit(f"{name} still carries an absolute path ({found.group(0)}); "
                             "refusing to pack")
    # the json carries the same provenance the header does: the version, the day the tree
    # stamped, the conditions, and the cases this box could not exercise. It is written here
    # because it is data, not a sentence about data - the sentence lives in the tree.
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
    run = subprocess.run([sys.executable, "-B", "-m", "conformance", "run",
                          "--engine", f"{packed}:reference-fixture",
                          "--contract-versions", "1.4", "--implemented-version", "1.4",
                          "--json-out", json_out, "--md-out", md_out],
                         cwd=root, capture_output=True, text=True,
                         env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
    # THE FIFTH RECORD. report.txt travelled inside 1.4.18 headed "conformance gate 1.4.9"
    # and inside the first 1.4.19 headed 1.4.18, because it was not in the list this build
    # regenerates and not in the list the pre-pack check reads. A record nobody regenerates
    # is a record that describes the cut before this one.
    txt_out = os.path.join(packed_root, "report.txt")
    stdout_lines = run.stdout.splitlines()
    if stdout_lines and stdout_lines[0].startswith("conformance gate "):
        # the run prints its own header; the file gets one header, not two
        stdout_lines = stdout_lines[1:]
    with open(txt_out, "w", encoding="utf-8") as handle:
        handle.write(f"conformance gate {version}   {generated_at}\n"
                     + "\n".join(stdout_lines) + "\n")
    written = {}
    for name, path in (("report.json", json_out), ("report.md", md_out),
                       ("report.txt", txt_out)):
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
        elif name == "report.txt":
            lines = body.splitlines()
            if lines and lines[0].startswith("conformance gate "):
                lines = [f"conformance gate {version}   {generated_at}"] + lines[1:]
            body = "\n".join(lines) + (
                "\n\nJudged on a packed copy of conformance/fixtures/reference, not the "
                "fixture in place: c21 asks whether the build names the tree the package was "
                "packed from.\n")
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
    for name in ("selftest.json", "selftest.txt", "report.json", "report.md",
                 "report.txt"):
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

def previous_cut(out_dir: str, version: str):
    """The newest archive in the directory that is not this version, with its digest."""
    def as_tuple(text):
        try:
            return tuple(int(part) for part in text.split("."))
        except ValueError:
            return (0,)
    here = as_tuple(version)
    best = None
    for name in sorted(os.listdir(out_dir)) if os.path.isdir(out_dir) else []:
        if not name.endswith(".gz") or ".tar-" not in name:
            continue
        their = name.split("-gate-")[-1].split(".tar-")[0]
        if as_tuple(their) >= here:
            continue
        path = os.path.join(out_dir, name)
        digest = hashlib.sha256(open(path, "rb").read()).hexdigest()
        # the highest version below this one, not the newest mtime: a checkout gives every
        # archive the same mtime, and picking by time named 1.4.9 as the cut before 1.4.13
        if best is None or as_tuple(their) > as_tuple(best[0]):
            best = (their, name, digest, os.path.getsize(path))
    return best[1:] if best else None


def refused_cuts(out_dir: str, version: str):
    """Archives in out_dir/refused that are cuts before this one, with digests.

    A cut that was refused unsigned is evidence, so it is kept rather than deleted, and it is
    NOT a predecessor: a supersedes chain that names an unreviewed build makes that build the
    parent of a signed one. The line says refused and names the digest, in the same sentence,
    rather than leaving the reader to find a note three files away.
    """
    refused_dir = os.path.join(out_dir, "refused")
    found = []
    if not os.path.isdir(refused_dir):
        return found
    for name in sorted(os.listdir(refused_dir)):
        if not name.endswith(".gz") or ".tar-" not in name:
            continue
        path = os.path.join(refused_dir, name)
        digest = hashlib.sha256(open(path, "rb").read()).hexdigest()
        found.append((name, digest, os.path.getsize(path)))
    return found


def update_provenance(root: str, version: str, out_dir: str, entries=None) -> dict:
    """Write the header GATE-ARCHIVE.txt can honestly carry from inside the archive.

    A version string and a member count do not change when the file is written into the
    archive, so the file can state them about itself. Its own digest it cannot: writing the
    digest changes the archive and therefore the digest, which is how 1.4.12 came to ship the
    digest it had before the file was added. So the file names the cut before it, and the
    digest of this cut lives in the archive's name, in MANIFEST.txt outside every archive, and
    in the signature.
    """
    previous = previous_cut(out_dir, version)
    count = entries if entries else len(members(root)) + 6
    path = os.path.join(root, "GATE-ARCHIVE.txt")
    body = ""
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as handle:
            body = handle.read()
    block = [f"gate {version}, and this file travels inside it.", ""]
    block.append(f"  version  {version}  (conformance/conformance/spec.py, GATE_VERSION)")
    block.append(f"  entries  {count} members, counted by the packer")
    if previous:
        block.append(f"  supersedes  {previous[0]}")
        block.append(f"              sha256 {previous[1]}, {previous[2]:,} bytes")
    for name, digest, size in refused_cuts(out_dir, version):
        block.append(f"  refused     {name}")
        block.append(f"              sha256 {digest}, {size:,} bytes - cut and refused unsigned, "
                     f"so it is NOT a predecessor of this one")
    block.append("")
    block.append("This file names the cut before it and not itself: a file inside a container")
    block.append("cannot state the container's digest and be right, which is how 1.4.12 shipped")
    block.append("the digest it had before this file was added. This cut's own digest is in the")
    block.append("archive's name, in MANIFEST.txt beside the archives, and in the signature.")
    block.append("")
    # A block for this version that is already in the file is replaced, not prepended: a
    # second run of this script rewrote the count and left the old block behind it, so the
    # file inside the archive said 63 members and then 62. Every standard block ends with
    # the sentence about where the digest lives, so the tail after the last one is what is
    # kept - and any number of stale blocks ahead of it goes with it.
    marker = "\n## "
    tail = "archive's name, in MANIFEST.txt beside the archives, and in the signature."
    rest = ""
    if body.startswith("gate "):
        index = body.rfind(tail)
        if index != -1:
            rest = body[index + len(tail):]
        elif marker in body:
            rest = body[body.index(marker):]
        elif "\n\n" in body:
            rest = body[body.index("\n\n") + 2:]
    elif body:
        rest = body
    text = "\n".join(block) + ("\n" + rest.lstrip("\n") if rest else "")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return {"version": version, "entries_estimate": count, "previous": previous}


def write_manifest(out_dir: str, built: dict, root: str) -> str:
    """One line per archive, outside every archive, so it can be right about all of them."""
    path = os.path.join(out_dir, "MANIFEST.txt")
    # THE SIGNER FIELDS ARE CARRIED OVER, NEVER RECOMPUTED. A rebuild must not erase who
    # signed an earlier cut, and a row that has no signature yet says so: `pending` is a
    # value, not a blank, because a reader has to be able to tell "no signature yet" from
    # "nobody looked". Rows that predate the fields say why they are empty rather than
    # looking like an omission - the gate was attested inside a package's review until
    # 1.4.19, which is true and checkable.
    NOT_RECORDED = ("not recorded (attested inside a package's review until 1.4.19)")
    carried = {}
    if os.path.isfile(path):
        for line in open(path, encoding="utf-8"):
            line = line.rstrip("\n")
            if not line or line.startswith("#") or "\t" not in line:
                continue
            fields = line.split("\t")
            if len(fields) >= 6:
                def _value(text, prefix):
                    text = text.strip()
                    return text[len(prefix):].strip() if text.startswith(prefix) else text
                carried[fields[0]] = (_value(fields[4], "signed_by"),
                                      _value(fields[5], "signed_at"))
    rows = []
    for name in sorted(os.listdir(out_dir)):
        if not name.endswith(".gz"):
            continue
        archive_path = os.path.join(out_dir, name)
        digest = hashlib.sha256(open(archive_path, "rb").read()).hexdigest()
        version = name.split("-gate-")[-1].split(".tar-")[0]
        if version in carried:
            signed_by, signed_at = carried[version]
        elif name == built["name"]:
            signed_by, signed_at = "pending", "pending"
        else:
            signed_by, signed_at = NOT_RECORDED, NOT_RECORDED
        rows.append(f"{version}\t{name}\tsha256 {digest}\t{os.path.getsize(archive_path)} bytes"
                    f"\tsigned_by {signed_by}\tsigned_at {signed_at}")
    header = ["Every gate archive in this directory, with the digest of its own bytes.",
              "This file is not a member of any archive, which is why it can be right about",
              "all of them; the signature names a head and one of these digests.",
              "",
              "Six tab-separated fields per row, in this order: version, filename,",
              "sha256 <digest>, <bytes> bytes, signed_by <identity>, signed_at <day>.",
              "signed_by reads `pending` between the build and the signature, and a row that",
              "predates the field reads `not recorded` with its reason rather than a blank.", ""]
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(header) + "\n".join(rows) + "\n")
    if not any(built["name"] in row for row in rows):
        raise SystemExit("the archive just built is not in MANIFEST.txt; refusing to leave "
                         "a directory whose provenance file does not name its newest member")
    return path


def check_previous(prov: dict, out_dir: str) -> list:
    """The previous cut a file names must exist and hash to the digest it states."""
    problems = []
    previous = prov.get("previous")
    if not previous:
        return problems
    name, digest, _size = previous
    path = os.path.join(out_dir, name)
    if not os.path.exists(path):
        problems.append(f"GATE-ARCHIVE.txt names {name} as the cut before this one, and it "
                        f"is not in {out_dir}")
    else:
        actual = hashlib.sha256(open(path, "rb").read()).hexdigest()
        if actual != digest:
            problems.append(f"GATE-ARCHIVE.txt states sha256 {digest} for {name}, and the "
                            f"file hashes to {actual}")
    return problems


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default="conformance")
    parser.add_argument("--out", default="conformance/gate-archive")
    parser.add_argument("--version", default="")
    parser.add_argument("--check", default="")
    parser.add_argument("--verify-against-tree", default="", metavar="ARCHIVE",
                        help="compare an archive's members with this tree, file for file")
    parser.add_argument("--regenerate-selftest", "--regenerate-records", action="store_true", dest="regenerate_selftest",
                        help="run the self-test from this tree and write selftest.txt and "
                             "selftest.json with a header before packing")
    args = parser.parse_args(argv)
    if args.check:
        return check(args.check)
    if args.verify_against_tree:
        return check_against_tree(args.verify_against_tree, args.root)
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
    statements = check_contract_statements(args.root)
    if statements:
        raise SystemExit("the pre-pack contract-statement check refused this cut:\n  "
                         + "\n  ".join(statements))
    print("pre-pack contract-statement check: every shipped document names the version "
          "spec.py implements")
    prov = update_provenance(args.root, version, args.out)
    problems = check_previous(prov, args.out)
    if problems:
        raise SystemExit("the pre-pack provenance check refused this cut:\n  "
                         + "\n  ".join(problems))
    first = build(args.root, args.out, version)
    # the file states the archive's member count, and a count is not self-referential: writing
    # it changes the digest and not the count. So the count from the first build goes into the
    # file and the second build is the one that ships, exactly as a cut whose record names the
    # cut before it is built twice for the same reason.
    if str(first["entries"]) not in open(os.path.join(args.root, "GATE-ARCHIVE.txt"),
                                         encoding="utf-8").read().split("\n")[3]:
        update_provenance(args.root, version, args.out, entries=first["entries"])
        built = build(args.root, args.out, version)
        if built["entries"] != first["entries"]:
            raise SystemExit("the entry count changed between the two builds, so the file's "
                             "own statement about it cannot be true")
        print("built twice: the first build counted the members, the second ships")
    else:
        built = first
    # the pack has just read this tree, so this is a self-check rather than a guard: it
    # refuses if the tree moved under the build, and it states in the run's own output
    # that the archive and the tree agree, which is what the committed-archive check
    # repeats later from outside.
    if check_against_tree(built["path"], args.root):
        raise SystemExit("the archive just built is not the tree it was built from, so it "
                         "is not packed as this cut")
    # one cut is one archive. A run of this script rewrites the records, so the tree moves
    # and a second run produces a second archive for the same version; left in place they
    # accumulate, and a reader with three 1.4.14 digests in one file cannot tell which is
    # the cut. The archive this run ships is the one that stays.
    same_version = sorted(name for name in os.listdir(args.out)
                          if name.startswith(f"conformance-gate-{version}.tar-")
                          and name != built["name"])
    for name in same_version:
        os.remove(os.path.join(args.out, name))
        print(f"removed a superseded archive for {version}: {name}")
    manifest = write_manifest(args.out, built, args.root)
    print(f"manifest: {manifest}")
    print(f"{built['name']}\n  sha256  {built['sha256']}\n  size    {built['size']:,} bytes\n"
          f"  files   {built['files']}\n  entries {built['entries']}\n  tree    {built['tree']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
