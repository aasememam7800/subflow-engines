import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def pytest_configure(config):
    # Budget tests record their measurement here, and the terminal summary prints
    # it whether the run passes or fails. A budget that passes silently cannot be
    # told from a measurement that returned nothing: the number has to be in the
    # log, not only in the assertion.
    config._memory_budget_lines = []


def pytest_terminal_summary(terminalreporter, exitstatus, config):
    lines = getattr(config, "_memory_budget_lines", [])
    if not lines:
        return
    terminalreporter.section("memory budgets")
    for line in lines:
        terminalreporter.write_line(line)


def pytest_runtest_logreport(report):
    """Name every failure where CI annotations can be read back.

    The connector and the public run page show only "Process completed
    with exit code 1" for this job, so a red suite arrived unnamed and
    the failing test had to be guessed from the tree. An ::error::
    annotation per failed report, plus a step-summary line, makes the
    next red run name its tests in the annotations themselves. Local
    runs are untouched: no GITHUB_STEP_SUMMARY, no annotation noise
    beyond one line per failure, which pytest already prints anyway.
    """
    if not report.failed:
        return
    print(f"::error title=tts-engine test failed::{report.nodeid}")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        try:
            with open(summary, "a", encoding="utf-8") as fh:
                fh.write(f"- FAILED `{report.nodeid}`\n")
        except OSError:
            pass
