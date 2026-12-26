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
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
