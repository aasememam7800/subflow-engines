"""Print what an audit shard measured, and name every container that did not verify.

The audit writes one row per attempt. The counts alone say a build failed
somewhere; the row's own `detail` says where. This prints both, so a surprising
audit can be read straight out of the job log instead of out of an artifact
download.

It exits 0 even when containers failed: which containers a given FFmpeg build
can write is data the engine exists to measure, not a test result. The test
suite is what decides whether a run passes.
"""
from __future__ import annotations

import json
import sys


def main(path: str) -> int:
    with open(path, encoding="utf-8") as fh:
        doc = json.load(fh)
    rows = doc.get("results", [])
    build = doc.get("build") or {}
    print(f"build: {build.get('version') or build}")
    print(f"attempts: {len(rows)}  summary: {doc.get('summary')}")
    bad = [r for r in rows if r.get("status") != "verified"]
    if not bad:
        print("every attempt verified")
        return 0
    print(f"{len(bad)} container(s) did not verify:")
    for row in sorted(bad, key=lambda r: (str(r.get("status")), str(r.get("muxer")))):
        detail = " ".join(str(row.get("detail") or "").split())[:200]
        print(f"  {str(row.get('status')):<18} {str(row.get('muxer')):<16} "
              f"{str(row.get('intent')):<7} {detail}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "data/audit-win-part-0.json"))
