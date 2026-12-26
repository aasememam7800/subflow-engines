"""Measure how fast a cancel takes effect, in the two cases the contract names.

Run from the package root:  python3 tools/measure_cancel.py [trials]

Case 1, a provider request in flight: a run is started with a provider that takes
a second per cue, and the cancel flag flips 0.25 s in. The number is the wall time
from the cancel being visible to dub_targets raising RunCancelled.

Case 2, an external tool step: ffmpeg is encoding a 90 s track and the cancel
flag flips 0.25 s in. The number is the wall time from the cancel being visible to
audio.encode_mp3 raising ToolCancelled, which is the step that used to run to its
own 1800 s limit with no way to stop it.

Both numbers go into measurements.json as the `cancel-bounds` artefact, and the
manifest is regenerated from code, so the shipped numbers and the shipped manifest
cannot disagree. Nothing here is written by the engine at runtime.
"""
import asyncio
import json
import os
import sys
import threading
import time

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import importlib  # noqa: E402

from tts_engine import audio, contract  # noqa: E402

dub = importlib.import_module("tts_engine.dub")  # the package exports a function named dub
from tts_engine.providers.tone import ToneProvider  # noqa: E402
from tts_engine.targets import Target  # noqa: E402

TRIALS = int(sys.argv[1]) if len(sys.argv) > 1 else 10
CANCEL_AFTER_S = 0.25


class SlowProvider(ToneProvider):
    """A provider whose requests take long enough for a cancel to land inside one."""

    def __init__(self, per_cue_s: float = 1.0):
        super().__init__()
        self.per_cue_s = per_cue_s

    async def synthesize(self, text, voice, out_path):
        await asyncio.sleep(self.per_cue_s)
        return await super().synthesize(text, voice, out_path)


def _srt(path: str, cues: int = 6) -> str:
    lines = []
    for i in range(cues):
        lines.append(f"{i + 1}\n00:00:{i:02d},000 --> 00:00:{i + 1:02d},000\nline number {i + 1}")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n\n".join(lines) + "\n")
    return path


def measure_synthesis(work: str) -> float:
    """A cancel that lands while a one-second request is in flight."""
    src = _srt(os.path.join(work, "synth.srt"))
    clock = {"cancelled_at": None, "flag": False}

    def flip():
        clock["cancelled_at"] = time.monotonic()
        clock["flag"] = True

    threading.Timer(CANCEL_AFTER_S, flip).start()

    def cancel():
        return clock["flag"]

    async def run():
        opts = dub.DubOptions(voice="tone-en", out_dir=os.path.join(work, "out-synth"),
                              provider="tone", max_parallel=2, job_id="cancel-synthesis")
        await dub.dub_targets(src, [Target("en", "tone-en")], opts, SlowProvider(),
                              cancel=cancel)

    try:
        asyncio.run(run())
    except dub.RunCancelled:
        pass
    else:
        raise SystemExit("the synthesis case did not cancel")
    if clock["cancelled_at"] is None:
        raise SystemExit("the cancel never became visible")
    return (time.monotonic() - clock["cancelled_at"]) * 1000.0


def measure_step(work: str) -> float:
    sr = audio.SR
    seconds = 900   # long enough that the encode is still running at the cancel
    pcm = (0.1 * np.sin(2 * np.pi * 220.0 * np.arange(sr * seconds) / sr) * 32767).astype(np.int16)
    wav = os.path.join(work, "long.wav")
    audio.write_wav(wav, pcm, sr)
    mp3 = os.path.join(work, "long.mp3")
    clock = {"cancelled_at": None, "flag": False}

    def flip():
        clock["cancelled_at"] = time.monotonic()
        clock["flag"] = True

    threading.Timer(CANCEL_AFTER_S, flip).start()

    def cancel():
        return clock["flag"]

    audio.set_cancel_check(cancel)
    try:
        audio.encode_mp3(wav, mp3)
    except audio.ToolCancelled:
        pass
    else:
        raise SystemExit("the tool-step case did not cancel")
    finally:
        audio.clear_cancel_check()
    return (time.monotonic() - clock["cancelled_at"]) * 1000.0


def main() -> int:
    import tempfile

    work = tempfile.mkdtemp(prefix="cancel-measure-")
    synthesis, step = [], []
    for _ in range(TRIALS):
        synthesis.append(round(measure_synthesis(work), 1))
    for _ in range(TRIALS):
        step.append(round(measure_step(work), 1))
    values = {"synthesis_ms": max(synthesis), "step_ms": max(step), "trials": TRIALS,
              "synthesis_samples": synthesis, "step_samples": step,
              "cancel_after_ms": int(CANCEL_AFTER_S * 1000),
              # What the engine can promise without a measurement: how long until a
              # cancel is noticed at all, which is each path's poll interval.
              "detection_bound_ms": max(dub.CANCEL_POLL_S, audio.TOOL_POLL_S) * 1000}

    measurements_path = os.path.join(ROOT, "measurements.json")
    with open(measurements_path, encoding="utf-8") as fh:
        record = json.load(fh)
    record.setdefault("artefacts", {})["cancel-bounds"] = {
        "kind": "cancellation_measurement",
        "recorded_at": contract._today(),
        "version": contract.VERSION,
        "evidence": (f"{TRIALS} trials per case; a cancel raised {values['cancel_after_ms']} ms "
                     f"into a run, measured to the moment the run returned"),
        "how_to_reproduce": "python3 tools/measure_cancel.py 3",
        "values": values,
    }
    from tts_engine.provenance import measurement_provenance
    record["provenance"] = measurement_provenance()
    with open(measurements_path, "w", encoding="utf-8") as fh:
        json.dump(record, fh, ensure_ascii=False, indent=2)
        fh.write("\n")

    engine = contract.Engine(state_path=os.path.join(work, "state.json"))
    manifest = engine.build_manifest()
    with open(os.path.join(ROOT, "manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    print(json.dumps({"values": values,
                      "manifest_cancellation": manifest["cancellation"]},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
