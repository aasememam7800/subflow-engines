"""Measure what a dub costs on disk, as a basis rather than one track's figure.

Run from the package root:  python3 tools/measure_resources.py

A single MB/min figure is one track's number published as the engine's: two
tracks of the same length carry different numbers of cues, and the clips are what
makes the difference. So this measures, at two lengths and with clips both kept
and dropped:

* published MB per minute of audio: the files a run leaves in place (wav, mp3,
  srt, words.vtt, the two reports) - this does not depend on cue count;
* clip KB per cue: the per-cue wavs, which do;
* peak RSS for the whole run.

The numbers and their samples go into measurements.json as the `disk-basis`
artefact, and the manifest is regenerated from code.
"""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import asyncio  # noqa: E402
import importlib  # noqa: E402

from tts_engine import contract  # noqa: E402
from tts_engine.mem import peak_rss_kb  # noqa: E402

dub = importlib.import_module("tts_engine.dub")
from tts_engine.providers.tone import ToneProvider  # noqa: E402

MINUTES = (10, 40)
CUES_PER_MINUTE = 15  # a cue every four seconds, the density this engine's samples carry


def build_srt(path: str, minutes: int) -> tuple:
    cues, seconds = [], minutes * 60
    step = max(1, seconds // (minutes * CUES_PER_MINUTE))
    index = 1
    for start in range(0, seconds - step, step):
        end = min(seconds, start + step - 1)
        cues.append(f"{index}\n{_stamp(start)} --> {_stamp(end)}\n"
                    f"line {index} of the measuring track\n")
        index += 1
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(cues) + "\n")
    return path, len(cues)


def _stamp(seconds: int) -> str:
    return f"00:{seconds // 60:02d}:{seconds % 60:02d},000"


def measure(minutes: int, keep_clips: bool) -> dict:
    work = tempfile.mkdtemp(prefix="disk-measure-")
    src, cue_count = build_srt(os.path.join(work, "in.srt"), minutes)
    out = os.path.join(work, "out")
    # The engine's own measurement, not a second one written here: a tool that
    # measures with its own call can carry a defect the engine has already fixed,
    # and this one did. ru_maxrss is inherited across fork and exec, so a `before`
    # reading taken that way is the parent's peak, and max(before, after) then
    # reports the harness no matter what the run did.
    before = peak_rss_kb()
    opts = dub.DubOptions(voice="tone-en", out_dir=out, provider="tone", max_parallel=4,
                          keep_clips=keep_clips, fmt="mp3", job_id="disk")
    report = asyncio.run(dub.dub_file(src, opts, ToneProvider()))
    peak = max(before, peak_rss_kb())
    published = 0
    clips = 0
    for base, _dirs, files in os.walk(out):
        for name in files:
            size = os.path.getsize(os.path.join(base, name))
            if os.path.basename(base) == "clips" or os.sep + "clips" + os.sep in base:
                clips += size
            elif not name.endswith(".lock"):
                published += size
    minutes_of_audio = report["totals"]["total_ms"] / 60000.0
    return {
        "minutes": minutes,
        "cues": cue_count,
        "keep_clips": keep_clips,
        "published_mb_per_minute": round(published / 1e6 / minutes_of_audio, 2),
        "clip_kb_per_cue": round(clips / 1024.0 / cue_count, 1),
        "clip_seconds_per_cue": round(
            sum(c["speech_ms"] for c in report["cues"]) / 1000.0 / cue_count, 2),
        "ram_mb": round(peak / 1024.0, 1),
    }


def main() -> int:
    rows = []
    for minutes in MINUTES:
        rows.append(measure(minutes, keep_clips=True))
        rows.append(measure(minutes, keep_clips=False))
    published = [r["published_mb_per_minute"] for r in rows]
    per_cue = [r["clip_kb_per_cue"] for r in rows if r["keep_clips"]]
    ram = max(r["ram_mb"] for r in rows)
    values = {
        "published_mb_per_minute": max(published),
        "published_samples": published,
        "clip_kb_per_cue": max(per_cue),
        "clip_seconds_per_cue": max(r["clip_seconds_per_cue"] for r in rows),
        "clip_samples": per_cue,
        "ram_mb": ram,
        "tolerance_fraction": 0.15,
        "lengths_minutes": list(MINUTES),
        "cues_per_minute": CUES_PER_MINUTE,
    }

    path = os.path.join(ROOT, "measurements.json")
    with open(path, encoding="utf-8") as fh:
        record = json.load(fh)
    record.setdefault("artefacts", {})["disk-basis"] = {
        "kind": "resource_measurement",
        "recorded_at": contract._today(),
        "version": contract.VERSION,
        "evidence": ("published MB per minute of audio and clip KB per cue, measured at "
                     + " and ".join(f"{m} minutes" for m in MINUTES)
                     + f", {CUES_PER_MINUTE} cues per minute, clips kept and dropped"),
        "how_to_reproduce": "python3 tools/measure_resources.py",
        "values": values,
    }
    # the numbers are evidence about THIS machine: say so in the file, not only in a
    # commit message nobody reads at the point of use
    from tts_engine.provenance import measurement_provenance
    record["provenance"] = measurement_provenance()
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(record, fh, ensure_ascii=False, indent=2)
        fh.write("\n")

    engine = contract.Engine(state_path=os.path.join(tempfile.mkdtemp(), "state.json"))
    manifest = engine.build_manifest()
    with open(os.path.join(ROOT, "manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    print(json.dumps({"rows": rows, "values": values,
                      "manifest_resources": manifest["resources"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
