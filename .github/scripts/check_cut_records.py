"""Refuse a cut whose record carries no job id and no line.

The signature is discipline: all three cuts are written from one account, so a
signature establishes who wrote the record, not that the record is true. What a
reader can actually check is the record naming the job that produced the cut and
quoting the line that job printed. A record that says a cut is good without
those two is a claim nobody can go and look at, and the conformance job would
then judge bytes nobody has accounted for.

So this runs before anything is extracted or judged, on packages/EXPECTED.json,
and a missing field is a refusal by name rather than a note.

    python .github/scripts/check_cut_records.py packages/EXPECTED.json

The two fields, per engine record:

    job    the job that produced the cut, named so a reader can find it again
    line   the exact line that job printed, quoted, not paraphrased
"""

from __future__ import annotations

import json
import sys

FIELDS = ("job", "line")


def problems(record: dict) -> list:
    """What this record is missing, in the order a reader would ask for it."""
    found = []
    for field in FIELDS:
        value = record.get(field)
        if not isinstance(value, str) or not value.strip():
            found.append(field)
    return found


def check(path: str) -> int:
    with open(path, "r", encoding="utf-8") as handle:
        document = json.load(handle)
    engines = document.get("engines") or {}
    refused = 0
    for engine in sorted(engines):
        record = engines[engine] or {}
        missing = problems(record)
        if missing:
            refused += 1
            print(f"REFUSED: {engine} {record.get('cut', '?')} is recorded without "
                  f"{' and '.join(missing)}: a cut whose record names no job and "
                  f"quotes no line is a claim nobody can check, so it is not judged",
                  file=sys.stderr)
            continue
        print(f"  {engine} {record.get('cut', '?')}: job {record['job']}, "
              f"line {record['line'][:120]!r}")
    if refused:
        print(f"{refused} of {len(engines)} cut record(s) name no job and line: no "
              f"verdict was produced", file=sys.stderr)
        return 1
    print(f"every cut record names the job that produced it and quotes the line it "
          f"printed ({len(engines)} record(s))")
    return 0


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) != 1:
        print("usage: check_cut_records.py packages/EXPECTED.json", file=sys.stderr)
        return 2
    return check(argv[0])


if __name__ == "__main__":
    sys.exit(main())
