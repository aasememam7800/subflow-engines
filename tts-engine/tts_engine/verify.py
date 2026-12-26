"""Independent check of a finished dub.

The verifier does not trust the planner: it reads the rendered track, finds
where the speech actually starts in it, and compares that with what the report
claims. That catches a placement bug the unit tests would miss.
"""
from __future__ import annotations

import json
import os
from typing import List, Optional

import numpy as np

from . import audio, subtitles

THRESHOLDS = {
    "max_onset_offset_ms": 120,
    "mean_onset_offset_ms": 60,
    "max_duration_error_ms": 250,
    "max_clip_fraction": 0.001,
}


def _threshold(env: np.ndarray) -> np.ndarray:
    if env.size == 0:
        return np.array([], dtype=bool)
    peak = float(np.max(env))
    floor = float(np.percentile(env, 5))
    return env > max(floor + 10.0, peak - 30.0)


def _envelope(pcm: np.ndarray, sr: int = audio.SR, frame_ms: int = 10):
    env = audio.rms_envelope(pcm, sr, frame_ms)
    return env, _threshold(env), frame_ms


def find_onset(active: np.ndarray, expected_ms: int, frame_ms: int = 10,
               back_ms: int = 250, forward_ms: int = 350,
               floor_ms: int = 0, min_silence_frames: int = 2,
               min_active_frames: int = 3) -> Optional[int]:
    """First real speech start near expected_ms, in milliseconds.

    The search never opens before `floor_ms` (the end of the previous cue's
    speech plus the minimum gap), so a word gap inside the previous cue cannot
    be mistaken for this cue's start. A candidate needs ~30 ms of sound, not a
    single loud frame.
    """
    if active.size == 0:
        return None
    lo = max(0, int(max(expected_ms - back_ms, floor_ms) / frame_ms))
    hi = min(len(active), int((expected_ms + forward_ms) / frame_ms))
    if hi - lo < min_active_frames:
        return None
    if lo == 0 and active[0]:
        return 0 if active[:min_active_frames].all() else None
    silence_run = 0 if active[lo] else 1
    if lo > 0 and active[lo]:
        # the window opened inside a gap that ended at the floor: real onset
        before = active[max(0, lo - min_silence_frames):lo]
        if before.size == 0 or not bool(before.any()):
            silence_run = min_silence_frames
    for i in range(lo, hi - min_active_frames + 1):
        if active[i] and silence_run >= min_silence_frames:
            # a soft attack can drop one frame; count sound in a short window
            window = active[i:i + min_active_frames + 2]
            if int(window.sum()) >= min_active_frames:
                return i * frame_ms
        silence_run = 0 if active[i] else silence_run + 1
    return None


def measure_span(active: np.ndarray, onset_ms: int, frame_ms: int, limit_ms: int,
                 max_gap_ms: int = 400) -> int:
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


def _resolve(base_dir: str, path: str) -> str:
    """Find a reported file: absolute, relative to the run, or by its own name.

    The third case keeps reports written by older runs (paths relative to the
    engine directory) working, and makes a copied run directory self-contained.
    """
    if os.path.isabs(path):
        return path
    direct = os.path.join(base_dir, path)
    if os.path.exists(direct):
        return direct
    by_name = os.path.join(base_dir, os.path.basename(path))
    return by_name if os.path.exists(by_name) else direct


def readback(path: str, kind: str, expected: Optional[dict] = None) -> dict:
    """Read a written file back and parse it.

    An output is only marked verified when this passes: the bytes on disk are
    decoded or parsed again, not trusted from the report that wrote them.
    """
    expected = expected or {}
    if not os.path.exists(path):
        return {"ok": False, "detail": "file missing"}
    try:
        if kind == "audio":
            sr = int(expected.get("sample_rate") or audio.SR)
            _, samples, _ = audio.analyze_stream(path, sr)
            if samples <= 0:
                return {"ok": False, "detail": "decoded 0 samples"}
            measured = int(round(samples * 1000 / sr))
            want = expected.get("total_ms")
            if want and abs(measured - want) > 250:
                return {"ok": False,
                        "detail": f"decoded {measured} ms, report says {want} ms"}
            return {"ok": True, "detail": f"decoded {measured} ms of audio"}
        if kind == "subtitles":
            with open(path, "r", encoding="utf-8") as fh:
                text = fh.read()
            cues = subtitles.parse_subtitles(text)
            if not cues:
                return {"ok": False, "detail": "parsed 0 cues"}
            problems = subtitles.check_timeline(cues)
            if problems:
                return {"ok": False, "detail": "; ".join(problems)}
            want = expected.get("cues")
            if want is not None and len(cues) != want:
                return {"ok": False, "detail": f"parsed {len(cues)} cues, expected {want}"}
            return {"ok": True, "detail": f"parsed {len(cues)} cues"}
        if kind == "video":
            measured = audio.probe_duration_ms(path)
            if measured <= 0:
                return {"ok": False, "detail": "the container reports no duration"}
            want = expected.get("duration_ms")
            if want and abs(measured - want) > 1000:
                return {"ok": False,
                        "detail": f"the video runs {measured} ms, the dub says {want} ms"}
            return {"ok": True, "detail": f"decoded {measured} ms of video"}
        if kind in ("report", "structured", "text"):
            # contract 1.2: `report` is not a file kind; the JSON is `structured`
            # and the Markdown rendering is `text`. The old name still reads.
            if kind == "text" or (kind == "report" and not path.endswith(".json")):
                with open(path, "r", encoding="utf-8") as fh:
                    rendered = fh.read()
                if not rendered.strip():
                    return {"ok": False, "detail": "the rendered report is empty"}
                return {"ok": True,
                        "detail": f"read {len(rendered.splitlines())} lines of rendered report"}
            if path.endswith(".json"):
                with open(path, "r", encoding="utf-8") as fh:
                    data = json.load(fh)
                missing = [k for k in ("cues", "totals", "files") if k not in data]
                if missing:
                    return {"ok": False, "detail": "report missing " + ", ".join(missing)}
                return {"ok": True, "detail": f"parsed report with {len(data['cues'])} cues"}
            with open(path, "r", encoding="utf-8") as fh:
                text = fh.read()
            if not text.strip():
                return {"ok": False, "detail": "report is empty"}
            return {"ok": True, "detail": f"read {len(text)} characters of report"}
        return {"ok": False, "detail": f"no reader for kind {kind}"}
    except Exception as exc:  # a file that cannot be read back is not a delivery
        return {"ok": False, "detail": f"{type(exc).__name__}: {exc}"}


