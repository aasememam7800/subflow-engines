"""The language matrix: every declared language, read through run(), scored.

    python3 tools/bench_languages.py

Per language: three timed reads of the clean line (median and range for cost),
and one read of each condition (clean, small, dark, outlined) scored against the
known text with normalised CER. Writes reports/bench_lang_<tag>.json for each
language and reports/bench_languages.json for the whole matrix.
"""
from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path

try:  # run as a script (tools/ is sys.path[0]) or imported as tools.<name>
    from _stamp import stamp  # noqa: E402
except ImportError:  # pragma: no cover - the import path decides
    from tools._stamp import stamp  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

CORPUS = ROOT / ".cache" / "corpus9"
CONDITIONS = ("clean", "small", "dark", "outlined")
SCRIPT_OF = {"ar": "arabic", "en": "latin", "fr": "french", "de": "german",
             "tr": "turkish", "ko": "korean", "ja": "japanese", "es": "spanish",
             "zh-Hans": "chinese"}


def _read(engine, item, tag, work, job_id):
    started = time.monotonic()
    out = work / job_id
    result = engine.run({"job_id": job_id, "operation": "read",
                         "inputs": [{"path": str(ROOT / item["file"])}],
                         "options": {"lang": tag},
                         "outputs_dir": str(out)},
                        progress=lambda event: None, cancel=lambda: False)
    elapsed = round((time.monotonic() - started) * 1000, 1)
    text = ""
    if result["status"] == "ok":
        # the file the engine SAYS it wrote, not a guessed name: out/out.json is a
        # convention this tool invented, and a read that failed or an engine that
        # names its output after the job turned into a FileNotFoundError that blamed
        # the file rather than the read
        structured = next((entry for entry in result.get("outputs") or []
                           if entry.get("kind") == "structured"), None)
        if not structured:
            raise SystemExit(f"a read of {item['file']} returned ok and declared no "
                             f"structured output: {result.get('outputs')}")
        document = json.loads(Path(structured["path"]).read_text(encoding="utf-8"))
        text = document["text"]
    return {"ms": elapsed, "status": result["status"], "text": text,
            "errors": result["errors"]}


def main(argv=None) -> int:
    from ocr_engine import OcrEngine
    from ocr_engine.text import normalized_cer

    manifest = json.loads((CORPUS / "manifest.json").read_text(encoding="utf-8"))
    by_script = {}
    for item in manifest:
        by_script.setdefault(item["script"], {})[item["condition"]] = item

    work = Path(tempfile.mkdtemp(prefix="bench-lang-"))
    engine = OcrEngine(state_path=str(work / "state" / "state.json"))
    matrix = []
    for tag, script in SCRIPT_OF.items():
        items = by_script[script]
        timed = [_read(engine, items["clean"], tag, work, f"{tag}-t{index}")
                 for index in range(3)]
        ms = sorted(row["ms"] for row in timed if row["status"] == "ok")
        scored = {}
        for condition in CONDITIONS:
            item = items.get(condition)
            if not item:
                continue
            row = (timed[0] if condition == "clean" else
                   _read(engine, item, tag, work, f"{tag}-{condition}"))
            scored[condition] = {
                "file": item["name"],
                "reference": item["text"],
                "text": row["text"],
                "status": row["status"],
                "cer": round(normalized_cer(item["text"], row["text"]), 4)
                if row["status"] == "ok" else None,
            }
        cers = [row["cer"] for row in scored.values() if row["cer"] is not None]
        document = {"language": tag, "script": script,
                    "cost": {"values": ms, "n": len(ms),
                             "median": ms[len(ms) // 2] if ms else None,
                             "range": {"low": ms[0], "high": ms[-1]} if ms else None},
                    "quality": {"conditions": scored,
                                "cer_values": cers,
                                "worst": max(cers) if cers else None,
                                "median": (sorted(cers)[len(cers) // 2]
                                           if cers else None)},
                    "timed": timed}
        document.update(stamp())
        (ROOT / "reports" / f"bench_lang_{tag}.json").write_text(
            json.dumps(document, ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8")
        matrix.append({"language": tag, "script": script,
                       "median_ms": document["cost"]["median"],
                       "range_ms": document["cost"]["range"],
                       "n": len(ms),
                       "cer_by_condition": {k: v["cer"] for k, v in scored.items()},
                       "worst_cer": document["quality"]["worst"]})
        print(f"{tag:8s} ms {document['cost']['median']} "
              f"cer {document['quality']['worst']} {json.dumps({k: v['cer'] for k, v in scored.items()})}",
              flush=True)
    (ROOT / "reports" / "bench_languages.json").write_text(
        json.dumps({"corpus": ".cache/corpus9", "runs_per_language": 3,
                    "conditions": list(CONDITIONS), "rows": matrix},
                   ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
