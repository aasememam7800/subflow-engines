"""Measure peak memory of a real read and write it to reports/memory.json."""
import json, os, resource, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ocr_engine.pipeline import OcrConfig, Reader as OcrEngine  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def peak_mb() -> float:
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)


def main() -> int:
    image = ROOT / ".cache" / "corpus" / "latin_0_clean.png"
    video = ROOT / ".cache" / "video_en.mp4"
    if not image.exists() or not video.exists():
        print("build the corpus and the test video first", file=sys.stderr)
        return 2
    OcrEngine(OcrConfig(lang="eng")).image(str(image))
    single = peak_mb()
    OcrEngine(OcrConfig(lang="eng", band=("bottom", 0.3), workers=2)).video(str(video), fps=2)
    video_peak = peak_mb()
    out = {"peak_rss_mb": max(single, video_peak), "single_image_mb": single,
           "video_2fps_2workers_mb": video_peak,
           "measured_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
           "sample": "one 1280x200 image read, then a 10 s 1280x720 video at 2 fps with 2 workers, one process",
           "source": "tools/measure_memory.py, this machine",
           "python": sys.version.split()[0], "platform": "Linux"}
    (ROOT / "reports" / "memory.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
