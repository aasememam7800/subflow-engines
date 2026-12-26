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
    failures = getattr(link, "failures", None)
    print(f"failures: {failures!r}")
    if isinstance(failures, list):
        for row in failures:
            print(f"  failure: {row!r}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
