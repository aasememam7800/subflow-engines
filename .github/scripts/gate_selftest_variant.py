"""The one gate self-test variant that does not answer as expected on Windows.

The gate's own self-test builds one deliberately broken variant per check and
requires each variant to fail its own check and nothing else. On Windows one
row comes back NO: c16-output-directory is built to fail c16_output_slots alone
and on this platform a directory's size_bytes is zero, which the gate reports
as "not a regular file" - the row the gate's author needs in order to tell a
Windows-hostile fixture from a platform-dependent check. This runs the gate
against that single variant and prints every check by field.

The contract set is an argument, read by the job from the layer. Judging a 1.4
fixture against a 1.3 set made c02_required_fields fail beside the check under
test, so the row read as two defects when it was one missing argument.

Run from the conformance directory, where the gate is importable.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile

VARIANT = "c16-output-directory"


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    versions = "1.3"
    implemented = None
    if "--contract-versions" in argv:
        versions = argv[argv.index("--contract-versions") + 1]
    if "--implemented-version" in argv:
        implemented = argv[argv.index("--implemented-version") + 1]
    sys.path.insert(0, os.getcwd())
    from conformance.fixtures import build as fixtures

    # Under the gate's own directory and relative, because the gate splits
    # --engine on the FIRST colon and an absolute Windows path would be split at
    # its drive letter: "D:\\a\\..." becomes the engine "D" and the rest.
    work = os.path.join(os.getcwd(), "out", "variant")
    os.makedirs(work, exist_ok=True)
    made = fixtures.build(work)
    relative = os.path.relpath(work, os.getcwd())
    paths = {row["id"]: row["path"] for row in made if isinstance(row, dict)}
    if VARIANT not in paths:
        print(f"{VARIANT}: the gate's fixtures do not build a variant by that name")
        return 1
    # The number behind the row: the variant declares size_bytes as what the OS
    # reports for a directory, which is a block multiple on Linux and zero on
    # Windows. Printing it here means a change in the finding carries the number
    # that caused it instead of being inferred from which check went red.
    probe_dir = os.path.join(work, "a-directory")
    os.makedirs(probe_dir, exist_ok=True)
    probe_file = os.path.join(work, "a-file")
    with open(probe_file, "wb") as handle:
        handle.write(b"x" * 44)
    print(f"{VARIANT}: size_bytes of the variant is os.path.getsize of a DIRECTORY.")
    print(f"{VARIANT}:   a directory here: {os.path.getsize(probe_dir)} bytes "
          f"({'a block multiple on Linux' if os.name != 'nt' else 'zero on Windows, which is the anomaly this row is about'})")
    print(f"{VARIANT}:   a 44-byte file here: {os.path.getsize(probe_file)} bytes "
          f"(for contrast: a regular file reports its own length on both platforms)")
    print(f"{VARIANT}: fixture at {paths[VARIANT]!r}")
    with open(os.path.join(paths[VARIANT], "mutation.json"), encoding="utf-8") as fh:
        print(f"{VARIANT}: mutation {json.dumps(json.load(fh), ensure_ascii=False)}")

    # The gate is run through its own command line, the same way the job runs it,
    # so this cannot drift from what the job does. The contract set is passed in
    # by the job from the layer: the fixture declares the contract this gate
    # judges, and judging it against an older set made c02 fail as well as the
    # check under test, which reads as two defects and is one missing argument. 1.3.5 asks a module called
    # `link` for the contract set; this repository carries the layer as
    # engine_link, whose link.py uses relative imports and cannot be imported as
    # a top-level `link`, so the set is told to the gate and its source line says
    # the layer was not consulted.
    report_path = os.path.join(work, "variant-report.json")
    done = subprocess.run([sys.executable, "-m", "conformance", "run",
                           "--engine",
                           os.path.join(relative, VARIANT) + ":variant",
                           "--contract-versions", versions,
                           *(("--implemented-version", implemented)
                             if implemented else ()),
                           "--json-out", report_path,
                           "--md-out", os.path.join(work, "variant-report.md")],
                          capture_output=True, text=True, errors="replace")
    print(f"{VARIANT}: gate exit {done.returncode}")
    if not os.path.exists(report_path):
        print(f"{VARIANT}: the gate wrote no report")
        print((done.stdout or "")[-800:])
        print((done.stderr or "")[-800:])
        return 1
    with open(report_path, encoding="utf-8") as fh:
        payload = json.load(fh)
    print(f"{VARIANT}: contract source "
          + json.dumps((payload.get("contract") or {}).get("source")))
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
    print(f"{VARIANT}: expected exactly ['c16_output_slots'] and c09_run_result passing")
    return 0 if sorted(set(failed)) == ["c16_output_slots"] else 1


if __name__ == "__main__":
    sys.exit(main())
