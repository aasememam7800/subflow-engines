#!/usr/bin/env python3
"""Prove a code by mutation, not by a name in a test file.

For each declared code: rename the literal everywhere in the package, run the behavioural
tests, and record whether a behavioural test goes red. Tests about the manifest, the build
identity, the archive, the packer and the shipped records are excluded, because renaming any
literal changes the build identity and turns those red for a reason that has nothing to do
with the code - that is the collateral that makes a naive run look like proof.

States: "behavioural" (a test outside those families failed), "answer" (a built answer
carries it), "reachable-unproven" (nothing failed), "unreachable" (stated in the record).

    python3 tools/code_proof.py --codes a,b,c      one batch
    python3 tools/code_proof.py --remaining 10     the next ten not yet decided
"""
import argparse
import atexit
import json
import os
import re
import signal
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# the raw measurement lives outside the shipped tree: records/code-coverage.json is
# the one record, and two sources of truth for the same fact was the defect
STATE = os.environ.get("CODE_PROOF_STATE", "/tmp/code-proof.json")
BEHAVIOURAL = [
    "tests/test_audio.py", "tests/test_contract.py", "tests/test_contract_v11.py",
    "tests/test_e2e_tone.py", "tests/test_languages.py", "tests/test_regressions.py",
    "tests/test_review2.py", "tests/test_review4.py", "tests/test_review5.py",
    "tests/test_subtitles.py", "tests/test_sync.py", "tests/test_r2.py", "tests/test_r3.py",
]
# The coverage record's own consistency test fails the moment a literal is renamed, because
# the record no longer matches the registry. That is the same collateral as the manifest and
# the archive: a record about the tests, going red for a reason that is not the code's
# behaviour. It is excluded by name, and so is every other document check.
EXCLUDE = ("not manifest and not build_value and not archive and not packer "
           "and not shipped and not regenerates and not declares_the_files "
           "and not proven_or_declared and not record_claims and not code_coverage "
           "and not vocabulary_is_proven and not is_documented and not documented")


def package_files():
    out = []
    for dirpath, dirnames, filenames in os.walk(os.path.join(ROOT, "tts_engine")):
        dirnames[:] = [d for d in dirnames if d != "__pycache__"]
        out.extend(os.path.join(dirpath, n) for n in filenames if n.endswith(".py"))
    return sorted(out)


def rename(code, replacement):
    """Every STRING LITERAL equal to the code, in every package module.

    A plain text replace also renames identifiers that share the literal - the `mux`
    module, a variable named `writing` - and the package then fails to import, which the
    suite reports as a collection error. That is collateral, not proof: the run has to
    fail because the code changed, not because the package stopped loading. So only quoted
    occurrences are rewritten, and a collection error is recorded as INVALID.
    """
    saved = {}
    pattern = re.compile(r"""(["'])%s\1""" % re.escape(code))
    for path in package_files():
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        if not pattern.search(text):
            continue
        saved[path] = text
        PENDING[path] = text
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(pattern.sub(lambda m: m.group(1) + replacement + m.group(1), text))
    return saved


PENDING = {}


def restore(saved):
    for path, text in saved.items():
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        PENDING.pop(path, None)


def _restore_all(*_args):
    """A batch killed part-way through must not leave a renamed literal in the package.

    A timed-out run did exactly that once: the process died between the rename and the
    restore, and the next batch read the renamed literal as a declared code.
    """
    for path, text in list(PENDING.items()):
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        PENDING.pop(path, None)


atexit.register(_restore_all)
for _sig in (signal.SIGTERM, signal.SIGINT):
    signal.signal(_sig, lambda *a: (_restore_all(), sys.exit(1)))


def run_behavioural():
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "--tb=no",
                           "-p", "no:cacheprovider", "-k", EXCLUDE] + BEHAVIOURAL,
                          cwd=ROOT, capture_output=True, text=True)
    out = done.stdout or ""
    failed = [line for line in out.splitlines() if line.startswith("FAILED")]
    return done.returncode, failed or out.strip().splitlines()[-1:]


def _save(record):
    keep = {}
    if os.path.exists(STATE):
        with open(STATE, encoding="utf-8") as fh:
            keep = {k: v for k, v in json.load(fh).items() if k.startswith("_")}
    keep["codes"] = record
    with open(STATE, "w", encoding="utf-8") as fh:
        json.dump(keep, fh, ensure_ascii=False, indent=2)
        fh.write("\n")


