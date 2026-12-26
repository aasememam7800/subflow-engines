"""Run one real job through the layer and print the numbers a test only asserts.

The suite reports "the file was replaced while it was being read" and "the layer
hashed different bytes from the ones on disk", and both of those are about a
file the layer produced and then looked at. A test that fails tells you the
verdict; this prints the inputs to it: the status, the name_check the layer
recorded, the lock mechanism it actually used, and the four stat values on every
file the run produced, taken the way the layer takes them.

Run from the engine-link directory with ENGINE_LINK_ENGINES set to the engine
directories, and pass a media file the engines can read:

    python ../.github/scripts/engine_link_run_probe.py --media path/to/video.mp4
"""
from __future__ import annotations

import argparse
import os
import sys

HERE = os.getcwd()
sys.path.insert(0, HERE)


def four_numbers(label: str, path: str) -> None:
    try:
        named = os.stat(path)
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0))
        try:
            held = os.fstat(descriptor)
        finally:
            os.close(descriptor)
    except Exception as exc:                      # noqa: BLE001 - evidence
        print(f"    stat on {label} raised {type(exc).__name__}: {exc}")
        return
    print(f"    {label}: stat st_dev={named.st_dev} st_ino={named.st_ino} st_size={named.st_size} | "
          f"fstat st_dev={held.st_dev} st_ino={held.st_ino} st_size={held.st_size} | "
          f"st_dev equal={named.st_dev == held.st_dev} st_ino equal={named.st_ino == held.st_ino} "
          f"size equal={named.st_size == held.st_size}")


def main(argv) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--media", required=True)
    args = parser.parse_args(argv[1:])

    from engine_link import EngineLink, Request
    from engine_link.brand import Brand

    raw = os.environ.get("ENGINE_LINK_ENGINES", "")
    dirs = [part for part in raw.split(os.pathsep) if part]
    state = os.path.join(os.environ.get("RUNNER_TEMP", HERE), "engine-link-run-probe")
    os.makedirs(state, exist_ok=True)
    link = EngineLink(engine_dirs=dirs, state_root=state, brand=Brand("Probe"))
    link.discover()
    handles = list(getattr(link, "handles", []) or [])
    print(f"media file: {args.media} exists={os.path.isfile(args.media)}")
    four_numbers("the input", args.media)

    for handle in handles:
        capability = handle.capability(live=True)
        operations = capability.get("operations") if isinstance(capability, dict) else getattr(capability, "operations", None)
        if isinstance(operations, dict):
            names = [name for name, row in operations.items()
                     if (row.get("available") if isinstance(row, dict) else True)]
        else:
            names = [row.id for row in (operations or []) if getattr(row, "available", True)]
        print(f"engine {handle.engine_id!r} offers: {names}")
        if not names:
            continue
        request = Request(names[0], {"media": args.media},
                          output_base=os.path.join(state, "out", handle.engine_id))
        try:
            plan = link.route(request)
            outcome = link.run(plan)
        except Exception as exc:                  # noqa: BLE001 - evidence
            print(f"  {handle.engine_id}: route/run raised {type(exc).__name__}: {exc}")
            continue
        record = outcome.as_dict() if hasattr(outcome, "as_dict") else dict(outcome)
        print(f"  {handle.engine_id}: status={record.get('status')!r} "
              f"name_check={record.get('name_check')!r} "
              f"lock_mechanism={record.get('lock_mechanism')!r}")
        for row in record.get("errors") or []:
            print(f"    error: {row}")
        for output in record.get("outputs") or []:
            path = output.get("path") if isinstance(output, dict) else getattr(output, "path", None)
            kind = output.get("kind") if isinstance(output, dict) else getattr(output, "kind", None)
            print(f"    output kind={kind!r} path={path!r}")
            if path and os.path.exists(path):
                four_numbers("the output", path)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
