"""Which build measured the audit table, beside which build this machine is.

A package publishes costs only for rows measured on its own build, so a table
measured elsewhere answers with no costs and live false. That makes one question
decisive: was the table in front of us measured on this machine?

It prints, side by side, the identity stored in the audit table, the identity
stored in the audit the package shipped, and the identity computed here from
this machine's ffmpeg. Equal stored and computed means the table was measured
here; different means the rows describe another build.

    python ../.github/scripts/formats_build_identity.py        # from formats-engine
"""
from __future__ import annotations

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PACKAGE = os.path.abspath(os.path.join(HERE, "..", "..", "formats-engine"))
sys.path.insert(0, PACKAGE)


def stored_identity(path: str) -> str:
    if not path or not os.path.exists(path):
        return "(no file)"
    try:
        with open(path, encoding="utf-8") as handle:
            payload = json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        return f"(unreadable: {exc})"
    build = payload.get("build") or {}
    identity = build.get("identity")
    version = build.get("version")
    return f"{identity} (version {version})" if identity else f"(none stored; version {version})"


def main() -> int:
    from formats_engine.ffmpeg import build_identity, locate

    here = stored_identity(os.path.join(PACKAGE, "data", "audit.json"))
    shipped_path = os.path.join(os.environ.get("RUNNER_TEMP", ""), "builder-audit.json")
    shipped = stored_identity(shipped_path)
    computed = build_identity(locate())
    print("build identity, side by side")
    print(f"  this runner's audit  data/audit.json          {here}")
    print(f"  the audit it shipped builder-audit.json       {shipped}")
    print(f"  computed on this machine                      {computed}")
    runner_id = here.split(" ")[0]
    shipped_id = shipped.split(" ")[0]
    print(f"  the runner's table was measured here:         {runner_id == computed}")
    print(f"  the shipped table was measured here:          {shipped_id == computed}")
    if runner_id != computed:
        print("  the rows in the runner's table describe another build, so a green "
              "from them would not be a green for this machine")
    try:
        from formats_engine import api
        engine = api.Engine.load(
            capability_path=os.path.join(PACKAGE, "data", "capability.json"),
            audit_path=os.path.join(PACKAGE, "data", "audit.json"),
        )
        print(f"  engine.build_identity                         {engine.build_identity}")
        print(f"  rows in the table {len(engine.audit)}: measured here "
              f"{len(engine.local_rows)}, measured elsewhere {len(engine.foreign_rows)}, "
              f"live {engine.live}")
    except Exception as exc:  # the engine refusing is itself the answer, not a crash
        print(f"  the engine did not load: {type(exc).__name__}: {exc}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
