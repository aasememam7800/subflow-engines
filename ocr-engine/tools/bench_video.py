"""Time video reads through the package, one configuration at a time.

    python3 tools/bench_video.py --region full --workers 1

Writes reports/bench_video_<region>_w<workers>.json, so every cost record behind
the manifest names an artefact that exists.
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

CUES = [(0.5, 3.5, "Hello world"), (4.0, 7.0, "Second line")]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--region", default="full",
                        choices=["full", "subtitle_band"])
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--duration", type=float, default=10.0)
    args = parser.parse_args(argv)

    from ocr_engine import OcrEngine
    from tools.make_video import build

    work = Path(tempfile.mkdtemp(prefix="bench-video-"))
    clip = build(work / "clip.mp4", CUES, script="latin", duration=args.duration)
    engine = OcrEngine(state_path=str(work / "state" / "state.json"))
    options = {"lang": "en", "frame_region": args.region, "workers": args.workers}
    rows = []
    for index in range(args.runs):
        started = time.monotonic()
        result = engine.run({"job_id": f"bench-{index}", "operation": "read",
                             "inputs": [{"path": str(clip)}], "options": options,
                             "outputs_dir": str(work / f"out-{index}")},
                            progress=lambda event: None, cancel=lambda: False)
        elapsed = round((time.monotonic() - started) * 1000, 1)
        rows.append({"run": index, "ms": elapsed, "status": result["status"],
                     "frames": result["metrics"].get("frames", {}).get("value"),
                     "cues": len(json.loads(Path(work / f"out-{index}" / "out.json")
                                            .read_text(encoding="utf-8"))["cues"])
                     if result["status"] == "ok" else None})
    values = [row["ms"] for row in rows if row["status"] == "ok"]
    document = {"artefact": f"a {args.duration:g} s 1280x720 clip at 2 fps, two "
                            f"burned-in cues, English model named",
                "frame_region": args.region, "workers": args.workers,
                "frames": rows[0]["frames"] if rows else None,
                "cues": rows[0]["cues"] if rows else None,
                "rows": rows, "values": values, "n": len(values)}
    target = ROOT / "reports" / f"bench_video_{args.region}_w{args.workers}.json"
    target.write_text(json.dumps(document, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"region": args.region, "workers": args.workers,
                      "values": values, "n": len(values),
                      "frames": document["frames"], "cues": document["cues"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
