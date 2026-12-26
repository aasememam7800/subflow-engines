"""Running one engine call where the layer can end it.

An engine is arbitrary code. A deadline the layer only forwards is not a
deadline: an engine that ignores the argument, never had one, or loops holds the
app's thread for good. So the call runs in a child process the layer owns, and
the layer holds the clock, the cancel flag and the kill.

The child gets everything it needs to build the engine again (its directory, the
entry the manifest named, the state location in the name that entry takes) and
one job. It sends progress events and one terminal message. The parent relays
progress, watches the deadline, and terminates the child when either the deadline
passes or a cancellation the child did not honour arrives.
"""

from __future__ import annotations

import importlib
import multiprocessing
import os
import sys
import time
import traceback

from . import binding


def _resolve(module, path: str):
    node = module
    for part in str(path).split("."):
        node = getattr(node, part)
    return node


def _child(conn, config: dict, job: dict, cancel_event) -> None:  # pragma: no cover
    """The child's whole life: build the engine, run the job, send what came back."""

    directory = config.get("engine_dir")
    if directory and directory not in sys.path:
        sys.path.insert(0, directory)
    try:
        module = importlib.import_module(str(config["module"]))
        factory = _resolve(module, str(config["factory"]))
        parameter = config.get("state_param")
        engine = factory(**{parameter: config["state_dir"]}) if parameter else factory()

        def progress(event):
            try:
                conn.send(("progress", event))
            except (OSError, ValueError):
                pass

        # The same tolerant call the layer uses everywhere: only the keywords
        # this engine's run actually accepts.
        result = binding.call_with(engine.run, positional=(job,), progress=progress,
                                   cancel=cancel_event.is_set)
        conn.send(("result", result))
    except BaseException as exc:                      # nothing escapes as a traceback
        try:
            conn.send(("error", f"{type(exc).__name__}: {exc}",
                       traceback.format_exc(limit=6)))
        except (OSError, ValueError):
            pass
    finally:
        try:
            conn.close()
        except OSError:
            pass


def run_in_worker(config: dict, job: dict, timeout: float | None = None,
                  cancel=None, progress=None) -> dict:
    """Run one job in a child process and return a tagged outcome.

    Returns `{"kind": "result"|"timeout"|"cancelled"|"error"|"died", ...}`.
    `progress` is called in this process, one event at a time, while the child
    runs.
    """

    started = time.monotonic()
    if timeout is not None:
        try:
            seconds = float(timeout)
        except (TypeError, ValueError):
            return {"kind": "timeout_invalid", "elapsed": 0.0,
                    "detail": f"a deadline of {timeout!r} is not a number of seconds"}
        if seconds != seconds or seconds <= 0:
            # Zero used to fall through `if timeout` as "no deadline", which is
            # the opposite of what a caller asking for zero wants.
            return {"kind": "timeout_invalid", "elapsed": 0.0,
                    "detail": f"a deadline of {timeout!r} seconds is not a deadline"}
    try:
        context = multiprocessing.get_context("spawn")
        parent, child = context.Pipe(duplex=False)
        cancel_event = context.Event()
        process = context.Process(target=_child, args=(child, config, job, cancel_event),
                                  daemon=True)
        process.start()
    except Exception as exc:                          # a child that cannot start
        return {"kind": "error", "detail": f"{type(exc).__name__}: {exc}",
                "elapsed": 0.0}
    child.close()

    deadline = started + float(timeout) if timeout is not None else None
    seen_cancel = False
    try:
        while True:
            if cancel is not None and not seen_cancel and _is_set(cancel):
                seen_cancel = True
                cancel_event.set()
            if parent.poll(0.02):
                try:
                    message = parent.recv()
                except EOFError:
                    message = ("died", process.exitcode)
                kind = message[0]
                payload = message[1] if len(message) > 1 else None
                extra = message[2] if len(message) > 2 else None
                if kind == "progress":
                    if progress is not None:
                        progress(payload)
                    continue
                elapsed = round(time.monotonic() - started, 3)
                if kind == "result" and seen_cancel:
                    # The engine returned a result after a cancellation was
                    # requested. Whatever it says, the person asked it to stop.
                    _stop(process)
                    return {"kind": "cancelled", "elapsed": elapsed,
                            "result": payload,
                            "detail": "the engine returned a result after cancellation "
                                      "was requested"}
                if kind == "result":
                    _stop(process)
                    return {"kind": "result", "result": payload, "elapsed": elapsed}
                if kind == "error":
                    _stop(process)
                    return {"kind": "error", "detail": payload, "trace": extra or "",
                            "elapsed": elapsed}
                _stop(process)
                return {"kind": "died", "detail": f"exit code {payload}",
                        "elapsed": elapsed}
            if deadline is not None and time.monotonic() > deadline:
                _stop(process)
                return {"kind": "timeout", "elapsed": round(time.monotonic() - started, 3),
                        "limit": float(timeout)}
            if seen_cancel and not process.is_alive() and not parent.poll(0):
                return {"kind": "cancelled", "elapsed": round(
                    time.monotonic() - started, 3),
                    "detail": "the engine stopped after cancellation"}
            if not process.is_alive() and not parent.poll(0):
                return {"kind": "died", "detail": f"exit code {process.exitcode}",
                        "elapsed": round(time.monotonic() - started, 3)}
    finally:
        try:
            parent.close()
        except OSError:
            pass


def _stop(process) -> None:
    """Terminate, then kill, so a hung child never outlives its deadline."""

    try:
        if process.is_alive():
            process.terminate()
            process.join(2.0)
        if process.is_alive():
            process.kill()
            process.join(2.0)
    except (OSError, ValueError, AttributeError):
        pass


def _is_set(cancel) -> bool:
    if cancel is None:
        return False
    is_set = getattr(cancel, "is_set", None)
    if callable(is_set):
        return bool(is_set())
    return bool(cancel()) if callable(cancel) else bool(cancel)
