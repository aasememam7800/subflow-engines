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
    print("run result outputs:", json.dumps(result.get("outputs")))
    for variant in run.get("variants") or []:
        got = (variant.get("result") or {}).get("outputs")
        print(f"run({variant.get('kind')}) outputs:", json.dumps(got))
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
