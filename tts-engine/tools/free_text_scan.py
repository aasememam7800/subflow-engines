"""Find prose where the contract allows only a record.

Contract 1.4 closes the list of fields that may carry free text: it is
`contract-free-text.json`, shipped here and referenced by hash in the contract. Every
string in the manifest, the capability answer and the run result outside those fields
must be an identifier, a number, a path, a code, or a value from a closed vocabulary.

A finding is a work item rather than a verdict. It is resolved one of two ways: the
string becomes a code or a value, or the field joins the list with a stated reason,
which is a contract change.

Run: python3 tools/free_text_scan.py [--json]
"""
import json
import os
import re
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from tts_engine import contract  # noqa: E402

WORD = re.compile(r"[A-Za-z][A-Za-z'\-]*")
MIN_WORDS = 3


def load_list(path=None):
    path = path or os.path.join(ROOT, "contract-free-text.json")
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    return set(data["fields"]), {t.lower() for t in data["tokens"]["values"]}


def walk_strings(node, path="$"):
    if isinstance(node, dict):
        for key, value in node.items():
            yield from walk_strings(value, f"{path}.{key}")
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from walk_strings(value, f"{path}[{index}]")
    elif isinstance(node, str):
        yield path, node


def scan(node, allowed_fields, allowed_tokens, where):
    findings = []
    for path, text in walk_strings(node):
        field = re.sub(r"\[\d+\]$", "", path).split(".")[-1]
        if field in allowed_fields:
            continue
        if " " not in text.strip():
            # No space, no sentence: a path, an identifier, a value. A record is what the
            # contract asks for, and this is one.
            continue
        words = WORD.findall(text)
        if len(words) < MIN_WORDS:
            continue
        if all(word.lower() in allowed_tokens for word in words):
            continue
        findings.append({"where": where, "path": path, "field": field, "text": text})
    return findings


def a_run_result():
    """One real run, because the run result is where most of the prose would live."""
    work = tempfile.mkdtemp(prefix="scan-")
    src = os.path.join(work, "in.srt")
    with open(src, "w", encoding="utf-8") as fh:
        fh.write("1\n00:00:00,300 --> 00:00:02,000\nhello there, this is a scan.\n")
    engine = contract.Engine(state_path=os.path.join(work, "state.json"))
    return engine.run({"job_id": "scan", "operation": "dub",
                       "inputs": [{"kind": "subtitles", "path": src}],
                       "options": {"provider": "tone", "text_language": "en",
                                   "languages": [{"tag": "en", "voice": "tone-en"}]},
                       "outputs_dir": os.path.join(work, "out")})


def main() -> int:
    allowed_fields, allowed_tokens = load_list()
    engine = contract.Engine(state_path=os.path.join(tempfile.mkdtemp(), "state.json"))
    findings = []
    findings += scan(engine.build_manifest(), allowed_fields, allowed_tokens, "manifest")
    findings += scan(engine.capabilities(live=False), allowed_fields, allowed_tokens,
                     "capabilities")
    findings += scan(a_run_result(), allowed_fields, allowed_tokens, "run")
    if "--json" in sys.argv:
        print(json.dumps(findings, indent=2, ensure_ascii=False))
    else:
        print(f"{len(findings)} finding(s)")
        for finding in findings:
            print(f"  {finding['where']} {finding['path']}: {finding['text'][:100]}")
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