def _names_literal(text, function, code):
    """Whether this test asserts on the literal, or is handed it by a parametrize row.

    A substring test over the whole body would accept a mention in a comment or a docstring,
    and a slice that starts at `def` cannot see a `@pytest.mark.parametrize` row - which is
    where a parametrized case keeps the literal it asserts on. Both are checked here, and
    only an assertion (or the decorator feeding it) counts.
    """
    import ast as _ast
    function = function.split("[")[0]  # a parametrized case carries its row in brackets
    try:
        tree = _ast.parse(text)
    except SyntaxError:
        return False
    for node in _ast.walk(tree):
        if not isinstance(node, _ast.FunctionDef) or node.name != function:
            continue
        # A string CONSTANT equal to the literal, anywhere in the test's code or its
        # decorators. Stricter than a substring over the body - a comment never appears in
        # the syntax tree and the docstring is skipped - and looser where it must be: a
        # parametrize row, and the tuple a loop feeds to `assert name in seen`, are both
        # constants the test asserts on.
        docstring = None
        if node.body and isinstance(node.body[0], _ast.Expr) \
                and isinstance(node.body[0].value, _ast.Constant):
            docstring = node.body[0].value
        for piece in list(node.decorator_list) + list(_ast.walk(node)):
            if not isinstance(piece, _ast.Constant) or not isinstance(piece.value, str):
                continue
            if piece is docstring:
                continue
            if piece.value == code:
                return True
    return False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--codes", default="")
    parser.add_argument("--remaining", type=int, default=0)
    args = parser.parse_args()

    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    from tts_engine import contract
    codes = sorted({c for v in contract.CODE_VOCABULARIES.values() for c in v})
    record = {}
    if os.path.exists(STATE):
        with open(STATE, encoding="utf-8") as fh:
            stored = json.load(fh)
        # the file carries its own method note beside the results
        record = stored.get("codes", {k: v for k, v in stored.items()
                                      if not k.startswith("_")})
    todo = [c for c in (args.codes.split(",") if args.codes else codes) if c]
    if args.remaining:
        todo = [c for c in todo if c not in record][: args.remaining]

    for code in todo:
        replacement = code.replace("_", "").replace("-", "") + "probe"
        saved = rename(code, replacement)
        if not saved:
            record[code] = {"state": "answer-only", "detail": "no package module holds it"}
            continue
        try:
            failed, tail = run_behavioural()
        finally:
            restore(saved)
        last = (tail or ["red"])[0]
        witness = None
        for line in (tail or []):
            if "FAILED tests/" not in line:
                continue
            node = line.split("FAILED ", 1)[1].split(" ")[0]
            path, _, function = node.partition("::")
            try:
                with open(os.path.join(ROOT, path), encoding="utf-8") as fh:
                    text = fh.read()
            except OSError:
                continue
            if _names_literal(text, function, code):
                witness = node
                break
        if failed and witness is None and any("FAILED tests/" in l for l in (tail or [])):
            examined = sum(1 for l in (tail or []) if "FAILED tests/" in l)
            record[code] = {"state": "collateral",
                            "detail": "%d test(s) failed and none of them names the literal in "
                                      "an assertion; not proof" % examined}
            print(code, "collateral", flush=True)
            _save(record)
            continue
        if failed and witness is not None:
            tail = ["FAILED " + witness]
        if False:
            node = last.split("FAILED ", 1)[1].split(" ")[0]
            path, _, function = node.partition("::")
            try:
                with open(os.path.join(ROOT, path), encoding="utf-8") as fh:
                    body = fh.read()
            except OSError:
                body = ""
            if not _names_literal(body, function, code):
                continue
        # A collection error means the package stopped loading: INVALID, not proof. The
        # shape is "N error in Xs" with no "failed"; a failing node id never looks like
        # that, so the shape is matched rather than a word inside a test's name.
        if failed and re.search(r"\b\d+ error", last) and "failed" not in last:
            record[code] = {"state": "invalid",
                            "detail": "the package did not load after the rename: %s" % last[:160]}
        elif failed:
            record[code] = {"state": "behavioural", "detail": last[:200]}
        else:
            record[code] = {"state": "reachable-unproven",
                            "detail": "renamed in %d module(s); no behavioural test failed"
                                      % len(saved)}
        print(code, record[code]["state"], flush=True)
        _save(record)
    done = sum(1 for v in record.values() if v["state"] == "behavioural")
    print("decided %d/%d, behavioural %d" % (len(record), len(codes), done))


if __name__ == "__main__":
    main()
