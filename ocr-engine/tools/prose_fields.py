"""List every field in the manifest that carries free text.

The contract allows free text only in the fields it names. This prints the rest, so
the comparison against that list is mechanical instead of a reading exercise.

    python3 tools/prose_fields.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def main() -> int:
    import tempfile

    from ocr_engine import create_engine

    state = Path(tempfile.mkdtemp(prefix="prose-")) / "state"
    manifest = create_engine(state_path=str(state)).manifest()
    found = []

    def walk(node, path):
        if isinstance(node, dict):
            for key, value in node.items():
                walk(value, f"{path}.{key}" if path else key)
        elif isinstance(node, list):
            for index, value in enumerate(node):
                walk(value, f"{path}[{index}]")
        elif isinstance(node, str) and len(node.split()) >= 3:
            found.append((path, node))

    walk(manifest, "")
    for path, text in found:
        print(f"{path}: {text[:90]}")
    print(f"{len(found)} field(s) carry free text")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
