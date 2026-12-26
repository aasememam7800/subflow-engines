"""Refuse to pack a tree whose generated tables do not match its code.

    python3 tools/pack_check.py [tree]

Run by pack.sh before the tar is written. It regenerates the two files that are
derived from code and data, compares them with the committed copies, and stops
the pack on any difference with the field that moved printed.

The comparison is against freshly generated output, never against a re-parse of
the committed file: two equally stale copies must not pass by agreeing with
each other.

What is compared, and why the third one is different:

* manifest.json - fully generated from the catalog and the audit table, with no
  timestamp in it, so the comparison is exact.
* data/capability.json - generated from the installed ffmpeg. Its generated_at
  is a timestamp, so that key is dropped from both sides; the rest must match,
  which means the committed file was made by this build.
* data/audit.json - measured, not generated: regenerating it would cost a whole
  measurement pass, so it is checked for self-consistency instead. Its stored
  build identity must be this build's.
"""
import json
import os
import subprocess
import sys
import tempfile

TREE = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else ".")
sys.path.insert(0, TREE)
VOLATILE = ("generated_at",)


def load(path):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def strip(payload):
    return {key: value for key, value in payload.items() if key not in VOLATILE}


def first_difference(left, right, path=""):
    """The first place two documents disagree, named, so the diff is readable."""

    if type(left) is not type(right):
        return f"{path or '.'}: {type(left).__name__} here, {type(right).__name__} there"
    if isinstance(left, dict):
        for key in sorted(set(left) | set(right)):
            if key not in left:
                return f"{path}.{key}: missing from the committed side"
            if key not in right:
                return f"{path}.{key}: only in the committed side"
            found = first_difference(left[key], right[key], f"{path}.{key}")
            if found:
                return found
        return None
    if isinstance(left, list):
        if len(left) != len(right):
            return f"{path}: {len(left)} entries committed, {len(right)} generated"
        for index, (a, b) in enumerate(zip(left, right)):
            found = first_difference(a, b, f"{path}[{index}]")
            if found:
                return found
        return None
    if left != right:
        return f"{path}: {left!r} committed, {right!r} generated"
    return None


def regenerate(workdir, arguments, name):
    target = os.path.join(workdir, name)
    subprocess.run([sys.executable, "-m", "formats_engine.cli", *arguments,
                    "--out" if arguments[0] == "manifest" else "--json", target],
                   cwd=TREE, check=True, capture_output=True, text=True)
    return load(target)


def check_audit(problems):
    from formats_engine.audit import measurement_code_identity
    from formats_engine.ffmpeg import build_identity, locate

    payload = load(os.path.join(TREE, "data", "audit.json"))
    local = build_identity(locate())
    stored = (payload.get("build") or {}).get("identity")
    if stored != local:
        problems.append(
            f"data/audit.json: measured on build {stored}, this build is {local}; "
            "the table is foreign to this machine")

    # The rows record which revision of the measuring code produced them. A
    # change to that logic invalidates the rows it would have changed, on the
    # commit that made the change, without a clock.
    code = measurement_code_identity()
    results = payload.get("results") or []
    stale = [row for row in results
             if row.get("status") == "verified"
             and row.get("measured_by") not in (None, "", code)]
    unstamped = [row for row in results
                 if row.get("status") == "verified"
                 and not row.get("measured_by")]
    if stale:
        named = ", ".join(sorted({f"{row.get('muxer')}/{row.get('intent')}"
                                  for row in stale})[:5])
        problems.append(
            f"data/audit.json: {len(stale)} verified rows were measured by a "
            f"different revision of the measuring code ({named}...); re-measure "
            "before packing")
    if unstamped:
        print(f"note: {len(unstamped)} verified rows carry no measuring-code "
              "identity (measured before rows were stamped); they are shipped "
              "as they are and will be stamped when next measured")
    return len(results)


def main():
    problems = []
    workdir = tempfile.mkdtemp(prefix="formats-engine-pack-")

    committed = load(os.path.join(TREE, "manifest.json"))
    generated = regenerate(workdir, ("manifest",), "manifest.json")
    difference = first_difference(strip(committed), strip(generated), "manifest")
    if difference:
        problems.append("manifest.json: " + difference)

    committed_catalog = load(os.path.join(TREE, "data", "capability.json"))
    generated_catalog = regenerate(workdir, ("catalog",), "capability.json")
    difference = first_difference(strip(committed_catalog),
                                  strip(generated_catalog), "capability")
    if difference:
        problems.append("data/capability.json: " + difference)

    rows = check_audit(problems)

    if problems:
        print("PACK REFUSED: the tree's generated tables do not match its code")
        for problem in problems:
            print("  " + problem)
        print()
        print("Regenerate the file named above and pack again. This is a hard "
              "stop: a package whose manifest describes different code is the "
              "one thing a reader cannot check for themselves.")
        return 1
    print(f"pack check clean: manifest and capability match this build, "
          f"audit measured on it ({rows} rows)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
