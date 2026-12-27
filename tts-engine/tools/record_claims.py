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
import ast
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


# ---- the prose check ---------------------------------------------------------------
# The shape is not "find forbidden words in prose". It is: find every place the shipped
# prose ENUMERATES codes or limits, and check that enumeration against the vocabulary the
# code declares, in both directions.
#
#   forward  no shipped document may state the opposite of a value the manifest publishes
#            (a limit published as 240 minutes must not be described as null or unenforced)
#   reverse  every code a document names in an enumeration must be one the code declares
#
# A quoted-and-retired claim is exempt when its line carries [before-the-fix]: a claim
# quoted inside a paragraph that says it was wrong is not a claim.
#
# The four measured examples this was built against, all in r34's bytes:
#   ENGINE-NOTES.md:24    a stale table row asserting the claim            FLAGGED (both)
#   AUDIT.md:1235, :1243  the section describing the defect, quoting it    NOT FLAGGED
#   AUDIT.md:594          the stale inventory, codes written unquoted in a
#                         plain "codes: ..." list                          FLAGGED (reverse)
#   and the trap in the other direction: a scan for any hyphenated token hits ar-EG,
#   ar-SA, site-packages and reference-fixture-engine in the same archive, which is why
#   only an enumeration is checked - a "codes:" list or the code cell of a table row
#   whose first cell is a dotted path - and never a bare token in running text.
RETIRED_CODES = {
    "not-enforced": "the engine publishes a limit now; no field is left unenforced",
}
BEFORE_THE_FIX = "[before-the-fix]"
CODE_SHAPE = re.compile(r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)+$")
CODES_LIST = re.compile(r"codes:\s*(.+)$")
CODE_LITERAL = re.compile(r"""["']([a-z][a-z0-9]*(?:-[a-z0-9]+)+)["']""")


def _code_vocabulary(root):
    """Every code-shaped string literal the engine declares."""
    vocabulary = set()
    for dirpath, dirnames, filenames in os.walk(os.path.join(root, "tts_engine")):
        dirnames[:] = [d for d in dirnames if d != "__pycache__"]
        for name in filenames:
            if not name.endswith(".py"):
                continue
            with open(os.path.join(dirpath, name), encoding="utf-8") as fh:
                vocabulary.update(CODE_LITERAL.findall(fh.read()))
    return vocabulary


def _prose_findings(root):
    import tempfile
    findings = []
    if root not in sys.path:
        sys.path.insert(0, root)
    from tts_engine import contract  # noqa: E402

    manifest = contract.Engine(state_path=os.path.join(tempfile.mkdtemp(), "state.json")).build_manifest()
    published = {key.split(".")[-1] for key, value in manifest.get("limits", {}).items()
                 if value is not None}
    vocabulary = _code_vocabulary(root)

    for code in RETIRED_CODES:
        if code in vocabulary:
            findings.append("tools/record_claims.py: %r is listed as retired but the engine "
                            "still declares it; update RETIRED_CODES" % code)

    docs = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames
                       if d not in (".git", "__pycache__", "records", "tests", "samples", "out")]
        docs.extend(os.path.join(dirpath, name) for name in filenames if name.endswith(".md"))

    # forward direction: every code the engine declares is listed in a shipped document.
    # This is the half that would have caught `catalogue-cached` - a code the engine emits
    # and the vocabulary table never listed, so the app had nothing to branch on.
    declared = set()
    for codes in contract.CODE_VOCABULARIES.values():
        declared |= set(codes)
    notes = os.path.join(root, "ENGINE-NOTES.md")
    table = ""
    if os.path.isfile(notes):
        with open(notes, encoding="utf-8") as fh:
            table = fh.read()
    for code in (sorted(declared) if table else []):
        # Listed in the vocabulary table, not merely mentioned somewhere: ENGINE-NOTES is the
        # list a caller branches on, and a code that appears only in narrative prose is a code
        # nobody can look up.
        # The requirement is a ROW. A mention inside a sentence does not count, and it did
        # not count in r45 either: a code discussed in prose is a code nobody can look up,
        # which is the defect this check exists for. Every vocabulary here is table-backed.
        if code in EXEMPT_CODES and EXEMPT_CODES[code].strip():
            continue
        if not re.search(r"\|\s*`?" + re.escape(code) + r"`?\s*\|", table):
            findings.append("a declared code %r has no row in ENGINE-NOTES.md's vocabulary "
                            "table, so a caller cannot look it up" % code)

    for path in sorted(docs):
        rel = os.path.relpath(path, root)
        with open(path, encoding="utf-8") as fh:
            for lineno, line in enumerate(fh, 1):
                if BEFORE_THE_FIX in line:
                    continue
                for name in published:
                    if re.search(r"\b" + re.escape(name) + r"\s*:\s*null\b", line):
                        findings.append("%s:%d: says %s is null, and the manifest publishes a "
                                        "value for it" % (rel, lineno, name))
                listed = CODES_LIST.search(line)
                if listed:
                    for token in listed.group(1).split(","):
                        token = token.strip().strip("`\"'.")
                        if token and CODE_SHAPE.match(token) and token not in vocabulary:
                            findings.append("%s:%d: names the code %r in a code list, and the "
                                            "engine does not declare it" % (rel, lineno, token))
                if line.lstrip().startswith("|"):
                    cells = [cell.strip().strip("`") for cell in line.strip().strip("|").split("|")]
                    if len(cells) >= 2 and "." in cells[0] and CODE_SHAPE.match(cells[1]):
                        code = cells[1]
                        if code not in vocabulary:
                            findings.append("%s:%d: lists %s under the code %r, and the engine "
                                            "does not declare it" % (rel, lineno, cells[0], code))
                        if cells[0].split(".")[-1] in published:
                            findings.append("%s:%d: lists the published limit %s as a field that "
                                            "does not apply" % (rel, lineno, cells[0]))
    return findings


