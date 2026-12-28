"""Print the run result's outputs beside the outputs directory. Judges nothing.

On 2026-12-28 c17 skipped on windows-latest with "no output was available" while the same
bytes and the same gate judged four outputs on Linux, and nothing in the job could say which
side lost them: the probe's evidence is printed nowhere and dies with the runner. The two
failures have different consequences and look identical from outside.

An entry with no file is a harness or path problem. A file with no entry is the engine not
reporting what it wrote. Neither is the engine writing nothing.
"""
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))))
sys.path.insert(0, os.path.abspath("."))

from conformance import probe  # noqa: E402


def main(argv) -> int:
    path = argv[1] if len(argv) > 1 else ".cold/ocr-engine"
    engine_id = argv[2] if len(argv) > 2 else "ocr"
    evidence = probe.gather(path, engine_id, False, None)
    run = evidence.get("run") or {}
    job = run.get("job") or {}
    result = run.get("result") or {}
    def _describe(label, doc):
        doc = doc or {}
        print(f"{label} status:", json.dumps(doc.get("status")))
        print(f"{label} errors:", json.dumps(doc.get("errors")))
        print(f"{label} outputs:", json.dumps(doc.get("outputs")))
        print(f"{label} keys:", json.dumps(sorted(doc)[:14]))

    _describe("run result", result)
    for variant in run.get("variants") or []:
        _describe(f"run({variant.get('kind')})", variant.get("result"))
    # WHAT THE PROBE WAS GIVEN, AND WHETHER IT IS THERE. An empty outputs list beside an
    # empty directory has two readings and they have opposite consequences: a probe handed
    # media it does not have produces nothing and the skip is a fixture bound; a probe with
    # its inputs present that still writes nothing is the engine not delivering output on
    # this platform. Printed, not interpreted.
    inputs = job.get("inputs")
    print("probe inputs:", json.dumps(inputs))
    if isinstance(inputs, list):
        for entry in inputs:
            if isinstance(entry, dict):
                given = entry.get("path")
                exists = os.path.exists(given) if isinstance(given, str) else False
                size = (os.path.getsize(given) if exists and os.path.isfile(given) else "")
                print(f"  input {entry.get('kind')!r}: {given!r} exists={exists} size={size}")
    for key in ("input", "source", "media"):
        if key in job:
            given = job.get(key)
            print(f"  job[{key!r}]: {given!r} exists="
                  f"{os.path.exists(given) if isinstance(given, str) else False}")
    directory = job.get("outputs_dir")
    print("outputs_dir:", directory)
    if directory and os.path.isdir(directory):
        for name in sorted(os.listdir(directory)):
            full = os.path.join(directory, name)
            size = os.path.getsize(full) if os.path.isfile(full) else "<dir>"
            print("  on disk:", name, size)
    else:
        print("  on disk: the outputs directory does not exist")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
