"""Independent check of a finished dub.

The verifier does not trust the planner: it reads the rendered track, finds
where the speech actually starts in it, and compares that with what the report
claims. That catches a placement bug the unit tests would miss.
"""
from __future__ import annotations

import json
import os
from typing import List, Optional, Tuple

import numpy as np

from . import audio, subtitles

THRESHOLDS = {
    "max_onset_offset_ms": 120,
    "mean_onset_offset_ms": 60,
    "max_duration_error_ms": 250,
    "max_clip_fraction": 0.001,
}


def _envelope(pcm: np.ndarray, sr: int = audio.SR, frame_ms: int = 10):
    env = audio.rms_envelope(pcm, sr, frame_ms)
    if env.size == 0:
        return env, np.array([], dtype=bool), frame_ms
    peak = float(np.max(env))
    floor = float(np.percentile(env, 5))
    threshold = max(floor + 10.0, peak - 30.0)
    return env, env > threshold, frame_ms


def find_onset(active: np.ndarray, expected_ms: int, frame_ms: int = 10,
               back_ms: int = 250, forward_ms: int = 350, min_silence_frames: int = 2):
    """First rising edge of sound near expected_ms, in milliseconds.

    Rising edges rather than segment starts, so a cue is still found when the
    previous cue's speech was merged into the same detected segment.
    """
    if active.size == 0:
        return None
    lo = max(0, int((expected_ms - back_ms) / frame_ms))
    hi = min(len(active), int((expected_ms + forward_ms) / frame_ms))
    if lo == 0 and active[0]:
        return 0  # sound from the very first frame is a valid onset
    silence_run = 0 if active[lo] else 1
    for i in range(lo, hi):
        if active[i]:
            if silence_run >= min_silence_frames:
                return i * frame_ms
            silence_run = 0
        else:
            silence_run += 1
    return None


def measure_span(active: np.ndarray, onset_ms: int, frame_ms: int, limit_ms: int,
                 max_gap_ms: int = 400):
    """End of the speech that starts at onset_ms, allowing natural pauses."""
    start = int(onset_ms / frame_ms)
    limit = min(len(active), int(limit_ms / frame_ms))
    gap = 0
    end = start
    for i in range(start, limit):
        if active[i]:
            end = i
            gap = 0
        else:
            gap += 1
            if gap * frame_ms > max_gap_ms:
                break
    return (end + 1) * frame_ms


def verify_dir(dub_dir: str) -> dict:
    with open(os.path.join(dub_dir, "report.json"), "r", encoding="utf-8") as fh:
        report = json.load(fh)
    pcm = audio.decode_pcm(report["files"]["wav"])
    measured_total = int(round(len(pcm) * 1000 / report.get("sample_rate", audio.SR)))
    env, active, frame_ms = _envelope(pcm, report.get("sample_rate", audio.SR))

    cues = [c for c in report["cues"] if c["speech_ms"] > 0]
    per_cue = []
    unmatched = []
    onset_offsets: List[int] = []
    length_diffs: List[int] = []
    for i, cue in enumerate(cues):
        expected = cue["placed_start_ms"]
        onset = find_onset(active, expected, frame_ms)
        if onset is None:
            unmatched.append(cue["index"])
            continue
        onset_offsets.append(onset - expected)
        next_start = cues[i + 1]["placed_start_ms"] if i + 1 < len(cues) else None
        window_end = cue["placed_end_ms"] + 250
        if next_start is not None:
            window_end = min(window_end, next_start - 10)
        span_end = measure_span(active, onset, frame_ms, window_end)
        gap_ok = next_start is None or (next_start - cue["placed_end_ms"]) > 200
        if gap_ok:
            length_diffs.append((span_end - onset) - cue["speech_ms"])
        per_cue.append({"index": cue["index"], "expected_ms": expected,
                        "measured_ms": onset, "offset_ms": onset - expected})

    srt_problems = []
    srt_path = report["files"].get("srt")
    if srt_path and os.path.exists(srt_path):
        with open(srt_path, "r", encoding="utf-8") as fh:
            retimed = subtitles.parse_subtitles(fh.read())
        srt_problems = subtitles.check_timeline(retimed)
        if len(retimed) != len(cues):
            srt_problems.append(f"retimed subtitle has {len(retimed)} cues, expected {len(cues)}")

    onset_abs = [abs(v) for v in onset_offsets]
    result = {
        "dir": os.path.abspath(dub_dir),
        "voice": report.get("voice"),
        "provider": report.get("provider"),
        "cues_in_report": len(cues),
        "cues_matched": len(per_cue),
        "unmatched_cues": unmatched,
        "duration": {
            "declared_ms": report["totals"]["total_ms"],
            "measured_ms": measured_total,
            "error_ms": measured_total - report["totals"]["total_ms"],
        },
        "onset_offset_ms": {
            "mean_abs": round(float(np.mean(onset_abs)), 1) if onset_abs else None,
            "max_abs": int(max(onset_abs)) if onset_abs else None,
            "per_cue": per_cue,
        },
        "speech_length_error_ms": {
            "mean_abs": round(float(np.mean([abs(v) for v in length_diffs])), 1) if length_diffs else None,
            "max_abs": int(max((abs(v) for v in length_diffs), default=0)) if length_diffs else None,
            "samples": len(length_diffs),
        },
        "speech_edges_found": int(np.sum(active[1:] & ~active[:-1])) if active.size else 0,
        "srt_problems": srt_problems,
        "clip_fraction": round(audio.clip_fraction(pcm), 6),
        "thresholds": THRESHOLDS,
    }
    ok = True
    reasons = []
    if result["onset_offset_ms"]["max_abs"] is None or result["onset_offset_ms"]["max_abs"] > THRESHOLDS["max_onset_offset_ms"]:
        ok = False
        reasons.append("onset offset out of tolerance")
    if result["onset_offset_ms"]["mean_abs"] is None or result["onset_offset_ms"]["mean_abs"] > THRESHOLDS["mean_onset_offset_ms"]:
        ok = False
        reasons.append("mean onset offset out of tolerance")
    if abs(result["duration"]["error_ms"]) > THRESHOLDS["max_duration_error_ms"]:
        ok = False
        reasons.append("rendered length differs from the reported length")
    if result["srt_problems"]:
        ok = False
        reasons.append("retimed subtitles are not clean")
    if result["clip_fraction"] > THRESHOLDS["max_clip_fraction"]:
        ok = False
        reasons.append("clipping")
    if unmatched:
        ok = False
        reasons.append(f"{len(unmatched)} cue(s) not found in the track")
    result["ok"] = ok
    result["reasons"] = reasons
    return result