def verify_dir(dub_dir: str) -> dict:
    dub_dir = os.path.abspath(dub_dir)
    report_path = os.path.join(dub_dir, "report.json")
    if not os.path.exists(report_path):
        found = sorted(f for f in os.listdir(dub_dir) if f.startswith("report") and f.endswith(".json"))
        if len(found) != 1:
            raise FileNotFoundError(
                f"{dub_dir} has no report.json and {len(found)} report*.json files; name the one to verify")
        report_path = os.path.join(dub_dir, found[0])
    with open(report_path, "r", encoding="utf-8") as fh:
        report = json.load(fh)
    sr = report.get("sample_rate", audio.SR)
    # streamed, so a two-hour track costs a block of memory, not the whole file
    env, total_samples, clipped = audio.analyze_stream(
        _resolve(dub_dir, report["files"]["wav"]), sr)
    measured_total = int(round(total_samples * 1000 / sr))
    active = _threshold(env)
    frame_ms = 10

    min_gap = int(report.get("config", {}).get("min_gap_ms", 40))
    clips_dir = report.get("clips_dir")
    cues = [c for c in report["cues"] if c["speech_ms"] > 0]
    per_cue = []
    unmatched = []
    onset_offsets: List[int] = []
    length_diffs: List[int] = []
    previous_end = -min_gap
    attack_unknown = 0
    for i, cue in enumerate(cues):
        # The clip keeps a short guard band of silence, so the sound starts a
        # little after the cue. Measure that attack from the clip itself and
        # judge placement, not the guard band.
        attack = 0
        clip_name = cue.get("clip")
        if clip_name and clips_dir:
            clip_path = _resolve(dub_dir, os.path.join(clips_dir, clip_name))
            if os.path.exists(clip_path):
                clip_env, _, _ = audio.analyze_stream(clip_path, sr)
                clip_active = _threshold(clip_env)
                idx = int(np.argmax(clip_active)) if clip_active.size and clip_active.any() else 0
                attack = int(idx * frame_ms)
            else:
                attack_unknown += 1
        else:
            attack_unknown += 1
        expected = cue["placed_start_ms"] + attack
        floor = max(0, previous_end + min_gap)
        onset = find_onset(active, expected, frame_ms, floor_ms=floor)
        previous_end = max(previous_end, cue["placed_end_ms"])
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

    srt_problems: List[str] = []
    srt_path = report["files"].get("srt")
    retimed = []
    if srt_path and os.path.exists(_resolve(dub_dir, srt_path)):
        with open(_resolve(dub_dir, srt_path), "r", encoding="utf-8") as fh:
            retimed = subtitles.parse_subtitles(fh.read())
        srt_problems = subtitles.check_timeline(retimed)
        expected_count = report["totals"].get("srt_expected_cues", len(cues))
        if len(retimed) != expected_count:
            srt_problems.append(f"retimed subtitle has {len(retimed)} cues, expected {expected_count}")
        expected_texts = [" ".join(c["text"].split()) for c in report["cues"]
                          if c["status"] != "skipped_empty"]
        got_texts = [" ".join(c.text.split()) for c in retimed]
        if expected_texts != got_texts:
            srt_problems.append("retimed subtitle text does not match the source lines")

    onset_abs = [abs(v) for v in onset_offsets]
    result = {
        "dir": dub_dir,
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
        "failed_cues": report["totals"].get("failed", 0),
        "attack_unknown_cues": attack_unknown,
        "overlaps": report["totals"].get("overlaps", 0),
        "overlap_ms": report["totals"].get("overlap_ms", 0),
        "srt_problems": srt_problems,
        "clip_fraction": round(clipped / total_samples, 6) if total_samples else 0.0,
        "thresholds": THRESHOLDS,
    }
    ok = True
    reasons = []
    if result["failed_cues"]:
        ok = False
        reasons.append(f"{result['failed_cues']} cue(s) failed to synthesize")
    if result["overlaps"]:
        ok = False
        reasons.append(f"{result['overlaps']} cue(s) overlap ({result['overlap_ms']} ms of doubled speech)")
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
