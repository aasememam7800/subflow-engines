"""Which of the three conditions behind "the file was replaced" actually fired?

The layer reports one code and one sentence for three different findings
(engine_link/run.py, 1.3.14):

  (a) os.stat on the name failed after the read                     line 628
  (b) the size after the read differs from the bytes read           line 628
  (c) the (st_dev, st_ino) pair moved between descriptor and name   line 634

A log that said which one fired would say what to fix. This runs a real job
through the layer, then replays the layer's own read on the file it wrote, with
the numbers printed instead of the verdict: the size the engine claimed, the
bytes actually read, the size seen after, both identity pairs, and then whether
the name settles or keeps changing.

The numbers are taken in the failing window, not after it. The probe replaces
the layer's own read for the duration of one job, does the instrumented
sequence at the instant the layer asks for the file, and then hands the file to
the layer's real read. A probe that ran two seconds later would report a settled
file and "no conditions", which is indistinguishable from a platform where the
defect does not exist.

The interposition is not free: it reads the file before the layer does, which
takes milliseconds, and that delay can itself let a write that was still landing
finish. So the job's status under instrumentation is printed beside the numbers,
and a job that goes green here does not mean the defect is absent - it means the
probe stood in the window and the window closed.

This is instrumentation. It does not fail the job; it prints what it saw.

Usage, from the engine-link directory:
    python ../.github/scripts/engine_link_read_window.py --media path/to/video.mp4
"""
from __future__ import annotations

import argparse
import os
import sys
import time

HERE = os.getcwd()
sys.path.insert(0, HERE)


def identity(info):
    if info is None:
        return None
    device = getattr(info, "st_dev", 0) or 0
    inode = getattr(info, "st_ino", 0) or 0
    return (device, inode) if device and inode else None


def instrument(path: str) -> None:
    print(f"--- replaying the layer's read on {path!r}")
    try:
        before = os.stat(path)
    except OSError as exc:
        print(f"    stat before the read failed: {exc}")
        return
    print(f"    stat before:  st_dev={before.st_dev} st_ino={before.st_ino} st_size={before.st_size}")
    try:
        descriptor = os.open(os.path.realpath(path), os.O_RDONLY | getattr(os, "O_BINARY", 0))
    except OSError as exc:
        print(f"    open failed: {exc}")
        return
    read = 0
    try:
        held = os.fstat(descriptor)
        while True:
            block = os.read(descriptor, 1 << 20)
            if not block:
                break
            read += len(block)
    finally:
        os.close(descriptor)
    print(f"    fstat:        st_dev={held.st_dev} st_ino={held.st_ino} st_size={held.st_size}")
    print(f"    bytes read:   {read}")
    try:
        after = os.stat(path)
    except OSError as exc:
        print(f"    (a) stat after the read FAILED: {exc}  -> this is the condition that fired")
        return
    print(f"    stat after:   st_dev={after.st_dev} st_ino={after.st_ino} st_size={after.st_size}")
    here, there = identity(held), identity(after)
    conditions = []
    if after.st_size != read:
        conditions.append(f"(b) size after ({after.st_size}) differs from bytes read ({read})"
                          + (" - the file grew under the read" if after.st_size > read
                             else " - the name now holds something smaller"))
    if here is not None and there is not None and here != there:
        conditions.append(f"(c) identity moved: descriptor {here} vs name {there}")
    print("    conditions that would fire: " + (", ".join(conditions) if conditions else "none"))

    # Did the name settle, or is it still moving? A file that changed once and
    # then stopped is an engine finishing its write; one that keeps changing is
    # something wrong, and a retry that cannot tell them apart hides the second.
    seen = []
    # Half a second, not two: this runs inside the layer's own read, so every
    # millisecond here is a millisecond the layer is held back and a write that
    # was still landing gets to finish. Long enough to see a change, short
    # enough to keep the interposition honest.
    deadline = time.monotonic() + 0.5
    while time.monotonic() < deadline:
        try:
            row = os.stat(path)
            seen.append((identity(row), row.st_size))
        except OSError as exc:
            seen.append(("stat failed", str(exc)))
        time.sleep(0.05)
    distinct = []
    for row in seen:
        if row not in distinct:
            distinct.append(row)
    print(f"    the name over 0.5s at 50ms: {len(seen)} looks, {len(distinct)} distinct "
          f"{'(settled)' if len(distinct) == 1 else '(still changing)'}")
    for row in distinct[:5]:
        print(f"      {row}")


def interpose() -> None:
    """Take the numbers at the instant the layer asks for a file."""

    from engine_link import run as layer_run

    original = layer_run._read_descriptor

    def instrumented(path: str, parse: bool, **kwargs):
        print(f"=== the layer is about to read {path!r}")
        instrument(path)
        # 1.3.15 takes an attempts keyword, and the wrapper must pass through
        # whatever it is given rather than assuming the 1.3.14 signature.
        result, body = original(path, parse, **kwargs)
        print(f"    the layer's verdict on that read: {result}")
        return result, body

    layer_run._read_descriptor = instrumented


def main(argv) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--media", required=True)
    args = parser.parse_args(argv[1:])

    from engine_link import EngineLink, Request
    from engine_link.brand import Brand
    from engine_link import run as layer_run

    raw = os.environ.get("ENGINE_LINK_ENGINES", "")
    dirs = [part for part in raw.split(os.pathsep) if part]
    state = os.path.join(os.environ.get("RUNNER_TEMP", HERE), "engine-link-read-window")
    os.makedirs(state, exist_ok=True)
    link = EngineLink(engine_dirs=dirs, state_root=state, brand=Brand("Window"))
    link.discover()
    interpose()

    for handle in list(getattr(link, "handles", []) or []):
        capability = handle.capability(live=True)
        operations = capability.get("operations") if isinstance(capability, dict) else getattr(capability, "operations", None)
        names = ([row.id for row in (operations or []) if getattr(row, "available", True)]
                 if not isinstance(operations, dict)
                 else [name for name, row in operations.items()
                       if (row.get("available") if isinstance(row, dict) else True)])
        if not names:
            continue
        request = Request(names[0], {"media": args.media},
                          output_base=os.path.join(state, "out", handle.engine_id))
        try:
            plan = link.route(request)
            outcome = link.run(plan)
        except Exception as exc:                  # noqa: BLE001 - evidence
            print(f"{handle.engine_id}: route/run raised {type(exc).__name__}: {exc}")
            continue
        record = outcome.as_dict() if hasattr(outcome, "as_dict") else dict(outcome)
        print(f"=== {handle.engine_id} {names[0]}: status={record.get('status')!r} "
              f"name_check={record.get('name_check')!r}")
        for row in record.get("errors") or []:
            print(f"    error: {row}")
        for output in record.get("outputs") or []:
            path = output.get("path") if isinstance(output, dict) else getattr(output, "path", None)
            claimed = output.get("size_bytes") if isinstance(output, dict) else getattr(output, "size_bytes", None)
            attempts = output.get("read_attempts") if isinstance(output, dict) else getattr(output, "read_attempts", None)
            print(f"    read_attempts from the record: {attempts!r}")
            print(f"    output kind={(output.get('kind') if isinstance(output, dict) else getattr(output, 'kind', None))!r} "
                  f"claimed_size={claimed!r} path={path!r}")
            if path and os.path.exists(path):
                # After the fact, for the settled-file control only: the
                # numbers that decide anything were taken by the interposition.
                verdict, _body = layer_run._read_descriptor(path, parse=False)
                print(f"    the same file after the job, for the control: {verdict}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
