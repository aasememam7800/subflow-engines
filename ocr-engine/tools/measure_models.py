"""List the model files this tree ships, with their sizes and digests.

A model's size is a fact about the file on disk, not about the machine, but a row that
publishes it is still a row carrying a measurement - so it is taken by a tool that stamps
the run that took it, rather than left as a number a rebuild found lying in a report.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

try:
    from _stamp import stamp  # noqa: E402
except ImportError:  # imported as tools.measure_models
    from tools._stamp import stamp  # noqa: E402

from ocr_engine import const  # noqa: E402

MODELS = ROOT / "tessdata"


def _digest(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def main() -> int:
    models = {}
    for path in sorted(MODELS.glob("*.traineddata")):
        models[path.stem] = {"bytes": path.stat().st_size,
                             "mib": round(path.stat().st_size / (1024 * 1024), 2),
                             "sha256": _digest(path)}
    # the models the manifest declares, one per language: the set a person downloads
    declared = sorted({row["model"].split("+")[0] for row in const.LANGUAGES})
    document = {
        "models": models,
        "core_languages": declared,
        "extras": sorted(set(models) - set(declared)),
        "core_total_mib": round(sum(models[m]["mib"] for m in declared if m in models), 2),
        "all_total_mib": round(sum(row["mib"] for row in models.values()), 2),
        "sample": "one line per model file in tessdata/, sized on disk",
        **stamp(),
    }
    target = ROOT / "reports" / "models.json"
    target.write_text(json.dumps(document, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"models": len(models), "core": declared,
                      "core_total_mib": document["core_total_mib"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
