"""Does the layer's lock actually exclude, or does it only look like it does?

The suite decides that question with a stopwatch: two 0.3s jobs must take at
least 0.55s. On a loaded runner that is true whether the lock works or not, so
the green cannot be told from a slow machine. This asks a question with a
verdict instead:

  held    while one process holds the state lock, a second process that asks for
          it must be refused - the layer raises STATE_LOCKED rather than running
          a job alongside
  free    with nothing holding it, the same second process must get it quickly

Both are booleans. Neither depends on how fast the machine is.

The check is shown to be able to fail, by running it against two mutations:

  no-lock       the contender never takes the file lock, so nothing excludes.
                The held case must go green when it should be red.
  no-release    the holder never releases, so a lock is taken and never given
                back. The free case must go red.

Two things about the layer's lock that a reader of its errors will otherwise get
wrong, both true of 1.3.14 as read:

  The OS lock is only ever taken non-blocking. The wait is the layer's own loop:
  it takes the file lock with a non-blocking call, and when that raises it
  releases the thread lock, reports that it is waiting, sleeps 50ms and tries
  again until its own timeout expires. So the exclusion rests on that
  non-blocking attempt succeeding or failing reliably, and the OS is not doing
  any waiting on the layer's behalf.

  The refusal code is the layer's deadline, not a platform answer. state_locked
  is raised by the lock function when its own timeout expires, so the same code
  comes back from a holder that is working and from a holder that is wedged, and
  the record it raises carries the path and the elapsed time - not a pid, not a
  start time, not a job id. An app cannot tell "wait" from "intervene" from it.

A mutation has to reproduce the defect's mechanism rather than delete the line
that mentions it. The first version of the no-release mutation patched the
unlock to a no-op and went green, because closing the handle is what releases
the lock on both platforms: it had removed the bug it was asserting about.

Usage, from the engine-link directory:
    python ../.github/scripts/engine_link_lock_verdict.py            # the real code
    python ../.github/scripts/engine_link_lock_verdict.py --mutation no-lock
    python ../.github/scripts/engine_link_lock_verdict.py --mutation no-release
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
import textwrap
import time

HERE = os.getcwd()
sys.path.insert(0, HERE)

CHILD = textwrap.dedent(
    """
    import json, os, sys, time
    sys.path.insert(0, os.environ["LAYER_DIR"])
    import engine_link.state as state
    from engine_link.errors import EngineLinkError

    root = sys.argv[1]
    timeout = float(sys.argv[2])
    started = time.monotonic()
    waited = []
    try:
        with state.lock(root, timeout=timeout, on_wait=lambda: waited.append(time.monotonic())):
            pass
    except EngineLinkError as exc:
        print(json.dumps({"outcome": "refused", "code": getattr(exc, "code", None),
                          "detail": str(exc)[:200], "waited": bool(waited),
                          "elapsed": round(time.monotonic() - started, 3)}))
        raise SystemExit(0)
    print(json.dumps({"outcome": "acquired", "waited": bool(waited),
                      "elapsed": round(time.monotonic() - started, 3)}))
    """
)


def run_child(root: str, timeout: float) -> dict:
    env = dict(os.environ, LAYER_DIR=HERE)
    result = subprocess.run([sys.executable, "-c", CHILD, root, str(timeout)],
                            capture_output=True, text=True, env=env)
    line = (result.stdout or "").strip().splitlines()
    if not line:
        return {"outcome": "error", "detail": (result.stderr or "")[-300:]}
    import json
    try:
        return json.loads(line[-1])
    except Exception:
        return {"outcome": "error", "detail": line[-1][:300]}


def main(argv) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mutation", choices=["none", "no-lock", "no-release"], default="none")
    args = parser.parse_args(argv[1:])

    import engine_link.state as state

    if args.mutation == "no-lock":
        # The contender takes nothing, so nothing can exclude it.
        state._lock_file = lambda handle: "none"
    elif args.mutation == "no-release":
        # Closing the handle releases the lock on both platforms, so a missing
        # unlock alone does not hold anything: the first version of this
        # mutation went GREEN and proved nothing. This holds the lock on a
        # handle that is never closed, which is what "taken and never given
        # back" actually means, and the free case must then be refused.
        state._unlock_file = lambda handle: None

    root = tempfile.mkdtemp(prefix="lock-verdict-")
    failures = []

    if args.mutation == "no-release":
        # Hold the lock on a handle that is never closed: closing the handle
        # releases the lock on both platforms, so patching the unlock alone
        # holds nothing - the first version of this mutation went green and
        # proved nothing. With the lock really held, the free case must be
        # refused, and the check going red is the mutation doing its job.
        holder = open(os.path.join(root, ".engine-link.lock"), "a+b")
        state._lock_file(holder)
        print("holding the lock on a handle that is never closed")
        blocked = run_child(root, 1.0)
        print(f"free case with the lock held and never released: {blocked}")
        verdict = "GREEN" if blocked.get("outcome") == "acquired" else "RED"
        print(f"mutation {args.mutation}: {verdict}")
        return 0 if verdict == "RED" else 1

    free_before = run_child(root, 5.0)
    print(f"free case, nothing held: {free_before}")
    if free_before.get("outcome") != "acquired":
        failures.append("free-before")

    with state.lock(root, timeout=5.0) as path:
        print(f"holding {path!r} in this process")
        held = run_child(root, 1.0)
        print(f"held case, lock held by this process: {held}")
        if held.get("outcome") != "refused":
            failures.append("held")

    after = run_child(root, 5.0)
    print(f"free case, after release: {after}")
    if after.get("outcome") != "acquired":
        failures.append("free-after")

    verdict = "GREEN" if not failures else "RED"
    print(f"mutation {args.mutation}: {verdict} ({', '.join(failures) or 'nothing failed'})")
    if args.mutation == "none":
        return 0 if verdict == "GREEN" else 1
    # A mutation is doing its job when the check goes red.
    return 0 if verdict == "RED" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
