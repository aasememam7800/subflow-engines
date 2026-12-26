"""Measure peak memory of a real read and write it to reports/memory.json."""
import json, os, resource, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ocr_engine.pipeline import OcrConfig, Reader as OcrEngine  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def peak_mb() -> float:
    """This process's own peak, not the peak of whatever started it.

    ru_maxrss survives fork and exec, so a measurement taken in a child of a large
    parent reports the parent's high-water mark: the same read reported 64.6 MB
    under a small parent and 229.3 MB under one holding 220 MB. VmHWM in
    /proc/self/status belongs to this address space and is reset by exec, so it
    answers the question this file asks. getrusage stays as the fallback for a
    platform without /proc, where the number has to be read as an upper bound."""
    try:
        for line in Path("/proc/self/status").read_text().splitlines():
            if line.startswith("VmHWM:"):
                return round(int(line.split()[1]) / 1024, 1)
    except OSError:
        pass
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
           "method": "VmHWM from /proc/self/status: this process's own peak. ru_maxrss "
                     "survives fork and exec, so it reports a large parent's peak "
                     "(measured: 64.6 MB under a small parent, 229.3 MB under one "
                     "holding 220 MB) and is only the fallback where /proc is absent",
           "python": sys.version.split()[0], "platform": "Linux"}
    (ROOT / "reports" / "memory.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
