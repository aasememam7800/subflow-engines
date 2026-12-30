"""Decide what a gate self-test run means, and say it in one line.

The decision used to live inside the workflow step, which meant the only way to
reach the interesting branches was for the runner to misbehave on the night. A
branch that is only reachable when the world is broken is a branch that is never
tested on a good day, which is most days.

So the decision is a pure function of the self-test's own output, and it is
tested with synthetic outcomes - see test_selftest_label.py.

There is no verdict that calls a failing case a flake. There was one, for the
frozen 1.4.5 cut, whose c19d case read a wall clock twice and could land in the
same 15.6 ms tick. The gate this job runs now is 1.4.9, whose c19d variant steps
a counter, so a case that fails here is a finding; a verdict that named a cause
the labeller cannot see would be the program deciding "this one does not count"
on evidence it does not have.

The input is the gate's table, whose rows look like this, with the ok column
appended to the last field:

  c19d-timestamp-drifts-between-calls -> c19_live_volatileyes   c19_live_volatile fail
  c19d-timestamp-drifts-between-calls -> the finding that firedNO   1 findings, the named one absent

The ok column is not reliably its own field: it is right-aligned, so it arrives
glued to the field before it ("the finding that firedNO", "c19_live_volatileyes").
So the column is found by its padding - the value is followed by two or more
spaces, or by the end of the line - rather than by splitting on whitespace.
"""
from __future__ import annotations

import re
import sys

OK_COLUMN = re.compile(r"(yes|NO)(?=\s{2,}|\s*$)")


def off_cases(text: str) -> list[str]:
    """The cases whose ok column says NO, by case name, in order."""

    names: list[str] = []
    for line in text.splitlines():
        found = OK_COLUMN.search(line)
        if not found or found.group(1) != "NO":
            continue
        name = line.split()[0] if line.split() else line
        if " -> " in line:
            name = line.split(" -> ")[0].strip()
        names.append(name)
    return names


def label(text: str, exit_code: int) -> tuple[str, str]:
    """(verdict, sentence) for one self-test run.

    verdict is one of PASSED, FAILED, or UNREADABLE when the output says nothing
    that can be judged - an unreadable run is not a pass.
    """

    if exit_code == 0:
        if not text.strip():
            return "UNREADABLE", ("the self-test exited 0 but printed nothing, so there is "
                                  "no result to read")
        return "PASSED", "every check was seen to fail on its own variant"
    cases = off_cases(text)
    if not cases:
        return "UNREADABLE", ("the self-test failed and its output names no case with a NO, "
                              "so which case is off is unknown")
    return "FAILED", f"the gate selftest failed on: {', '.join(cases)}"


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: selftest_label.py <selftest-output> <exit-code>", file=sys.stderr)
        return 2
    path, code = argv[0], int(argv[1])
    with open(path, encoding="utf-8", errors="replace") as handle:
        text = handle.read()
    verdict, sentence = label(text, code)
    print(f"selftest verdict: {verdict}")
    print(sentence)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
