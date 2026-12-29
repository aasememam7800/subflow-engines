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

    Written to sys.__stdout__ so pytest capture cannot swallow the
    ::error:: workflow command before GitHub sees it.
    """
    if not report.failed:
        return
    print(f"::error title=tts-engine test failed::{report.nodeid}", file=sys.__stdout__, flush=True)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        try:
            with open(summary, "a", encoding="utf-8") as fh:
                fh.write(f"- FAILED `{report.nodeid}`\n")
        except OSError:
            pass



def _name_failure(nodeid):
    print(f"::error title=tts-engine test failed::{nodeid}", file=sys.__stdout__, flush=True)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        try:
            with open(summary, "a", encoding="utf-8") as fh:
                fh.write(f"- FAILED `{nodeid}`\n")
        except OSError:
            pass


def pytest_collectreport(report):
    if report.failed:
        _name_failure(f"collect:{report.nodeid}")


def pytest_internalerror(excrepr):
    _name_failure(f"internalerror:{excrepr}")