# ---- the answer walk ---------------------------------------------------------------
# The registry is still a hand-maintained list, so the check does not trust it: it walks the
# answers the engine actually builds and requires every code-shaped VALUE in them to be
# either listed in ENGINE-NOTES.md or exempted here with a reason. A code added to an answer
# is then registered, exempted, or red - there is no fourth state where it ships quietly.
EXEMPT_CODES = {
    "utf-8": "an encoding name, not a code a caller branches on",
    "utf-16": "an encoding name, not a code a caller branches on",
    "utf-8-sig": "an encoding name, not a code a caller branches on",
    "cp1256": "an encoding name, not a code a caller branches on",
    "cp1252": "an encoding name, not a code a caller branches on",
}
CODE_VALUE = re.compile(r"^[a-z][a-z0-9]*([_-][a-z0-9]+)+$")


# A code the source emits: underscore or hyphen, which is wider than CODE_SHAPE above
# (the prose scan's hyphen-only shape). Two names, because one wider constant under the
# old name silently changed what the prose scan accepted.
EMITTED_SHAPE = re.compile(r"^[a-z][a-z0-9]*([_-][a-z0-9]+)+$")


def _emitted_in_source(text):
    """Every code a module can emit, read from the syntax rather than from a pattern.

    Three shapes carry one: `error("code", ...)`, `raise SomeError("code", ...)`, and
    `code = (...)`. The third is a ternary - one code if the state store timed out,
    another if it could not be read, a third if it could not be written - so it emits
    three codes, and a pattern that took the first literal saw one of them. Reading the
    tree for every string constant inside that assignment is what makes the other two
    impossible to miss.
    """
    found = set()
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "error" \
                and node.args and isinstance(node.args[0], ast.Constant) \
                and isinstance(node.args[0].value, str) \
                and EMITTED_SHAPE.match(node.args[0].value):
            found.add(node.args[0].value)
        if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call) \
                and node.exc.args and isinstance(node.exc.args[0], ast.Constant) \
                and isinstance(node.exc.args[0].value, str) \
                and EMITTED_SHAPE.match(node.exc.args[0].value):
            found.add(node.exc.args[0].value)
        if isinstance(node, ast.Assign) \
                and any(getattr(target, "id", "") == "code" for target in node.targets):
            for part in ast.walk(node.value):
                if isinstance(part, ast.Constant) and isinstance(part.value, str) \
                        and EMITTED_SHAPE.match(part.value):
                    found.add(part.value)
    return found


def _answer_codes(root):
    """Every code-shaped value in the answers this package builds."""
    import tempfile
    if root not in sys.path:
        sys.path.insert(0, root)
    from tts_engine import contract  # noqa: E402

    work = tempfile.mkdtemp()
    engine = contract.Engine(state_path=os.path.join(work, "state.json"))
    answers = [engine.capabilities(live=False), engine.build_manifest()]
    # The third answer, and the one a caller branches on most: a run result. Two of them,
    # because errors[] and warnings[] only appear on the paths that carry them - a refused
    # job gives an error, and a cancel gives another. A code that reaches a run result and
    # no row is the defect this walk exists for, and capabilities and the manifest never
    # showed it.
    srt = os.path.join(work, "in.srt")
    with open(srt, "w", encoding="utf-8") as fh:
        fh.write("1\n00:00:00,200 --> 00:00:01,000\nhello\n")
    answers.append(engine.run({
        "job_id": "claimsdub", "operation": "dub",
        "inputs": [{"kind": "subtitles", "path": srt}],
        "options": {"provider": "tone", "languages": [{"tag": "en", "voice": "tone-en"}]},
        "outputs_dir": os.path.join(work, "out")}))
    answers.append(engine.run({
        "job_id": "claimsrefused", "operation": "dub",
        "inputs": [{"kind": "subtitles", "path": os.path.join(work, "nope.srt")}],
        "options": {"provider": "tone", "languages": [{"tag": "en", "voice": "tone-en"}]},
        "outputs_dir": os.path.join(work, "out2")}))
    found = set()

    def walk(node):
        if isinstance(node, dict):
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)
        elif isinstance(node, str) and CODE_VALUE.match(node):
            found.add(node)

    for answer in answers:
        walk(answer)
    return found


