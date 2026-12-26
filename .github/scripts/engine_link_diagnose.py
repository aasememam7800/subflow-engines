"""Load the three engine packages the way the app does, and print why each failed.

The layer's own suite asserts that all three load, and when one does not the
assertion stops before the reason is printed. This asks the layer directly and
prints, for each package directory: the handle if it loaded, or the failure the
layer recorded, verbatim.

Run from the engine-link directory with ENGINE_LINK_ENGINES set to the three
package directories.
"""
from __future__ import annotations

import os
import sys

HERE = os.getcwd()
sys.path.insert(0, HERE)


def main() -> int:
    raw = os.environ.get("ENGINE_LINK_ENGINES", "")
    dirs = [part for part in raw.split(os.pathsep) if part]
    print(f"engine directories given: {len(dirs)}")
    for path in dirs:
        exists = os.path.isdir(path)
        entries = sorted(os.listdir(path))[:8] if exists else []
        print(f"  {path!r} exists={exists} entries={entries}")
        manifest = os.path.join(path, "manifest.json")
        print(f"    manifest.json there: {os.path.isfile(manifest)}")

    from engine_link import EngineLink
    from engine_link.brand import Brand

    state = os.path.join(os.environ.get("RUNNER_TEMP", HERE), "engine-link-diagnose")
    os.makedirs(state, exist_ok=True)
    link = EngineLink(engine_dirs=dirs, state_root=state, brand=Brand("Diagnose"))
    try:
        link.discover()
    except Exception as exc:                      # noqa: BLE001 - evidence
        print(f"discover() raised {type(exc).__name__}: {exc}")
        return 1
    handles = list(getattr(link, "handles", []) or [])
    print(f"handles: {[(h.engine_id, h.kind) for h in handles]}")
    # What each package declares its kind to be, beside what the layer read.
    # A disagreement here is a contract question, not an identity bug.
    import json
    for path in dirs:
        manifest = os.path.join(path, "manifest.json")
        declared = None
        if os.path.isfile(manifest):
            try:
                with open(manifest, encoding="utf-8") as handle:
                    declared = json.load(handle).get("kind")
            except Exception as exc:              # noqa: BLE001 - evidence
                declared = f"unreadable: {type(exc).__name__}: {exc}"
        read = [h.kind for h in handles if os.path.abspath(h.directory) == os.path.abspath(path)]
        print(f"manifest kind: declared {declared!r} as the package writes it, "
              f"read {read!r} by the layer, directory {os.path.basename(path)!r}")
    for handle in handles:
        # Both answers, because they are different questions: live=False is the
        # snapshot the package shipped, measured wherever it was built, and
        # live=True is this machine answering now. Printing only the snapshot
        # said 'convert unavailable' on a runner where nothing had been asked.
        for live in (False, True):
            try:
                capability = handle.capability(live=live)
            except Exception as exc:              # noqa: BLE001 - evidence
                print(f"capability(live={live}) for {handle.engine_id!r} raised "
                      f"{type(exc).__name__}: {exc}")
                continue
            if isinstance(capability, dict):
                operations = capability.get("operations")
            else:
                operations = getattr(capability, "operations", None)
            names = sorted(operations) if isinstance(operations, dict) else operations
            source = "snapshot the package shipped" if not live else "this machine, asked now"
            print(f"operations from {source} for {handle.engine_id!r}: {names}")
        try:
            capability = handle.capability()
        except Exception as exc:                  # noqa: BLE001 - evidence
            print(f"capability for {handle.engine_id!r} raised {type(exc).__name__}: {exc}")
            continue
        operations = None
        if isinstance(capability, dict):
            operations = capability.get("operations")
        if operations is None:
            operations = getattr(capability, "operations", None)
        names = sorted(operations) if isinstance(operations, dict) else operations
        print(f"operations offered by {handle.engine_id!r}: {names}")
    # The four stat values on a real file, because the identity check turns on
    # whether the name and the descriptor agree, and on Windows they may both
    # be nonzero and still differ. Nothing here needs the layer.
    import tempfile
    probe_dir = tempfile.mkdtemp(prefix="stat-probe-")
    probe = os.path.join(probe_dir, "read-me.txt")
    with open(probe, "w", encoding="utf-8") as writer:
        writer.write("stat probe\n")
    with open(probe, "rb") as reader:
        descriptor = os.fstat(reader.fileno())
        named = os.stat(probe)
        print(f"stat probe: fstat st_dev={descriptor.st_dev} st_ino={descriptor.st_ino} | "
              f"stat st_dev={named.st_dev} st_ino={named.st_ino} | "
              f"st_dev equal={descriptor.st_dev == named.st_dev} "
              f"st_ino equal={descriptor.st_ino == named.st_ino} | "
              f"st_ino zero on the name={named.st_ino == 0} "
              f"st_ino zero on the descriptor={descriptor.st_ino == 0}")
    failures = getattr(link, "failures", None)
    print(f"failures: {failures!r}")
    if isinstance(failures, list):
        for row in failures:
            print(f"  failure: {row!r}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
