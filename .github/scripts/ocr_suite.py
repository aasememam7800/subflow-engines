"""Run the ocr suite with a bound on every test, and never let a hang read as a verdict.

Measured on run 52255858245: the suite reached 93 per cent - 202 of its 215 tests - in three
and a half minutes, and then one test hung for the remaining 81 minutes until the step's own
85-minute ceiling killed the whole thing. The step then printed pytest's summary,
"5 failed, 184 passed, 13 skipped in 5099.70s", which reads like a result about the suite and
is a statement about the first 93 per cent of it. Two defects in one: a hang that costs the
ceiling and names nothing, and a truncated run that reports itself as finished.

So every test runs as its own process with its own bound, and the bound is enforced by
faulthandler.dump_traceback_later, which prints every thread's stack and exits when it fires.
A test that hangs is killed, named, and its stack is in the log; the loop carries on to the
next one. The aggregate line at the end is printed by this script and not by pytest, so it
always prints, and it says how many tests were killed rather than letting a count of the ones
that finished pass for a suite result.

THREE OUTCOMES, AND THEY ARE NOT SYNONYMS. "Killed" and "never ran" are different facts and
the log has to be able to say which one happened:

    suite complete   every collected test was attempted, and some of them were killed at
                     their ceiling. This IS a suite result: it names the tests that hung.
    suite truncated  some collected tests were never run at all. This is NOT a suite result
                     and must never be read as one.

Measured on 52271769990: the bound killed w01 after 60s and the suite finished all 215 tests
in 493s. The first version of this script called that "truncated", which was wrong in the
direction that matters - it withheld a result the run had actually produced, and a driver
that hides a real result is the same defect as one that invents a false one.

The bound is measured rather than picked: 202 tests finished in 3.5 minutes on that run, so
the median test is about a second, and 120 seconds is two orders of magnitude above it. A test
that does real work - video, a page of OCR - gets a stated ceiling in SLOW, printed beside its
result, so an exception is a written number and not an absent bound.

    python .github/scripts/ocr_suite.py --root .shipped/ocr-engine --bound 120
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time

# A file whose tests do real work gets its own ceiling, printed with every result from it.
SLOW = {"tests/test_video.py": 600}

# file=sys.__stderr__ and -s, and both are load-bearing: pytest replaces sys.stderr with its
# own object AND redirects file descriptors 1 and 2 to capture files, so a dump written the
# ordinary way is discarded by the _exit that follows. Measured on a synthetic hang: the
# process died at its bound with no output at all, twice - once for the stream and once for the
# descriptor - before both were pointed at the original stderr with capture off.
BOOTSTRAP = ("import faulthandler,sys,pytest;"
             "faulthandler.dump_traceback_later({bound}, exit=True, file=sys.__stderr__);"
             "sys.exit(pytest.main([sys.argv[1],'-q','-rs','-s']))")


def collect(python: str, root: str, seconds: int):
    """Every test id the tree collects, or the reason there are none."""
    run = subprocess.run([python, "-X", "faulthandler", "-c",
                          "import faulthandler,sys,pytest;"
                          f"faulthandler.dump_traceback_later({seconds}, exit=True, file=sys.__stderr__);"
                          "sys.exit(pytest.main(['tests','--collect-only','-q']))"],
                         cwd=root, capture_output=True, text=True)
    text = (run.stdout or "") + (run.stderr or "")
    if "Timeout (" in text:
        return [], f"collection did not finish inside {seconds} seconds, so the hang is in " \
                   f"an import or a conftest and not in a test:\n{text}"
    ids = [line.strip() for line in (run.stdout or "").splitlines() if "::test_" in line]
    if not ids:
        return [], f"the suite collected no tests, which is not a green suite:\n{text}"
    return ids, ""


def _was_skipped(text: str) -> bool:
    """Did pytest skip this test?

    Classifying on the exit code alone called a skip a pass, because pytest exits 0 for a
    skipped test as well as a passing one: on r70's bytes this driver printed "204 passed"
    while pytest on the same bytes printed "197 passed, 7 skipped". A skip inside a suite is
    a test that did not run, and a release count that adds it to the passes overstates what
    was measured. The per-test bootstrap already passes -rs, so the reason is in the text and
    the summary line is the thing to read."""
    for line in reversed(text.strip().splitlines()):
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("SKIPPED ["):
            return True
        if " skipped" in stripped and (" in " in stripped or stripped.endswith("skipped")):
            return True
        if " passed" in stripped or " failed" in stripped or " error" in stripped:
            return False
    return False


def run_one(python: str, root: str, test_id: str, bound: int):
    started = time.time()
    run = subprocess.run([python, "-X", "faulthandler", "-c",
                          BOOTSTRAP.format(bound=bound), test_id],
                         cwd=root, capture_output=True, text=True)
    seconds = round(time.time() - started, 1)
    text = (run.stdout or "") + (run.stderr or "")
    if "Timeout (" in text:
        verdict = "killed at the ceiling"
    elif run.returncode != 0:
        verdict = "failed"
    elif _was_skipped(text):
        verdict = "skipped"
    else:
        verdict = "passed"
    return verdict, seconds, run.returncode, text


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=".")
    parser.add_argument("--bound", type=int, default=120,
                        help="seconds a single test may run before it is killed and named")
    parser.add_argument("--collect-bound", type=int, default=120)
    parser.add_argument("--slow", default="",
                        help="JSON object of file -> ceiling, replacing the built-in table")
    parser.add_argument("--total-bound", type=int, default=3600,
                        help="seconds for the whole suite: the driver stops and prints its "
                             "aggregate before the step's ceiling can kill it, because a "
                             "killed step prints no aggregate at all")
    parser.add_argument("--python", default=sys.executable)
    args = parser.parse_args(argv)
    slow = dict(SLOW)
    if args.slow:
        slow = {str(k): int(v) for k, v in json.loads(args.slow).items()}

    ids, problem = collect(args.python, args.root, args.collect_bound)
    if problem:
        print(problem)
        print("suite: no result, the suite could not be collected")
        return 1
    print(f"collected {len(ids)} test(s); bound {args.bound}s per test, "
          f"stated ceilings {slow or 'none'}")

    clock = time.time()
    rows = []
    skipped_for_budget = []
    for test_id in ids:
        if time.time() - clock >= args.total_bound:
            skipped_for_budget.append(test_id)
            rows.append((test_id, "not run (budget)", 0.0, None, 0))
            continue
        path = test_id.split("::")[0]
        bound = slow.get(path, args.bound)
        verdict, seconds, code, text = run_one(args.python, args.root, test_id, bound)
        rows.append((test_id, verdict, seconds, code, bound))
        if verdict == "passed":
            print(f"  {test_id}  passed  {seconds}s")
            continue
        if verdict == "skipped":
            reason = ""
            for line in text.splitlines():
                if line.strip().startswith("SKIPPED ["):
                    reason = line.strip()
                    break
            print(f"  {test_id}  skipped  {seconds}s  {reason}")
            continue
        print(f"--- {test_id}: {verdict} after {seconds}s "
              f"(ceiling {bound}s, exit {code}) ---")
        for line in text.rstrip().splitlines():
            print(f"    {line}")
    total = round(time.time() - clock, 1)

    passed = [r for r in rows if r[1] == "passed"]
    skipped = [r for r in rows if r[1] == "skipped"]
    failed = [r for r in rows if r[1] == "failed"]
    killed = [r for r in rows if r[1] == "killed at the ceiling"]
    # Printed here, by this script, so it is printed whatever happened above: a run that
    # ends early must not be able to leave the last thing on the log looking like a summary.
    print(f"suite: {len(rows)} test(s) collected, {len(passed)} passed, {len(skipped)} skipped, "
          f"{len(failed)} failed, {len(killed)} killed at the ceiling, in {total}s")
    if skipped_for_budget:
        print(f"suite truncated: {len(skipped_for_budget)} test(s) were never run, because the "
              f"suite's {args.total_bound}-second budget was spent "
              f"({', '.join(skipped_for_budget[:5])}{'...' if len(skipped_for_budget) > 5 else ''})"
              f", so this is NOT a suite result")
    elif killed:
        print(f"suite complete: {len(rows)} attempted, {len(killed)} killed at its ceiling "
              f"({', '.join(r[0] for r in killed)}), {len(passed)} passed, {len(skipped)} skipped, "
              f"{len(failed)} failed, "
              f"in {total}s - every collected test was attempted, so this is a suite result and "
              f"the kill is a red with a name on it, not a truncation")
    else:
        print(f"suite complete: {len(rows)} attempted, {len(passed)} passed, {len(skipped)} skipped, "
              f"{len(failed)} failed, in {total}s")
    for test_id, verdict, seconds, code, bound in failed:
        print(f"suite failure: {test_id} in {seconds}s (exit {code})")
    return 0 if not failed and not killed and not skipped_for_budget else 1


if __name__ == "__main__":
    sys.exit(main())
