"""What a shipped record claims, and whether the package can back it.

A record is a claim like any other. The one that produced this tool sat in the package
for eleven cuts asserting a gate verdict that had been true of an earlier build and was
false of the archive it travelled in, and nothing read it: no test, no tool, so no cut
could catch it.

Two rules, both machine-checkable:

  * a shipped record carries no absolute path. A path from the machine that wrote the
    record is not true anywhere else, and it is the same defect as a build identity
    computed over a directory.
  * a record of a run names the build or the archive it came from, so a reader can tell
    which bytes it is about.

And one link: every entry in records/known-gaps.json is named in AUDIT.md, so a gap
recorded in the machine-readable list cannot be quietly dropped from the prose.

    python3 tools/record_claims.py
"""
import json
import os
import re
import sys

RECORDS = "records"
ABS = re.compile(r"(^|[\s(\"'=])(/[A-Za-z0-9_.-]+/|[A-Za-z]:\\)", re.MULTILINE)
IDENTITY = re.compile(r"build|archive sha256", re.IGNORECASE)


CODE_KEYS = {"old", "new", "gap"}


def _strings(value, key=None):
    """Every string in a record, except the source snippets a mutation quotes.

    A mutation's `old` and `new` are code, and code may name a path such as
    /proc/self/status. What this rule is about is a location on the machine that
    wrote the record, so a quoted snippet is not what it is looking for.
    """
    if isinstance(value, dict):
        for name, item in value.items():
            yield from _strings(item, name)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item, key)
    elif isinstance(value, str) and key not in CODE_KEYS:
        yield value


ARCHIVE = re.compile(r"^\s*archive sha256\s+([0-9a-f]{64})\s*$", re.MULTILINE)
RUN_AGAINST = re.compile(r"^\s*run against\s+(\S+)\s*$", re.MULTILINE)
BUILD = re.compile(r"^\s*build\s+(.+?)\s*$", re.MULTILINE)
CONTRACT = re.compile(r"^\s*contract(?:[ _]version)?\s*:?\s*([0-9]+\.[0-9]+)", re.MULTILINE)
WELL_FORMED = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+\+[0-9a-f]{12}$")


def _identity_findings(name, text, root):
    """A record of a run must say which bytes it is about, and be checkable.

    Five ways to get this wrong, and each one used to pass:

      * a build value that is not this tree's, in a record that claims this contract;
      * no build line at all;
      * an archive sha256 that matches no archive, which a made-up hex satisfies;
      * this tree's build pasted into a record about another build, which is the
        dangerous one: it makes a stale record look current and the check rewarded it;
      * a hash matched anywhere in the file, where the gate's own sha256 satisfied it.

    So the hash has to sit on the labelled line, the archive's file name has to carry
    that hash's first eight characters (our archives are named for their content), the
    build has to be well formed, and a foreign build value is accepted only when the
    record states a different contract version, carries a real archive and says it is
    historical.
    """
    try:
        with open(os.path.join(root, "manifest.json"), encoding="utf-8") as fh:
            tree_build = json.load(fh)["build"]
    except (OSError, KeyError, ValueError):
        tree_build = ""

    findings = []
    archive = ARCHIVE.search(text)
    if not archive:
        findings.append(f"{RECORDS}/{name}: no 'archive sha256' line")
    else:
        digest = archive.group(1)
        against = RUN_AGAINST.search(text)
        if not against or digest[:8] not in against.group(1):
            findings.append(f"{RECORDS}/{name}: the archive sha256 is not the one its file name carries")

    build = BUILD.search(text)
    if not build:
        findings.append(f"{RECORDS}/{name}: no 'build' line")
        return findings
    stated = build.group(1).strip()
    contract = CONTRACT.search(text)
    if not contract:
        findings.append(f"{RECORDS}/{name}: states no contract version")
        return findings
    try:
        with open(os.path.join(root, "manifest.json"), encoding="utf-8") as fh:
            manifest_contract = json.load(fh)["contract_version"]
    except (OSError, KeyError, ValueError):
        manifest_contract = ""
    same_contract = contract.group(1) == manifest_contract

    if stated != "none":
        if not WELL_FORMED.match(stated):
            findings.append(f"{RECORDS}/{name}: build {stated!r} is not a build value")
        elif not same_contract:
            # A record about another contract may not name a build at all: nothing in
            # this package can check that value, and accepting it was a green that
            # meant "we cannot check this", which is the shape this check exists to
            # remove.
            findings.append(f"{RECORDS}/{name}: names a build while stating another contract; "
                            f"a record about another build says 'build none'")
        elif stated != tree_build:
            findings.append(f"{RECORDS}/{name}: names a build this package is not, while "
                            f"claiming this package's contract")
        elif "not the archive that carries" not in text.lower():
            # The last hole: a record that claims this contract and this build, and
            # names some other archive. It agrees with itself and describes bytes it
            # does not describe. A shipped record cannot name the archive that carries
            # it, so it has to say which package it is about.
            findings.append(f"{RECORDS}/{name}: claims this package's contract and build but "
                            f"does not say the archive it names is not the one carrying it")
    if not same_contract and "historical" not in text.lower():
        findings.append(f"{RECORDS}/{name}: states another contract without saying it is historical")
    return findings


def scan(root):
    findings = []
    records = os.path.join(root, RECORDS)
    for name in sorted(os.listdir(records)) if os.path.isdir(records) else []:
        path = os.path.join(records, name)
        if not os.path.isfile(path) or name == "known-gaps.json":
            continue
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        if name.endswith(".json"):
            strings = list(_strings(json.loads(text)))
        elif name.endswith(".txt"):
            strings = [text]
        else:
            strings = []
        for chunk in strings:
            for match in ABS.finditer(chunk):
                findings.append(f"{RECORDS}/{name}: an absolute path in a shipped record "
                                f"({match.group(0).strip()})")
        if name.endswith(".txt"):
            findings.extend(_identity_findings(name, text, root))
    gaps = os.path.join(records, "known-gaps.json")
    if os.path.isfile(gaps):
        with open(gaps, encoding="utf-8") as fh:
            declared = json.load(fh).get("gaps", [])
        with open(os.path.join(root, "AUDIT.md"), encoding="utf-8") as fh:
            audit = fh.read()
        for gap in declared:
            # The id is what AUDIT.md has to name, so a gap cannot be dropped from the
            # prose while its entry stays in the list.
            if gap.get("id", "") not in audit:
                findings.append(f"{RECORDS}/known-gaps.json: {gap.get('id')} is not named in AUDIT.md")
    return findings


def main(argv=None):
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    findings = scan(root)
    for finding in findings:
        print(finding)
    print(f"{len(findings)} finding(s)")
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
