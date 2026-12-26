"""The calibration job, run as the engine would run it.

One clean image per language, single worker, three repetitions; plus a
ten-second clip for the video cost. Writes reports/calibration.json."""
import json, statistics, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ocr_engine.pipeline import OcrConfig, Reader as OcrEngine  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PROBE = {"ara": "arabic", "eng": "latin", "fra": "french", "deu": "german", "tur": "turkish",
         "spa": "spanish", "kor": "korean", "jpn": "japanese", "chi_sim": "chinese"}
REPS = 3


def main() -> int:
    manifest = json.loads((ROOT / ".cache" / "corpus9" / "manifest.json").read_text(encoding="utf-8"))
    picked = {}
    for lang, script in PROBE.items():
        picked[lang] = next(i for i in manifest if i["script"] == script and i["condition"] == "clean")
    totals = []
    for _ in range(REPS):
        total = 0.0
        for lang, item in picked.items():
            engine = OcrEngine(OcrConfig(lang=lang))
            started = time.time()
            engine.image(item["file"])
            total += time.time() - started
        totals.append(int(total * 1000))

    video = ROOT / ".cache" / "video_en.mp4"
    engine = OcrEngine(OcrConfig(lang="eng", band=("bottom", 0.3)))
    vtimes = []
    for _ in range(REPS):
        started = time.time()
        engine.video(str(video), fps=2)
        vtimes.append(int((time.time() - started) * 1000))

    out = {
        "calibration_ms": {"value": int(statistics.median(totals)), "low": min(totals),
                           "high": max(totals), "samples": REPS, "values": totals,
                           "sample": f"one clean image per language, {len(PROBE)} languages, single worker, {REPS} repetitions",
                           "languages": list(PROBE)},
        "video_10s_ms": {"value": int(statistics.median(vtimes)), "low": min(vtimes),
                         "high": max(vtimes), "samples": REPS, "values": vtimes,
                         "sample": f"10 s clip at 2 fps, bottom band, English, {REPS} repetitions",
                         "clip": str(video.relative_to(ROOT)), "fps": 2, "band": "bottom:0.3"},
        "measured_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }
    (ROOT / "reports" / "calibration.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
