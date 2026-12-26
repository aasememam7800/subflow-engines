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
