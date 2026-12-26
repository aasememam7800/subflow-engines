"""Three checks on the read path, with the gate's own machinery for the third.

    python tools/read_check.py --image .cache/corpus/arabic_0_clean.png \
        --gate /workspace/gate-1.0.5/conformance-gate

1. a real Arabic image: read, two files written, both read back and parsed,
   verified true only because the readback parsed;
2. an input that is not an image: a named error code, never a library exception;
3. the gate's corruption test: the same image job run again while the gate's own
   Corrupter truncates each file as it appears, so verified must be false.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def show(label: str, value) -> None:
    print(f"-- {label}")
    print(json.dumps(value, ensure_ascii=False, indent=1))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--image", default=".cache/corpus/arabic_0_clean.png")
    parser.add_argument("--lang", default="ar")
    parser.add_argument("--gate", default="/workspace/gate-1.0.5/conformance-gate")
    parser.add_argument("--work", default="/tmp/read-check")
    args = parser.parse_args(argv)

    from ocr_engine import OcrEngine

    image = str((ROOT / args.image).resolve()) if not os.path.isabs(args.image) else args.image
    work = Path(args.work)
    work.mkdir(parents=True, exist_ok=True)
    engine = OcrEngine(state_path=str(work / "state" / "state.json"))

    job = {"job_id": "read-1", "operation": "read",
           "inputs": [{"path": image}], "options": {"lang": args.lang},
           "outputs_dir": str(work / "out")}
    result = engine.run(job, progress=lambda event: None, cancel=lambda: False)
    show("1. a real image", {
        "status": result["status"],
        "outputs": [{k: row[k] for k in ("kind", "format", "language", "size_bytes",
                                         "verified", "readback")}
                    for row in result["outputs"]],
        "errors": result["errors"],
    })

    text_file = work / "not-an-image.txt"
    text_file.write_text("this is text, not a picture\n", encoding="utf-8")
    bad = engine.run({"job_id": "read-2", "operation": "read",
                      "inputs": [{"path": str(text_file)}],
                      "options": {"lang": args.lang},
                      "outputs_dir": str(work / "out-bad")},
                     progress=lambda event: None, cancel=lambda: False)
    show("2. an input that is not an image", {
        "status": bad["status"], "errors": bad["errors"]})

    sys.path.insert(0, args.gate)
    from conformance import probe

    corrupt_dir = work / "corrupt"
    evidence = {"calls": {"manifest": {"value": engine.manifest()}}}
    probe._corrupt_run(engine, evidence, {**job, "outputs_dir": str(corrupt_dir)},
                       str(work / "corrupt-work"))
    ev = evidence["run_corrupt"]
    show("3. the gate's corruption test", {
        "corrupted": ev.get("corrupted"),
        "detected": ev.get("detected"),
        "verified_true_after_corruption": ev.get("verified_true_after_corruption"),
        "status": ev.get("status"),
        "errors": ev.get("errors"),
    })
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
