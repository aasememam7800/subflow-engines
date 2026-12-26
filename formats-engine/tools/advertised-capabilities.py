"""The advertised-capability harness: does the engine do what its table says?

    python3 advertised-capabilities.py /tmp/fe18/formats-engine [ffmpeg]

Expectations come from the published table, not from a list of formats somebody
believes should work. For every target this asks:

  * if the table publishes a current cost for that (format, intent), the engine
    must convert to it - a current cost is a promise, and a promise the entry
    point cannot keep is a number nobody can reproduce;
  * if the table publishes nothing, a refusal is correct and is reported as
    "not advertised" rather than as a failure, so a clean run is reachable and a
    failure means the engine missed something it said it would do.

Checks, in the order the review asked for them:
 1. every subtitle format the table publishes, converted from one .srt;
 2. a video with no audio track, converted into every video container the table
    publishes;
 3. every current subtitle row, run through Engine.run() rather than through the
    probe.

Exit status is 0 only when every advertised target converted.
"""
import json
import os
import subprocess
import sys
import tempfile

TREE = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else ".")
FFMPEG = sys.argv[2] if len(sys.argv) > 2 else "ffmpeg"
sys.path.insert(0, TREE)
os.chdir(TREE)

from formats_engine.api import Engine                            # noqa: E402

# Targets worth trying even when the table does not advertise them, so a
# capability that appears later is exercised the day it appears.
EXTRA_SUBTITLE = ("vtt", "ass", "sub", "sbv", "ttml", "srt")
EXTRA_VIDEO = ("mkv", "mp4", "webm", "avi", "mov", "ts")


def make_srt(path):
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("1\n00:00:00,000 --> 00:00:02,000\nhello\n\n"
                     "2\n00:00:02,000 --> 00:00:04,000\nworld\n")
    return path


def make_silent_video(path):
    subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", "testsrc=size=320x240:rate=25:duration=3",
                    "-c:v", "mpeg4", "-an", path], check=True)
    return path


def convert(engine, job_id, source, target_format, intent, out):
    os.makedirs(out, exist_ok=True)
    result = engine.run({"job_id": job_id, "operation": "convert",
                         "inputs": [{"kind": "media", "path": source}],
                         "options": {"intent": intent,
                                     "target_format": target_format},
                         "outputs_dir": out})
    codes = [error["code"] for error in result.get("errors", [])]
    detail = (result.get("errors") or [{}])[0].get("detail", "")
    return result["status"], codes, detail


def main():
    root = tempfile.mkdtemp(prefix="advertised-")
    engine = Engine.load(state_dir=os.path.join(root, "state"))
    capabilities = engine.capabilities()
    advertised = {(entry["format"], entry["intent"])
                  for entry in capabilities["costs"]
                  if entry["cost_state"] == "current"}
    srt = make_srt(os.path.join(root, "in.srt"))
    silent = make_silent_video(os.path.join(root, "silent.mp4"))

    required_failures = 0
    not_advertised = 0
    ok_count = 0

    def report(label, target_format, intent, source, tag):
        nonlocal required_failures, not_advertised, ok_count
        status, codes, detail = convert(engine, tag, source, target_format,
                                        intent, os.path.join(root, tag))
        promised = (target_format, intent) in advertised
        if status == "ok":
            ok_count += 1
            verdict = "ok"
        elif promised:
            required_failures += 1
            verdict = "FAIL (advertised)"
        else:
            not_advertised += 1
            verdict = "refused, not advertised"
        print("   %-22s %-8s %-22s %-28s %s"
              % (label, status, verdict, ",".join(codes) or "-", detail[:44]))

    print("1. subtitle formats, from one .srt")
    subtitle_targets = sorted({fmt for fmt, intent in advertised
                               if intent == "subtitle"} | set(EXTRA_SUBTITLE))
    for target in subtitle_targets:
        report("srt -> " + target, target, "subtitle", srt, "sub-" + target)

    print("2. a video with no audio track")
    video_targets = sorted({fmt for fmt, intent in advertised if intent == "video"}
                           | set(EXTRA_VIDEO))
    for target in video_targets:
        report("silent -> " + target, target, "video", silent, "vid-" + target)

    print("3. every current subtitle row, through run()")
    rows = [entry for entry in capabilities["costs"]
            if entry["intent"] == "subtitle" and entry["cost_state"] == "current"]
    reachable = 0
    for index, entry in enumerate(rows):
        status, codes, detail = convert(engine, "row-%02d" % index, srt,
                                        entry["format"], "subtitle",
                                        os.path.join(root, "row-%02d" % index))
        if status == "ok":
            reachable += 1
        else:
            required_failures += 1
        print("   %-22s %-8s %-22s %-28s %s"
              % ("row " + entry["format"], status,
                 "ok" if status == "ok" else "FAIL (advertised)",
                 ",".join(codes) or "-", detail[:44]))
    print("   %d of %d current subtitle rows reachable through run()"
          % (reachable, len(rows)))

    print()
    print("converted %d, advertised but failed %d, refused and not advertised %d"
          % (ok_count, required_failures, not_advertised))
    print("FAIL" if required_failures else "CLEAN")
    return 1 if required_failures else 0


if __name__ == "__main__":
    sys.exit(main())
