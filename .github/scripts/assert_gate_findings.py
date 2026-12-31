"""Assert that a gate found exactly the findings recorded for a subject.

A required context that can only fail carries no information: it is a permanent no
that people learn to route around. This turns one into a claim that can be true - the
gate finds these findings and no others - so it goes red when a finding disappears
(someone fixed the cut, or loosened the gate) or when a new one appears (the subject
moved and nobody said so). Both directions matter, which is why this compares sets and
not counts.

    python .github/scripts/assert_gate_findings.py --report gate-1.4.9-out/report.json \
        --expected .github/scripts/expected-gate-1-4-9.json

Exit 0 when the report matches the record. Exit 1 when it does not, naming what was
added and what was removed. Exit 2 when the report cannot be read at all, because a
check that cannot see its subject must say so rather than pass.
"""
from __future__ import annotations

import argparse
import json
import sys

MOVING = ("fail", "error", "absent")


def actual(report: dict) -> tuple:
    """(failures, advisories, summary) as the gate reported them."""
    failures, advisories = [], []
    for engine in report.get("engines") or []:
        name = engine.get("id")
        for check in engine.get("checks") or []:
            status = str(check.get("status") or "").lower()
            if status not in MOVING:
                continue
            entry = (name, check.get("id"))
            (advisories if check.get("advisory") else failures).append(entry)
    return sorted(failures), sorted(advisories), report.get("summary") or {}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", required=True)
    parser.add_argument("--expected", required=True)
    args = parser.parse_args(argv)

    try:
        report = json.load(open(args.report, encoding="utf-8"))
    except Exception as exc:                      # noqa: BLE001 - reported, not swallowed
        print(f"FAIL: the gate's report could not be read ({exc}), so no finding could "
              f"be compared against the record", file=sys.stderr)
        return 2
    record = json.load(open(args.expected, encoding="utf-8"))

    fails, advisories, summary = actual(report)
    want_fails = sorted((f["engine"], f["check"]) for f in record.get("fails") or [])
    want_advisories = sorted((a["engine"], a["check"]) for a in record.get("advisories") or [])

    print(f"subject: {record.get('subject')}")
    print(f"the gate says: verdict {summary.get('verdict')}, "
          f"pass {summary.get('pass')} fail {summary.get('fail')} skip {summary.get('skip')} "
          f"absent {summary.get('absent')} not applicable {summary.get('not_applicable')} "
          f"advisory {summary.get('advisory_failures')}")

    problems = []
    for label, got, want in (("failure", fails, want_fails),
                             ("advisory", advisories, want_advisories)):
        for entry in got:
            print(f"  {label}   {entry[0]} {entry[1]}" + ("" if entry in want else "   <-- NOT IN THE RECORD"))
        for entry in want:
            if entry not in got:
                problems.append(f"the record names a {label} the gate did not report: "
                                f"{entry[0]} {entry[1]}")
        for entry in got:
            if entry not in want:
                problems.append(f"the gate reported a {label} the record does not name: "
                                f"{entry[0]} {entry[1]}")

    for key, value in (record.get("summary") or {}).items():
        seen = summary.get(key)
        if seen != value:
            problems.append(f"summary {key} is {seen} and the record says {value}")
    verdict = str(summary.get("verdict") or "").lower()
    if verdict != str(record.get("verdict") or "").lower():
        problems.append(f"the verdict is {verdict!r} and the record says "
                        f"{record.get('verdict')!r}")

    if problems:
        print("", file=sys.stderr)
        print("FAIL: this is not what the record says about this subject. The subject "
              "has moved, or the gate has, and either way the record is what a reader "
              "checks against:", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        return 1

    print("PASS: the gate found exactly what the record names for this subject, and "
          "nothing else. This is not a pass for the cuts - they fail in these ways.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
