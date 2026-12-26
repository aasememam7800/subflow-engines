"""Run the formats engine suite so a SIGINT prints where it arrived.

A KeyboardInterrupt that lands inside subprocess.run tells you the process was
interrupted while it was starting a child; it does not tell you which thread was
where, or what else was running. This installs a handler that dumps every
thread's stack when SIGINT arrives and then behaves exactly as before, so a
suite that would have died with a bare KeyboardInterrupt instead dies with the
stacks in the log.

It runs the same suite the step used to run, with the same verbosity and the same
exit code:

    python ../.github/scripts/formats_suite.py                 # discover tests/
    python ../.github/scripts/formats_suite.py tests.test_engine.X.test_y
"""
from __future__ import annotations

import faulthandler
import os
import signal
import sys
import unittest


def _on_sigint(signum, frame):
    # Printed, not raised first: a stack dump is evidence, and evidence that
    # arrives after the exception is only a traceback of the handler.
    print("SIGINT arrived: every thread's stack follows", flush=True)
    try:
        faulthandler.dump_traceback(all_threads=True, file=sys.stderr)
    except Exception as exc:  # a dump that fails must not hide the interrupt
        print(f"the stack dump itself failed: {exc}", flush=True)
    print("end of the SIGINT stack dump", flush=True)
    raise KeyboardInterrupt


def main(argv: list[str]) -> int:
    # The step runs with the engine as the working directory, and unittest finds
    # `tests.` there, not beside this script. sys.path[0] is this script's own
    # directory when it is run as a file, so the working directory is put back.
    if os.getcwd() not in sys.path:
        sys.path.insert(0, os.getcwd())
    try:
        signal.signal(signal.SIGINT, _on_sigint)
    except (ValueError, OSError) as exc:
        print(f"the SIGINT probe could not be installed: {exc}", flush=True)
    loader = unittest.TestLoader()
    if argv:
        suite = loader.loadTestsFromNames(argv)
    else:
        suite = loader.discover("tests")
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    # The last line printed is a sentinel, and the step fails when it is missing.
    # A suite that never reaches it did not finish, whatever its exit code says:
    # the formats engine's own lock probe (api.py, _lock_is_stale) calls
    # os.kill(pid, 0) as a liveness check, and on Windows os.kill terminates the
    # process with the exit code set to the signal - so on 2026-12-26 the suite
    # killed itself at test 139 of 201 with exit code 0, and the job was green
    # with a log that stopped mid-line and no summary at all. A green step is not
    # a finished suite, and the only way to tell them apart is to ask for a line
    # that only a finished suite prints.
    print(f"formats suite finished: ran {result.testsRun}, "
          f"failures {len(result.failures)}, errors {len(result.errors)}, "
          f"skipped {len(result.skipped)}", flush=True)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
