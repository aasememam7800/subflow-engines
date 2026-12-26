"""The one gate self-test variant that does not answer as expected on Windows.

The gate's own self-test builds one deliberately broken variant per check and
requires each variant to fail its own check and nothing else. On Windows one
row comes back NO: c16-output-directory is built to fail c16_output_slots alone
and also fails c09_run_result. The self-test prints the row and not the finding
text for that case, so this runs the gate against that single variant and
prints both checks by field, which is what the gate's author needs to tell a
Windows-hostile fixture from a platform-dependent check.

Run from the conformance directory, where the gate is importable.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile

VARIANT = "c16-output-directory"


def main() -> int:
    sys.path.insert(0, os.getcwd())
    from conformance import runner
    from conformance.fixtures import build as fixtures

    work = tempfile.mkdtemp(prefix="gate-variant-")
    made = fixtures.build(work)
    paths = {row["id"]: row["path"] for row in made if isinstance(row, dict)}
    if VARIANT not in paths:
        print(f"{VARIANT}: the gate's fixtures do not build a variant by that name")
        return 1
    print(f"{VARIANT}: fixture at {paths[VARIANT]!r}")
    with open(os.path.join(paths[VARIANT], "mutation.json"), encoding="utf-8") as fh:
        print(f"{VARIANT}: mutation {json.dumps(json.load(fh), ensure_ascii=False)}")

    report = runner.run_gate([{"id": "variant", "path": paths[VARIANT]}],
                             absent=[], allow_network=False,
                             router_mode="correct", probe_timeout=300)
    payload = report.to_dict() if hasattr(report, "to_dict") else report
    failed = []
    for engine in payload.get("engines", []):
        for check in engine.get("checks", []):
            if check.get("status") != "fail":
                continue
            failed.append(check.get("id"))
            print(f"  {check.get('id')}: status fail")
            for finding in check.get("findings", [])[:4]:
                print(f"    field={finding.get('field')}")
                print(f"    expected={finding.get('expected')!r}")
                print(f"    found={finding.get('found')!r}")
    print(f"{VARIANT}: checks that failed: {sorted(set(failed))}")
    print(f"{VARIANT}: expected exactly ['c16_output_slots']")
    return 0 if sorted(set(failed)) == ["c16_output_slots"] else 1


if __name__ == "__main__":
    sys.exit(main())