def _source_findings(root):
    """Every code the source emits is documented, whatever shape it has.

    The suite's own test collected only [a-z_]+, so a hyphenated code was invisible to it:
    renaming an emitted code to `brand-new-code` left that test green. This walks the source
    for both shapes and requires the same thing of each.
    """
    findings = []
    notes = os.path.join(root, "ENGINE-NOTES.md")
    if not os.path.isfile(notes):
        return findings
    with open(notes, encoding="utf-8") as fh:
        table = fh.read()
    emitted = set()
    package = os.path.join(root, "tts_engine")
    for name in sorted(os.listdir(package)):
        if not name.endswith(".py"):
            continue
        with open(os.path.join(package, name), encoding="utf-8") as fh:
            text = fh.read()
        emitted.update(_emitted_in_source(text))
    if root not in sys.path:
        sys.path.insert(0, root)
    from tts_engine import contract  # noqa: E402

    declared = set()
    for codes in contract.CODE_VOCABULARIES.values():
        declared |= set(codes)
    for code in sorted(emitted):
        if code in EXEMPT_CODES and EXEMPT_CODES[code].strip():
            continue
        # The other direction of the same defect: a code the source emits and no vocabulary
        # declares is a code the registry does not hold, even if a document discusses it.
        # This is how the two state-write codes stayed invisible: the walk saw one literal
        # of a three-branch assignment, and the document sentence was not a row.
        if code not in declared:
            findings.append("the source emits the code %r, which no vocabulary declares"
                            % code)
            continue
        if re.search(r"\|\s*`?" + re.escape(code) + r"`?\s*\|", table):
            continue
        findings.append("the source emits the code %r, which has no row in ENGINE-NOTES.md "
                        "and no exemption with a reason" % code)
    return findings


def _catalogue_voice_ids(root):
    """The voice ids the provider catalogues declare, read from their own Voice(...) calls.

    Derived, not typed: a pattern such as `^(tone|edge)-[a-z]{2}(-[A-Za-z]{2,4})?$` would
    also admit `edge-no-key`, which is a code shape, so it exempts tomorrow's code on a
    reason that is false about it. An enumeration can be read, checked and disagreed with.
    """
    ids = set()
    providers = os.path.join(root, "tts_engine", "providers")
    if not os.path.isdir(providers):
        return ids
    for name in sorted(os.listdir(providers)):
        if not name.endswith(".py"):
            continue
        with open(os.path.join(providers, name), encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "Voice" \
                    and node.args and isinstance(node.args[0], ast.Constant) \
                    and isinstance(node.args[0].value, str):
                ids.add(node.args[0].value)
    return ids


def _answer_findings(root):
    """No code-shaped value in an answer ships without a row or a stated exemption."""
    findings = []
    notes = os.path.join(root, "ENGINE-NOTES.md")
    if not os.path.isfile(notes):
        return findings
    with open(notes, encoding="utf-8") as fh:
        table = fh.read()
    if root not in sys.path:
        sys.path.insert(0, root)
    from tts_engine import contract  # noqa: E402

    declared = set()
    for codes in contract.CODE_VOCABULARIES.values():
        declared |= set(codes)
    # A tolerance family is one row that stands for its instances: the row says
    # duration_matches_report_within_<tol>ms, and the answer carries the resolved 1 ms and
    # 48 ms. An instance of a declared family is registered by that family's row.
    families = [name.split("<")[0] for name in declared if "<" in name]
    # A voice id is a name a caller passes in, not a code it branches on, and every one of
    # them is declared by the catalogue a caller reads: the provider's Voice(...) list.
    voices = _catalogue_voice_ids(root)
    for code in sorted(_answer_codes(root)):
        if re.search(r"\|\s*`?" + re.escape(code) + r"`?\s*\|", table):
            continue
        if code in EXEMPT_CODES and EXEMPT_CODES[code].strip():
            continue
        if any(re.fullmatch(re.escape(family) + r"\d+ms", code) for family in families):
            continue
        if code in voices:
            continue
        findings.append("the answer carries the code %r, which has no row in ENGINE-NOTES.md "
                        "and no exemption with a reason" % code)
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
    findings.extend(_prose_findings(root))
    findings.extend(_answer_findings(root))
    findings.extend(_source_findings(root))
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
