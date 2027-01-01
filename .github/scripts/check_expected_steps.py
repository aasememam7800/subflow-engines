"""Does expected-steps.json know every step the workflow defines?

expected-steps.json is written down by hand ON PURPOSE: a list derived from the
workflow would agree with the workflow by construction, including after the
workflow loses a step, and so could never report the thing it exists to report.
But a hand-written list drifts the other way - three steps were added to one job
in a single evening and none of them reached the list, so if any of the three had
vanished nothing would have said so, and the list that was supposed to say so
would have been green.

So the two failure modes need two checks, and this is the second one: the run-time
assert (assert_steps_ran.py) compares the list against what RAN, and this compares
the list against what the workflow DEFINES. Between them, a step that is deleted
is caught by the first and a step that is added without being listed is caught by
the second.

Parsed line by line rather than with a YAML library: the workflow is this
repository's own file with one shape, and a dependency on PyYAML for a check about
step names would be a dependency this check does not need.
"""
from __future__ import annotations

import json
import os
import re
import sys

JOB = re.compile(r"^  ([A-Za-z0-9_]+):\s*$")
STEP = re.compile(r"^      - name:\s*(.+?)\s*$")


def steps_by_job(path: str) -> dict[str, list[str]]:
    jobs: dict[str, list[str]] = {}
    current = None
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            job = JOB.match(line)
            if job:
                current = job.group(1)
                jobs.setdefault(current, [])
                continue
            step = STEP.match(line)
            if step and current:
                jobs[current].append(step.group(1))
    return jobs


# The floor. A line-by-line parser that cannot see the file it is reading would
# otherwise report that nothing is missing, which is failing OPEN in the one
# direction this check exists to catch. So it must find the jobs the repository is
# known to have, at least one step under each, and at least this many steps in
# total; anything less is a red check about the check, not a green about the list.
REQUIRED_JOBS = {
    "formats_suite", "formats_measure", "formats_report", "tts_engine", "tts_live",
    "conformance", "conformance_gate_149", "engine_link", "ocr_engine", "report",
    "pack_scripts",
}
MIN_STEPS = 70


def floor_problems(defined: dict[str, list[str]]) -> list[str]:
    problems = []
    for job in sorted(REQUIRED_JOBS - set(defined)):
        problems.append(f"the workflow has no job {job!r}, which this repository is known "
                        f"to have: either it was removed or this parser cannot see it")
    for job in sorted(REQUIRED_JOBS & set(defined)):
        if not defined[job]:
            problems.append(f"the job {job!r} parsed with no steps at all, so nothing about "
                            f"it can be checked")
    total = sum(len(names) for names in defined.values())
    if total < MIN_STEPS:
        problems.append(f"only {total} steps were found where at least {MIN_STEPS} exist: "
                        f"the parser has lost the file's shape, so a clean comparison would "
                        f"mean nothing")
    return problems


def main(argv: list[str]) -> int:
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    workflow = argv[1] if len(argv) > 1 else os.path.join(root, ".github", "workflows", "windows.yml")
    table_path = os.path.join(root, ".github", "scripts", "expected-steps.json")
    defined = steps_by_job(workflow)
    floor = floor_problems(defined)
    if floor:
        for line in floor:
            print(line)
        print(f"{len(floor)} problem(s) with the workflow as parsed, so no comparison was made")
        return 1
    with open(table_path, encoding="utf-8") as handle:
        table = json.load(handle)

    # The table is keyed by JOB NAME as the run reports it, the workflow by job id,
    # so the comparison is by step name across the whole workflow: a step that is
    # defined somewhere and listed nowhere is the drift this looks for.
    listed = {name for names in table.values() for name in names}
    problems = []
    for job, names in defined.items():
        for name in names:
            if name not in listed:
                problems.append(f"{job}: {name!r} is a step in the workflow and is in no "
                                f"expected-steps.json list, so its disappearance would go "
                                f"unreported")
    if problems:
        for line in problems:
            print(line)
        print(f"{len(problems)} workflow step(s) are not in expected-steps.json")
        return 1
    total = sum(len(names) for names in defined.values())
    print(f"every one of the {total} steps in {len(defined)} jobs is in expected-steps.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

