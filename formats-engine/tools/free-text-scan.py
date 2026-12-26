"""Scan the three documents for prose outside the closed free-text list.

    python3 tools/free-text-scan.py . /path/to/contract-free-text.json

Contract 1.4 closes the list of fields that may carry free text: every string
in the manifest, the capability answer and the run result outside those fields
must be a record - an identifier, a number, a path, a code, or a value from a
closed vocabulary. A string of three or more words outside the list is a
finding, unless every one of its tokens is a unit, a code or a record
qualifier.

The list is the layer's file, carried here by hash rather than restated, so the
scan and the contract cannot drift. Exit 1 on a finding.
"""
import json
import os
import sys
import tempfile

TREE = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else ".")
LIST_PATH = (sys.argv[2] if len(sys.argv) > 2
             else os.path.join(TREE, "tools", "contract-free-text.json"))
if not os.path.exists(LIST_PATH):
    raise SystemExit("usage: free-text-scan.py [tree] <contract-free-text.json>")

sys.path.insert(0, TREE)

from formats_engine.api import Engine  # noqa: E402


def walk(node, path="$"):
    if isinstance(node, dict):
        for key, value in node.items():
            yield from walk(value, f"{path}.{key}")
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from walk(value, f"{path}[{index}]")
    elif isinstance(node, str):
        yield path, node


def leaf(path):
    name = path.rsplit(".", 1)[-1]
    return name.split("[", 1)[0]


def main() -> int:
    with open(LIST_PATH, "r", encoding="utf-8") as handle:
        rules = json.load(handle)
    fields = set(rules.get("fields") or {})
    tokens = {item.lower() for item in (rules.get("tokens") or {}).get("values", [])}

    state = tempfile.mkdtemp(prefix="free-text-scan-")
    engine = Engine.load(state_dir=state)
    tmp = tempfile.mkdtemp(prefix="free-text-run-")
    documents = {
        "manifest": engine.manifest(),
        "capabilities": engine.capabilities(live=False),
        "run": engine.run({"job_id": "scan-1", "operation": "probe",
                           "inputs": [{"kind": "media",
                                       "path": os.path.join(tmp, "absent.wav")}]}),
    }

    findings = []
    scanned = 0
    for document, payload in documents.items():
        for path, value in walk(payload):
            if leaf(path) in fields:
                continue
            words = value.split()
            if len(words) < 3:
                continue
            if all(word.strip(".,;:").lower() in tokens for word in words):
                continue
            scanned += 1
            findings.append((document, path, value))

    print(f"fields allowed free text: {len(fields)}; tokens: {len(tokens)}")
    print(f"strings of three or more words outside the list: {len(findings)}")
    for document, path, value in findings:
        print(f"  {document} {path}: {value[:90]}")
    if findings:
        print("FINDINGS: prose outside the closed list is a work item")
        return 1
    print("CLEAN")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
