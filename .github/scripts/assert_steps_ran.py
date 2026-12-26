"""Did every step this job was supposed to run actually run?

A skipped step produces no log at all, so "did not run", "was skipped" and
"failed" read the same from a job page, and a step that was skipped for an
unrelated reason gets diagnosed as a package failure. This asks the run's own
API which steps ran and compares that to a list written down here.

The list is written down on purpose. A list derived from the workflow agrees
with the workflow by construction, including after the workflow loses a step,
so it could never report the thing this exists to report.

Usage, in a step with the job's token available:
    python assert_steps_ran.py --job engine-link --token ... --run-id ... \
        --repo owner/name [--expected expected-steps.json]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.request


def steps_of(repo: str, run_id: str, token: str) -> dict:
    url = f"https://api.github.com/repos/{repo}/actions/runs/{run_id}/jobs?per_page=100"
    request = urllib.request.Request(url, headers={
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "User-Agent": "assert-steps-ran",
    })
    with urllib.request.urlopen(request, timeout=30) as response:
        payload = json.load(response)
    found = {}
    for job in payload.get("jobs", []):
        found[job.get("name", "")] = job.get("steps", [])
    return found


def main(argv) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--job", required=True, help="job name prefix, e.g. engine-link")
    parser.add_argument("--repo", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--token", default=os.environ.get("GITHUB_TOKEN", ""))
    parser.add_argument("--expected", default=os.path.join(os.path.dirname(__file__), "expected-steps.json"))
    parser.add_argument("--self", default="Every step this job was supposed to run actually ran")
    parser.add_argument("--settle-seconds", type=float, default=60.0,
                        help="how long to wait for the last steps to stop moving before "
                             "calling one a gap; the API can lag a step that has just finished")
    parser.add_argument("--settle-interval", type=float, default=6.0)
    args = parser.parse_args(argv[1:])

    with open(args.expected, encoding="utf-8") as handle:
        table = json.load(handle)
    expected = table.get(args.job)
    if not expected:
        print(f"no expected step list is written down for {args.job!r} in {args.expected}")
        return 1

    jobs = steps_of(args.repo, args.run_id, args.token)
    name = next((key for key in jobs if key.startswith(args.job)), None)
    if name is None:
        print(f"the run has no job whose name starts with {args.job!r}: {sorted(jobs)}")
        return 1
    # A step that has not finished is not evidence. The first version of this
    # read a pending step's status as if it were a result and passed a job whose
    # last step had not run yet, which is the same shape as the defect this
    # check exists to catch.
    # The API lags: a step that has just finished can still read as in_progress
    # for a second or two, and the first strict version of this called the step
    # before it a gap because of it. So a step that is still moving is given a
    # bounded grace period, and the wait is printed with the period named, so a
    # false gap reads as a grace period that expired rather than as an absence.
    def snapshot(steps):
        seen = {}
        for step in steps:
            conclusion = step.get("conclusion")
            status = step.get("status")
            seen[step.get("name")] = conclusion or f"NOT RUN YET ({status})"
        return seen

    def moving(table, expected_names):
        return [name for name in expected_names
                if str(table.get(name, "")).startswith("NOT RUN YET")]

    expected_names = [step for step in expected if step != args.self]
    ran = snapshot(jobs[name])
    deadline = time.monotonic() + args.settle_seconds
    waited = 0.0
    while moving(ran, expected_names) and time.monotonic() < deadline:
        time.sleep(min(args.settle_interval, max(0.0, deadline - time.monotonic())))
        waited = args.settle_seconds - max(0.0, deadline - time.monotonic())
        jobs = steps_of(args.repo, args.run_id, args.token)
        if name not in jobs:
            break
        ran = snapshot(jobs[name])
    if waited:
        print(f"waited {waited:.0f}s of a {args.settle_seconds:.0f}s grace period for the last "
              f"steps to settle before judging them")

    # This step is still running while it reads the job, so it cannot judge
    # itself: it is excluded by name rather than by position.
    expected = [step for step in expected if step != args.self]
    missing = [step for step in expected if step not in ran]
    skipped = [step for step in expected
               if ran.get(step) == "skipped" or str(ran.get(step, "")).startswith("NOT RUN YET")]
    failed = [step for step in expected if ran.get(step) == "failure"]

    print(f"job {name!r}: {len(ran)} steps in the run, {len(expected)} written down as expected")
    for step in expected:
        print(f"  {ran.get(step, 'ABSENT'):<10} {step}")
    if missing:
        for step in missing:
            print(f"MISSING: {step} did not run at all")
    if skipped:
        for step in skipped:
            print(f"SKIPPED: {step} did not finish: {ran.get(step)} "
                  f"(still moving after the {args.settle_seconds:.0f}s grace period)")
    if failed:
        for step in failed:
            print(f"FAILED: {step} ran and failed, which is a result rather than a gap")
    # A failed step is a result. A missing or skipped step is a gap in the
    # evidence, and that is what this step exists to make loud.
    if missing or skipped:
        print(f"{len(missing) + len(skipped)} step(s) of evidence are missing from this job")
        return 1
    print("every step that was supposed to run did run")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
