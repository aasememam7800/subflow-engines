"""The r17 blocker, as one command, for the next archive.

    python3 subtitle-blocker.py /tmp/fe18/formats-engine [/opt/instinct/media/bin/ffmpeg]

Three checks, in the order the review asked for them:
 1. every subtitle target the engine advertises, converted from one .srt;
 2. a video with no audio track, converted into each video container;
 3. every subtitle row the published table calls current, run through
    Engine.run() rather than through the probe.

Exit status is 0 only when all three are clean.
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

SUBTITLE_TARGETS = ("vtt", "ass", "sub", "sbv", "ttml")
VIDEO_TARGETS = ("mkv", "mp4", "webm", "avi", "mov", "ts")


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


def run_one(engine, job_id, source, target_format, intent, out):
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
    root = tempfile.mkdtemp(prefix="subtitle-blocker-")
    engine = Engine.load(state_dir=os.path.join(root, "state"))
    srt = make_srt(os.path.join(root, "in.srt"))
    silent = make_silent_video(os.path.join(root, "silent.mp4"))
    failures = 0

    capabilities = engine.capabilities()
    advertised = sorted({entry["format"] for entry in capabilities["costs"]
                         if entry["intent"] == "subtitle"
                         and entry["cost_state"] == "current"})
    print("1. every subtitle target the engine advertises, from one .srt")
    for target in advertised:
        status, codes, detail = run_one(engine, "sub-" + target, srt, target,
                                        "subtitle", os.path.join(root, "s-" + target))
        if status != "ok":
            failures += 1
        print("   srt -> %-4s %-8s %-28s %s"
              % (target, status, ",".join(codes) or "-", detail[:60]))
    # A target the engine does not advertise is not a broken promise, but a
    # named one that has quietly disappeared still needs saying out loud.
    for target in SUBTITLE_TARGETS:
        if target not in advertised:
            print("   srt -> %-4s not advertised: the table has no current "
                  "subtitle row for it" % target)

    print("2. a video with no audio track")
    for target in VIDEO_TARGETS:
        status, codes, detail = run_one(engine, "silent-" + target, silent, target,
                                        "video", os.path.join(root, "v-" + target))
        if status != "ok":
            failures += 1
        print("   silent -> %-4s %-8s %-28s %s"
              % (target, status, ",".join(codes) or "-", detail[:60]))

    print("3. every subtitle row the table calls current, through run()")
    rows = [entry for entry in capabilities["costs"]
            if entry["intent"] == "subtitle" and entry["cost_state"] == "current"]
    passed = 0
    for index, entry in enumerate(rows):
        status, codes, detail = run_one(
            engine, "row-%02d" % index, srt, entry["format"], "subtitle",
            os.path.join(root, "row-%02d" % index))
        if status == "ok":
            passed += 1
        else:
            failures += 1
        print("   %-6s %-8s %-28s %s"
              % (entry["format"], status, ",".join(codes) or "-", detail[:50]))
    print("   %d of %d published subtitle rows reachable through run()"
          % (passed, len(rows)))
    print()
    print("FAIL" if failures else "CLEAN")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
