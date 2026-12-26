"""Does CLEAN mean what it says?

The packaged harness converts one .srt into every advertised subtitle target and
one silent video into every advertised video container. That leaves the 71
advertised audio rows untouched, and it tests video with the easiest input.
This does the rest:

    python3 coverage-gap.py /tmp/fe21/formats-engine [/opt/instinct/media/bin/ffmpeg]

 1. every advertised audio format, from an audio file;
 2. every advertised video format, from a video that also has audio;
 3. a file with two audio tracks and a subtitle stream, to see what a conversion
    does with the streams it was not asked about, and whether anything says so.
"""
import os
import subprocess
import sys
import tempfile

TREE = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else ".")
FFMPEG = sys.argv[2] if len(sys.argv) > 2 else "ffmpeg"
sys.path.insert(0, TREE)
os.chdir(TREE)

from formats_engine.api import Engine                            # noqa: E402


def convert(engine, job_id, source, target_format, intent, out):
    os.makedirs(out, exist_ok=True)
    result = engine.run({"job_id": job_id, "operation": "convert",
                         "inputs": [{"kind": "media", "path": source}],
                         "options": {"intent": intent,
                                     "target_format": target_format},
                         "outputs_dir": out})
    codes = [error["code"] for error in result.get("errors", [])]
    detail = (result.get("errors") or [{}])[0].get("detail", "")
    return result, codes, detail


def main():
    root = tempfile.mkdtemp(prefix="coverage-")
    engine = Engine.load(state_dir=os.path.join(root, "state"))
    advertised = {(entry["format"], entry["intent"])
                  for entry in engine.capabilities()["costs"]
                  if entry["cost_state"] == "current"}

    audio = os.path.join(root, "in.mp3")
    subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", "sine=duration=3", audio], check=True)
    with_audio = os.path.join(root, "in.mp4")
    subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", "testsrc=size=320x240:rate=25:duration=3",
                    "-f", "lavfi", "-i", "sine=duration=3",
                    "-c:v", "mpeg4", "-c:a", "aac", with_audio], check=True)

    failures = 0
    for label, source, intent in (("audio", audio, "audio"),
                                  ("video+audio", with_audio, "video")):
        targets = sorted(fmt for fmt, row_intent in advertised
                         if row_intent == intent)
        ok = 0
        failed = []
        for target in targets:
            result, codes, detail = convert(engine, "%s-%s" % (intent, target),
                                            source, target, intent,
                                            os.path.join(root, intent + "-" + target))
            if result["status"] == "ok":
                ok += 1
            else:
                failures += 1
                failed.append((target, ",".join(codes) or "-", detail[:50]))
        print("%-11s %d advertised, %d converted, %d failed"
              % (label, len(targets), ok, len(failed)))
        for target, codes, detail in failed:
            print("   %-8s %-26s %s" % (target, codes, detail))

    print("3. a file with two audio tracks and a subtitle stream")
    multi = os.path.join(root, "multi.mkv")
    srt = os.path.join(root, "s.srt")
    with open(srt, "w", encoding="utf-8") as handle:
        handle.write("1\n00:00:00,000 --> 00:00:02,000\nhello\n")
    subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", "testsrc=size=160x120:rate=10:duration=2",
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
                    "-f", "lavfi", "-i", "sine=frequency=880:duration=2",
                    "-i", srt, "-map", "0:v", "-map", "1:a", "-map", "2:a",
                    "-map", "3:s", "-c:v", "mpeg4", "-c:a", "aac",
                    "-c:s", "srt", multi], check=True)
    probe = subprocess.run([os.path.join(os.path.dirname(FFMPEG), "ffprobe"),
                            "-v", "error", "-show_entries", "stream=index,codec_type",
                            "-of", "csv=p=0", multi], capture_output=True, text=True)
    print("   input streams:", probe.stdout.strip().replace("\n", " | "))
    out = os.path.join(root, "multi-out")
    result, codes, detail = convert(engine, "multi", multi, "mkv", "video", out)
    print("   convert status=%s codes=%s" % (result["status"], codes or "-"))
    target = (result.get("outputs") or [{}])[0].get("path")
    if target and os.path.exists(target):
        probe = subprocess.run([os.path.join(os.path.dirname(FFMPEG), "ffprobe"),
                                "-v", "error", "-show_entries", "stream=index,codec_type",
                                "-of", "csv=p=0", target], capture_output=True, text=True)
        print("   output streams:", probe.stdout.strip().replace("\n", " | "))
    warnings = result.get("warnings") or []
    print("   warnings:", warnings[:2] if warnings else "none")

    print()
    print("FAIL" if failures else "CLEAN")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
