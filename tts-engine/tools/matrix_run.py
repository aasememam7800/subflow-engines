"""Re-measure the nine-language matrix on the tree you are holding.

This is the script that produced `records/matrix-2026-12-26.json`, the record the
characters-per-second bound was derived from. Run it and compare: a person
holding only this archive should be able to check a published number rather than
trust it.

    python3 tools/matrix_run.py --out /tmp/matrix --online-consent   # all nine languages
    python3 tools/matrix_run.py --out /tmp/matrix --online-consent ar en

Needs: `edge-tts` and `numpy` installed, `ffmpeg` and `ffprobe` on PATH, and a
network, because the voices are Microsoft Edge's and it is a live service. With
no network the run fails at the first request and says so; the shipped record is
then the only evidence available, which is the honest position rather than a
replay of a stale run.

What it does per language: dub the two cue texts in the record with the same
voice, at the same track length, verify the run, then measure each cue the way
the engine judges it: characters, speech length, characters per second, and
spoken coverage over letters and digits.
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
from tts_engine.privacy import require_consent                       # noqa: E402
from tts_engine.providers import get_provider                        # noqa: E402
from tts_engine.verify import verify_dir                             # noqa: E402

RECORD = os.path.join(ROOT, "records", "matrix-2026-12-26.json")
SLOTS = [(400, 3000), (3400, 6000)]


def shipped():
    with open(RECORD, encoding="utf-8") as fh:
        return json.load(fh)


def _ts(ms):
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"%02d:%02d:%02d,%03d" % (h, m, s, ms)


def build_srt(texts):
    out = []
    for i, ((start, end), text) in enumerate(zip(SLOTS, texts), start=1):
        out.append("%d\n%s --> %s\n%s\n" % (i, _ts(start), _ts(end), text))
    return "\n".join(out)


def measure(report):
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
    return cues


async def one(entry, out_root, total_ms, online_consent=False):
    label = entry["label"]
    src = os.path.join(out_root, label, "in.srt")
    os.makedirs(os.path.dirname(src), exist_ok=True)
    with open(src, "w", encoding="utf-8") as fh:
        fh.write(build_srt(entry["texts"]))
    provider = get_provider("edge")
    require_consent(provider, affirmed_this_run=online_consent)
    opts = DubOptions(voice=entry["voice"], out_dir=os.path.join(out_root, label),
                      provider="edge", total_ms=total_ms, language=entry["language"])
    report = await dub_file(src, opts, provider)
    checks = verify_dir(report["out_dir"])
    return {"language": entry["language"], "label": label, "voice": entry["voice"],
            "voice_locale": entry["voice_locale"], "texts": entry["texts"],
            "cues": measure(report), "spoken": report["totals"]["spoken"],
            "failed": report["totals"]["failed"], "track_ms": report["totals"]["total_ms"],
            "placement_mean_ms": checks["onset_offset_ms"]["mean_abs"],
            "placement_max_ms": checks["onset_offset_ms"]["max_abs"],
            "verify_ok": checks["ok"], "reasons": checks["reasons"]}


def summarise(rows):
    cues = [c for r in rows for c in r["cues"]]
    good = [c for c in cues if c["cps"]]
    if not good:
        print("no cue produced audio")
        return
    fastest = max(good, key=lambda c: c["cps"])
    print("\n%d cues, %d languages" % (len(cues), len(rows)))
    print("fastest %s characters per second (%d characters in %d ms)"
          % (fastest["cps"], fastest["chars"], fastest["speech_ms"]))
    print("slowest %s characters per second" % min(c["cps"] for c in good))
    print("lowest coverage %s" % min(c["coverage"] for c in cues))
    print("would fail on the shipped bounds (max %g, min %g over %d characters, "
          "coverage 0.75): %d" % (MAX_CPS, MIN_CPS, 20,
                                  sum(1 for c in cues if c["would_fail"])))
    print("failed in the runs: %d" % sum(r["failed"] for r in rows))


def main(argv=None):
    parser = argparse.ArgumentParser(description="re-measure the nine-language matrix")
    parser.add_argument("--out", required=True, help="directory for the fresh runs")
    parser.add_argument("--online-consent", action="store_true",
                        help="affirm the privacy notice: each sample line is sent "
                             "to the online Edge service over the internet")
    parser.add_argument("languages", nargs="*", help="labels to run; default all nine")
    args = parser.parse_args(argv)

    record = shipped()
    wanted = args.languages or [e["label"] for e in record["languages"]]
    known = {e["label"] for e in record["languages"]}
    unknown = [w for w in wanted if w not in known]
    if unknown:
        parser.error("not in the record: %s" % ", ".join(unknown))
    rows = []
    for entry in record["languages"]:
        if entry["label"] not in wanted:
            continue
        print("%s: %s ..." % (entry["label"], entry["voice"]), flush=True)
        row = asyncio.run(one(entry, args.out, record["total_ms_per_language"],
                              online_consent=args.online_consent))
        print("  spoken %d failed %d verify %s placement %s ms"
              % (row["spoken"], row["failed"], row["verify_ok"], row["placement_mean_ms"]),
              flush=True)
        rows.append(row)
    result = {"measured_on": "a fresh run of this archive",
              "bounds": {"max_cps": MAX_CPS, "min_cps": MIN_CPS,
                         "min_speech_ms": MIN_SPEECH_MS},
              "total_ms_per_language": record["total_ms_per_language"],
              "languages": rows}
    os.makedirs(args.out, exist_ok=True)
    path = os.path.join(args.out, "matrix-rerun.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=1)
    summarise(rows)
    print("\nwritten to %s" % path)
    print("shipped record says: fastest %s, lowest coverage %s, would fail %d"
          % (record["summary"]["fastest_cps"], record["summary"]["min_coverage"],
             record["summary"]["would_fail_on_these_bounds"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
