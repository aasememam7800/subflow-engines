"""Re-measure the four shipped samples on the tree you are holding.

The matrix covers two cues per language. These are the harder files: long lines
and tight slots, where speech is fastest and the characters-per-second bound has
the least room. The same script produced the "samples" block of
`records/matrix-2026-12-26.json`.

    python3 tools/matrix_samples.py --out /tmp/samples

Needs: `edge-tts` and `numpy` installed, `ffmpeg` and `ffprobe` on PATH, and a
network. The voices are Microsoft Edge's live service; with no network the run
fails at the first request and says so.
"""
import argparse
import asyncio
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from tts_engine import subtitles                                     # noqa: E402
from tts_engine.dub import (DubOptions, MAX_CPS, MIN_CPS, MIN_SPEECH_MS,  # noqa: E402
                            cue_audio_problem, dub_file, spoken_coverage)
from tts_engine.providers import get_provider                        # noqa: E402
from tts_engine.verify import verify_dir                             # noqa: E402

RECORD = os.path.join(ROOT, "records", "matrix-2026-12-26.json")


def shipped():
    with open(RECORD, encoding="utf-8") as fh:
        return json.load(fh)


async def one(sample, out_root):
    provider = get_provider("edge")
    opts = DubOptions(voice=sample["voice"],
                      out_dir=os.path.join(out_root, sample["sample"]), provider="edge")
    report = await dub_file(os.path.join(ROOT, "samples", sample["sample"] + ".srt"),
                            opts, provider)
    checks = verify_dir(report["out_dir"])
    cues = []
    for cue in report["cues"]:
        text = " ".join(subtitles.strip_markup(cue["text"]).split())
        chars = len("".join(text.split()))
        speech = cue.get("speech_ms") or 0
        problem = cue_audio_problem(text, speech, cue.get("words"))
        cues.append({"index": cue["index"], "chars": chars, "speech_ms": speech,
                     "cps": round(chars / (speech / 1000.0), 2) if speech else None,
                     "coverage": round(spoken_coverage(text, cue.get("words") or []), 3),
                     "status": cue["status"], "would_fail": bool(problem),
                     "reason": problem})
    return {"sample": sample["sample"], "voice": sample["voice"], "cues": cues,
            "spoken": report["totals"]["spoken"], "failed": report["totals"]["failed"],
            "max_rate": report["totals"]["max_rate"],
            "placement_mean_ms": checks["onset_offset_ms"]["mean_abs"],
            "placement_max_ms": checks["onset_offset_ms"]["max_abs"],
            "verify_ok": checks["ok"], "reasons": checks["reasons"]}


def main(argv=None):
    parser = argparse.ArgumentParser(description="re-measure the shipped samples")
    parser.add_argument("--out", required=True, help="directory for the fresh runs")
    args = parser.parse_args(argv)

    record = shipped()
    rows = []
    for sample in record["samples"]:
        print("%s: %s ..." % (sample["sample"], sample["voice"]), flush=True)
        row = asyncio.run(one(sample, args.out))
        print("  spoken %d failed %d verify %s max rate %s"
              % (row["spoken"], row["failed"], row["verify_ok"], row["max_rate"]), flush=True)
        rows.append(row)
    cues = [c for r in rows for c in r["cues"]]
    good = [c for c in cues if c["cps"]]
    if good:
        fastest = max(good, key=lambda c: c["cps"])
        print("\n%d cues from the four samples" % len(cues))
        print("fastest %s characters per second (%d characters in %d ms)"
              % (fastest["cps"], fastest["chars"], fastest["speech_ms"]))
        print("lowest coverage %s" % min(c["coverage"] for c in cues))
        print("would fail on the shipped bounds (max %g, min %g over 20 characters, "
              "coverage 0.75): %d" % (MAX_CPS, MIN_CPS,
                                      sum(1 for c in cues if c["would_fail"])))
    from tts_engine import contract as _contract
    # who measured, not just when: the content digest of the binaries that rendered
    # these numbers, or an explicit "cannot say" - never a date dressed as an identity
    _identity = _contract.machine_identity()
    result = {"measured_on": _identity["identity"],
              "measured_current": _identity["current"],
              "measured_on_reason": _identity.get("reason"),
              "measured_with": _identity["binaries"],
              "measured_at": "a fresh run of this archive",
              "bounds": {"max_cps": MAX_CPS, "min_cps": MIN_CPS,
                         "min_speech_ms": MIN_SPEECH_MS},
              "samples": rows}
    os.makedirs(args.out, exist_ok=True)
    path = os.path.join(args.out, "samples-rerun.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=1)
    print("\nwritten to %s" % path)
    print("shipped record says: %d sample cues, %d failed"
          % (sum(len(s["cues"]) for s in record["samples"]),
             sum(s["failed"] for s in record["samples"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
