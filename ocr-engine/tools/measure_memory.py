"""Measure peak memory of a real read and write it to reports/memory.json."""
import json, os, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ocr_engine.pipeline import OcrConfig, Reader as OcrEngine  # noqa: E402

try:  # run as a script (tools/ is sys.path[0]) or imported as tools.<name>
    from _stamp import stamp  # noqa: E402
except ImportError:  # pragma: no cover - the import path decides
    from tools._stamp import stamp  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
RUNS = 3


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
    try:  # Unix without /proc: an upper bound, as the docstring says
        import resource
        return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)
    except ImportError:
        pass
    # Windows has neither /proc nor resource (run 52599622515 died on "No module
    # named 'resource'"). peak_wset is the same quantity VmHWM is: this process's
    # own high-water mark, in bytes, not the parent's.
    try:
        import psutil
        return round(psutil.Process().memory_info().peak_wset / (1024 * 1024), 1)
    except ImportError:
        raise SystemExit("no way to read this process's peak memory on this platform: "
                         "no /proc/self/status, no resource module, and psutil is not installed")


def main() -> int:
    image = ROOT / ".cache" / "corpus" / "latin_0_clean.png"
    video = ROOT / ".cache" / "video_en.mp4"
    if not image.exists() or not video.exists():
        print("build the corpus and the test video first", file=sys.stderr)
        return 2
    # THREE passes, in one process each, because the published figure claims to be a median
    # and a median of one is a single reading wearing a median's name. The record carried a
    # single number while its sample sentence said "median of 3 runs (110.3, 110.3, 110.1)",
    # and min_samples is 3: a note describing a repair the numbers do not contain.
    # A PUBLISHED NUMBER MUST BE PRODUCED BY A METHOD THAT CAN PRODUCE IT. VmHWM is a
    # process high-water mark and never falls (measured: 9.4 MB, allocate 200, free and
    # collect, still 209.7), so three passes in one process do not measure three times:
    # pass 1 measures the image read and then the video phase, and passes 2 and 3 read
    # the mark pass 1 left behind. The old record published the median of all three as
    # peak_rss_mb and the third reading as single_image_mb, which is a growing process
    # sampled three times, not three runs.
    # So the first pass is the measurement and it is published as one, with n=1 and the
    # reason; the later passes are kept in the record as evidence of the growth rather
    # than as samples of the same quantity, and the field that used to claim a single
    # image is named for what it reads: the process peak after an image read.
    passes = []
    for _ in range(RUNS):
        before = peak_mb()
        OcrEngine(OcrConfig(lang="eng")).image(str(image))
        after_image = peak_mb()
        OcrEngine(OcrConfig(lang="eng", band=("bottom", 0.3), workers=2)).video(str(video), fps=2)
        passes.append({"process_peak_after_image_read_mb": after_image,
                       "peak_rss_mb": peak_mb(),
                       "mark_before_the_image_read_mb": before})
    # THE FIRST PASS IS THE MEASUREMENT. The published peak is pass 1's, with n=1 and the
    # reason stated; the three readings stay in the record so a reader can see the growth
    # that made a median meaningless. Re-measuring each figure in its own child process is
    # the fix that would earn n=3, and it is its own motion with its own cut: it changes a
    # published number, and a number is changed by measuring it again, never by rewriting
    # the field that carries it.
    first = passes[0]
    out = {"peak_rss_mb": first["peak_rss_mb"],
           "process_peak_after_image_read_mb": first["process_peak_after_image_read_mb"],
           "n": 1,
           "peak_rss_mb_values": [p["peak_rss_mb"] for p in passes],
           "process_peak_after_image_read_values": [p["process_peak_after_image_read_mb"] for p in passes],
           "mark_before_the_image_read_values": [p["mark_before_the_image_read_mb"] for p in passes],
           "why_one_pass_and_not_three": (
               "VmHWM is this process's high-water mark and never falls, so three passes in "
               "one process measure the sequence once and then re-read the mark it left: the "
               "values rise pass by pass and the third equals the peak. The published figure "
               "is therefore the FIRST pass, which is the one independent measurement of "
               "image read then video phase, and n is 1 rather than 3. A child process per "
               "figure would earn a median and is a separate measurement, not a rewrite."),
           "runs": len(passes),
           "measured_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
           "sample": "one 1280x200 image read, then a 10 s 1280x720 video at 2 fps with 2 workers, in one process, first pass published",
           "source": "tools/measure_memory.py, this machine",
           "method": "VmHWM from /proc/self/status: this process's own peak. ru_maxrss "
                     "survives fork and exec, so it reports a large parent's peak "
                     "(measured: 64.6 MB under a small parent, 229.3 MB under one "
                     "holding 220 MB) and is only the fallback where /proc is absent",
           "python": sys.version.split()[0], "platform": "Linux"}
    out.update(stamp())
    (ROOT / "reports" / "memory.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
