"""The calibration job, run as the engine would run it.

One clean image per language, single worker, three repetitions; plus a
ten-second clip for the video cost. Writes reports/calibration.json."""
import ast, json, statistics, subprocess, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ocr_engine.pipeline import OcrConfig, Reader as OcrEngine  # noqa: E402

try:  # run as a script (tools/ is sys.path[0]) or imported as tools.<name>
    from _stamp import stamp  # noqa: E402
except ImportError:  # pragma: no cover - the import path decides
    from tools._stamp import stamp  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PROBE = {"ara": "arabic", "eng": "latin", "fra": "french", "deu": "german", "tur": "turkish",
         "spa": "spanish", "kor": "korean", "jpn": "japanese", "chi_sim": "chinese"}
REPS = 3

FPS = 2
FRAMES_NOTE = ("frames is how many frames this read samples - a 10 s clip at 2 fps - and it is the "
               "denominator of frames_with_ink; the clip itself carries 100 coded frames at 10 fps, "
               "which is what this field said before this cut, and it moved from 100 to 20 here with "
               "no measurement changed")
INK_NOTE = ("a sampled frame carries ink when its sample time falls inside a cue, including a "
            "sample landing exactly on a cue's end time, because an SRT end timestamp is the last "
            "instant the line is shown; the count moved from 16 to 19 when this replaced the earlier "
            "half-open convention, and no measurement changed with it")


def cue_list() -> list:
    """The clip's cues, read from the one place they are declared.

    The fixture writes .cache/video_en.mp4 from EN_CUES in tests/conftest.py, so the
    record's account of the clip's text is computed from that list. A hand-typed copy
    beside it drifted: it said sixteen of twenty frames carry ink where the cues give
    nineteen, and when one field was corrected the other copy stayed behind."""
    source = (ROOT / "tests" / "conftest.py").read_text(encoding="utf-8")
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "EN_CUES":
            return [tuple(item) for item in ast.literal_eval(node.value)]
    raise SystemExit("EN_CUES is not declared in tests/conftest.py")


def cue_conditions(cues, frames: int, fps: int) -> dict:
    """What the cues and the sampling rate determine, computed rather than typed.

    A cue is on screen from its start through its end inclusive - an SRT end timestamp
    is the last instant the line is shown - so a sampled frame landing exactly on an
    end time still carries ink. `frames` is how many frames the read takes (clip
    duration x fps); frames_with_ink counts those whose sample time falls in a cue."""
    texts = [text for _, _, text in cues]
    span = round(sum(float(to) - float(frm) for frm, to, _ in cues), 6)
    sampled = [round(index / fps, 6) for index in range(frames)]
    with_ink = sum(1 for at in sampled
                   if any(float(frm) <= at <= float(to) for frm, to, _ in cues))
    return {"text_seconds": span, "lines": len(cues),
            "characters_per_line": ", ".join(str(len(text)) for text in texts),
            "characters_min": min(len(text) for text in texts),
            "characters_max": max(len(text) for text in texts),
            "frames_with_ink": with_ink, "frames_with_ink_note": INK_NOTE}


def probe(clip: Path, fps: int) -> dict:
    """The clip's own properties, read from the file this job times."""
    shown = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=codec_name,width,height,avg_frame_rate,duration,nb_frames",
         "-of", "json", str(clip)], capture_output=True, text=True, check=True)
    stream = json.loads(shown.stdout)["streams"][0]
    rate = stream["avg_frame_rate"]
    if stream.get("duration"):
        seconds = float(stream["duration"])
    else:
        num, den = rate.split("/")
        seconds = int(stream["nb_frames"]) * float(den) / float(num)
    return {"codec": stream["codec_name"], "width": int(stream["width"]),
            "height": int(stream["height"]), "frame_rate": rate,
            "frames": int(round(seconds * fps)), "frames_note": FRAMES_NOTE,
            "read_at_fps": fps, "region": "bottom:0.3"}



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

    cues = cue_list()
    conditions = {"clip": str(video.relative_to(ROOT)), **probe(video, FPS),
                  "workers": 2,
                  "workers_note": "the pipeline default (pipeline.py:66 workers=2), "
                                  "not a flag this job sets",
                  "cues": [{"from": frm, "to": to, "text": text}
                           for frm, to, text in cues]}
    conditions.update(cue_conditions(cues, conditions["frames"], FPS))

    out = {
        "calibration_ms": {"value": int(statistics.median(totals)), "low": min(totals),
                           "high": max(totals), "samples": REPS, "values": totals,
                           "sample": f"one clean image per language, {len(PROBE)} languages, single worker, {REPS} repetitions",
                           "languages": list(PROBE)},
        # THE OPERATION'S OWN COST, WITH THE CONDITIONS THAT DETERMINE IT. This measures the
        # calibrate job on its own clip at the pipeline's default worker count (pipeline.py
        # workers=2). The conditions block is computed from the clip and from the cues the
        # fixture writes into it, not typed beside them: a hand-typed copy said sixteen of
        # twenty frames carry ink where the cues give nineteen, and one copy of that number
        # was corrected while the other drifted.
        # It is not comparable with cost.read.video_10s_band, which times a different clip
        # (two cues, six seconds of text) with one worker. For OCR the cost is the text in
        # the frame, and no container field carries it; a comparison that reads resolution
        # and codec off the container and calls the work identical is the mistake this
        # record exists to avoid.
        "video_10s_ms": {"value": int(statistics.median(vtimes)), "low": min(vtimes),
                         "high": max(vtimes), "samples": REPS, "values": vtimes,
                         "sample": f"10 s clip at {FPS} fps, bottom band, English, {REPS} repetitions",
                         "clip": str(video.relative_to(ROOT)), "fps": FPS, "band": "bottom:0.3",
                         "conditions": conditions,
                         "what_this_number_is": (
                             "the runtime of the calibrate operation on its own clip at the "
                             "pipeline's default worker count: "
                             f"{conditions['lines']} cues, {conditions['text_seconds']:g} seconds "
                             f"of text, {conditions['lines']} lines of "
                             f"{conditions['characters_min']} to {conditions['characters_max']} "
                             f"characters, {conditions['frames_with_ink']} of "
                             f"{conditions['frames']} frames carrying ink at {FPS} fps. "
                             "It is not a per-frame cost for arbitrary video and it is not "
                             "comparable with cost.read.video_10s_band, which times a different "
                             "clip with one worker")},
        "measured_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }
    out.update(stamp())
    (ROOT / "reports" / "calibration.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
