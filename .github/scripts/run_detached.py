"""Run a command with no console of its own, so a console control event cannot
reach it.

Why this exists: three Windows runs in a row (r26, r28, and the 1.4.5 run) died
inside the formats suite at the same test, with the same arrival point, and none
of them produced a result at all. The stack dump from the third one named it:

    SIGINT arrived: every thread's stack follows
    Current thread (main):
      ... subprocess.py line 1612 in _communicate -> self.stdout_thread.start()
      ... threading.py line 969 in start -> self._started.wait()
      ... formats_engine/ffmpeg.py line 123 in run
      ... tests/test_engine.py line 2602 in test_the_claim_is_released_after_a_good_run
    Other thread:
      ... subprocess.py line 1599 in _readerthread

So the event arrived while a child's stdout reader thread was being started. No
code in the engine or the suite raises SIGINT, and nothing in the test sends
one: on Windows a SIGINT reaches a Python process as CTRL_C_EVENT from the
console it shares with whatever else is attached to it. The arrival point is
reproducible; the sender is outside the process and not observable from in it.

The cure is therefore outside the process too: create the child with
DETACHED_PROCESS (no console at all) and CREATE_NEW_PROCESS_GROUP (its own
group, so a CTRL_C_EVENT aimed at the console's group does not reach it). The
suite, the engine and the tests are untouched, and the wrapper's own SIGINT
handler stays installed, so if an event ever does arrive the stacks still print.

On a platform that has no console control events (POSIX) the flags are zero and
this is a plain run with the output forwarded, so the step behaves the same
everywhere and the job keeps one shape.

Usage:
    python .github/scripts/run_detached.py python .github/scripts/formats_suite.py
    python .github/scripts/run_detached.py python .github/scripts/formats_suite.py tests.test_engine.X.test_y
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading

DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200


def _pump(stream, sink) -> None:
    """Copy the child's output through as it arrives, so a timeout still has a log."""
    try:
        for line in iter(stream.readline, b""):
            sink.write(line)
            sink.flush()
    finally:
        stream.close()


def main(argv: list[str]) -> int:
    if not argv:
        print("usage: run_detached.py <command> [args...]", file=sys.stderr)
        return 2
    flags = 0
    if os.name == "nt":
        flags = DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        print(f"run_detached: no console for this run (flags 0x{flags:04x}), so a "
              f"console control event cannot reach it", flush=True)
    child = subprocess.Popen(argv, creationflags=flags, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, stdin=subprocess.DEVNULL)
    pumps = [threading.Thread(target=_pump, args=(child.stdout, sys.stdout.buffer),
                              daemon=True),
             threading.Thread(target=_pump, args=(child.stderr, sys.stderr.buffer),
                              daemon=True)]
    for pump in pumps:
        pump.start()
    code = child.wait()
    for pump in pumps:
        pump.join(timeout=10)
    return code


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
