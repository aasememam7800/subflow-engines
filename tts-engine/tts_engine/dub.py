"""Turning a subtitle file into a synchronized dubbed track."""
from __future__ import annotations

import asyncio
import datetime as _dt
import json
import os
from dataclasses import dataclass, field, asdict
from typing import Dict, List, Optional

import numpy as np

from . import audio, subtitles
from .models import Cue, SynthResult
from .providers.base import TTSProvider
from .sync import (STATUS_SKIPPED, CuePlan, SyncOptions, find_overlaps,
                   plan_placement, retimed_cues)

VERSION = "0.1.0"


@dataclass
class DubOptions:
    voice: str
    out_dir: str
    provider: str = "edge"
    sr: int = audio.SR
    fmt: str = "mp3"                # "mp3" or "wav"
    max_parallel: int = 4
    strip_markup: bool = True
    wrap: int = 42
    target_rms_dbfs: float = -20.0
    max_gain_db: float = 12.0
    total_ms: Optional[int] = None
    keep_clips: bool = True
    sync: SyncOptions = field(default_factory=SyncOptions)


def _level_match(pcm: np.ndarray, opts: DubOptions) -> np.ndarray:
    if pcm.size == 0:
        return pcm
    gain = opts.target_rms_dbfs - audio.rms_dbfs(pcm)
    gain = min(gain, opts.max_gain_db)
    gain = max(gain, -24.0)
    out = audio.apply_gain(pcm, gain)
    peak = audio.peak_dbfs(out)
    if peak > -1.0:
        out = audio.apply_gain(out, -1.0 - peak)
    return out


async def _synthesize_all(provider: TTSProvider, voice: str, jobs: List[tuple],
                          work_dir: str, ext: str, max_parallel: int):
    sem = asyncio.Semaphore(max(1, max_parallel))
    results: Dict[int, SynthResult] = {}
    errors: Dict[int, str] = {}

    async def one(index: int, text: str) -> None:
        path = os.path.join(work_dir, f"cue_{index:04d}{ext}")
        async with sem:
            try:
                results[index] = await provider.synthesize(text, voice, path)
            except Exception as exc:  # recorded per cue, the run continues
                errors[index] = f"{type(exc).__name__}: {exc}"

    await asyncio.gather(*(one(i, t) for i, t in jobs))
    return results, errors


def _report_markdown(report: dict) -> str:
    t = report["totals"]
    lines = [
        "# Dub report",
        "",
        f"- Source: `{report['source']}`",
        f"- Voice: `{report['voice']}` ({report['provider']})",
        f"- Cues: {t['cues']} total, {t['spoken']} spoken, {t['skipped']} skipped",
        f"- Time-compressed: {t['compressed']}, overflowed: {t['overflow']}, overlaps: {t['overlaps']}",
        f"- Longest compression: {t['max_rate']}x, mean: {t['mean_rate']}x",
        f"- Track length: {t['total_ms'] / 1000:.2f} s, speech {t['speech_ms'] / 1000:.2f} s",
        "",
        "| cue | slot (s) | natural (s) | rate | placed (s) | status |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for c in report["cues"]:
        lines.append(
            f"| {c['index']} | {c['start_ms'] / 1000:.2f}-{c['end_ms'] / 1000:.2f} "
            f"| {c['natural_ms'] / 1000:.2f} | {c['rate']:.2f} "
            f"| {c['placed_start_ms'] / 1000:.2f}-{c['placed_end_ms'] / 1000:.2f} | {c['status']} |")
    if report.get("warnings"):
        lines += ["", "## Warnings", ""] + [f"- {w}" for w in report["warnings"]]
    return "\n".join(lines) + "\n"


async def dub_file(srt_path: str, opts: DubOptions, provider: TTSProvider) -> dict:
    with open(srt_path, "r", encoding="utf-8-sig") as fh:
        raw = fh.read()
    cues = subtitles.parse_subtitles(raw)
    if not cues:
        raise ValueError(f"no cues parsed from {srt_path}")
    problems = subtitles.check_timeline(cues)
    warnings = list(problems)

    os.makedirs(opts.out_dir, exist_ok=True)
    work_dir = os.path.join(opts.out_dir, "clips")
    os.makedirs(work_dir, exist_ok=True)

    spoken: Dict[int, str] = {}
    for cue in cues:
        text = subtitles.strip_markup(cue.text) if opts.strip_markup else cue.text
        text = " ".join(text.split())
        if text:
            spoken[cue.index] = text

    ext = getattr(provider, "audio_ext", ".mp3")
    jobs = sorted(spoken.items())
    synth, errors = await _synthesize_all(provider, opts.voice, jobs, work_dir, ext, opts.max_parallel)
    for index, err in sorted(errors.items()):
        warnings.append(f"cue {index}: synthesis failed ({err})")

    # Trim each clip to its audible speech: providers pad the start, and an
    # untrimmed pad is exactly the drift the synchroniser is meant to remove.
    naturals: Dict[int, int] = {}
    words = {}
    trimmed_paths: Dict[int, str] = {}
    for index, result in synth.items():
        pcm = audio.decode_pcm(result.audio_path, opts.sr)
        trimmed, lead_ms = audio.trim_silence(pcm, opts.sr)
        if trimmed.size == 0:
            naturals[index] = 0
            words[index] = []
            continue
        trim_path = os.path.join(work_dir, f"cue_{index:04d}.trim.wav")
        audio.write_wav(trim_path, trimmed, opts.sr)
        trimmed_paths[index] = trim_path
        naturals[index] = int(round(len(trimmed) * 1000 / opts.sr))
        words[index] = [type(w)(w.text, max(0, w.start_ms - lead_ms), w.duration_ms)
                        for w in result.words]
    plans = plan_placement(cues, naturals, words, opts.sync, opts.total_ms)
    for plan in plans:
        if plan.cue.index in trimmed_paths:
            plan.audio_path = trimmed_paths[plan.cue.index]

    last_end = max([p.placed_end_ms for p in plans if p.speech_ms] + [0])
    subtitle_end = max(c.end_ms for c in cues)
    if opts.total_ms:
        total_ms = int(opts.total_ms)
    else:
        total_ms = max(last_end, subtitle_end) + opts.sync.tail_ms
    total_ms = max(total_ms, last_end, subtitle_end)

    buffer_len = int(round(total_ms * opts.sr / 1000)) + 1
    mix = np.zeros(buffer_len, dtype=np.int32)
    overlaps_found = 0
    for plan in plans:
        if plan.speech_ms <= 0 or not plan.audio_path:
            continue
        pcm = audio.render_clip(plan.audio_path, plan.rate, opts.sr)
        if pcm.size == 0:
            continue
        pcm = audio.fade(_level_match(pcm, opts), opts.sr, 6, 12)
        offset = int(round(plan.placed_start_ms * opts.sr / 1000))
        end = offset + len(pcm)
        if end > len(mix):
            mix = np.pad(mix, (0, end - len(mix) + opts.sr // 2))
        segment = mix[offset:end]
        overlaps_found += int(np.count_nonzero(segment))
        mix[offset:end] = segment + pcm.astype(np.int32)

    peak = int(np.max(np.abs(mix))) if mix.size else 0
    if peak > 32000:
        mix = (mix.astype(np.float64) * (32000.0 / peak)).astype(np.int32)
        warnings.append("master gain reduced to avoid clipping")
    final = np.clip(mix, -32768, 32767).astype(np.int16)

    wav_path = os.path.join(opts.out_dir, "dub.wav")
    audio.write_wav(wav_path, final, opts.sr)
    files = {"wav": wav_path}
    if opts.fmt == "mp3":
        mp3_path = os.path.join(opts.out_dir, "dub.mp3")
        audio.encode_mp3(wav_path, mp3_path)
        files["mp3"] = mp3_path

    srt_out = os.path.join(opts.out_dir, "dub.srt")
    with open(srt_out, "w", encoding="utf-8") as fh:
        fh.write(subtitles.write_srt(retimed_cues(plans), opts.wrap))
    files["srt"] = srt_out

    word_map = {p.cue.index: p.words for p in plans if p.words}
    vtt_out = os.path.join(opts.out_dir, "dub.words.vtt")
    with open(vtt_out, "w", encoding="utf-8") as fh:
        fh.write(subtitles.write_karaoke_vtt(retimed_cues(plans), word_map, opts.wrap))
    files["words_vtt"] = vtt_out

    spoken_plans = [p for p in plans if p.speech_ms > 0]
    rates = [p.rate for p in spoken_plans]
    totals = {
        "cues": len(cues),
        "spoken": len(spoken_plans),
        "skipped": sum(1 for p in plans if p.status == STATUS_SKIPPED),
        "compressed": sum(1 for p in spoken_plans if p.status == "compressed"),
        "overflow": sum(1 for p in spoken_plans if p.status == "overflow"),
        "overlaps": len(find_overlaps(plans)),
        "total_ms": total_ms,
        "speech_ms": sum(p.speech_ms for p in spoken_plans),
        "max_rate": round(max(rates), 3) if rates else 1.0,
        "mean_rate": round(sum(rates) / len(rates), 3) if rates else 1.0,
        "failed": len(errors),
    }
    warnings += find_overlaps(plans)

    report = {
        "engine": {"name": "tts_engine", "version": VERSION},
        "created_at": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
        "source": os.path.abspath(srt_path),
        "provider": provider.name,
        "voice": opts.voice,
        "sample_rate": opts.sr,
        "config": {
            "max_speed": opts.sync.max_speed,
            "min_gap_ms": opts.sync.min_gap_ms,
            "start_mode": opts.sync.start_mode,
            "overflow_policy": opts.sync.overflow_policy,
            "max_shift_ms": opts.sync.max_shift_ms,
            "strip_markup": opts.strip_markup,
            "target_rms_dbfs": opts.target_rms_dbfs,
            "max_parallel": opts.max_parallel,
        },
        "totals": totals,
        "cues": [p.to_dict() for p in plans],
        "files": files,
        "warnings": warnings,
    }
    json_path = os.path.join(opts.out_dir, "report.json")
    with open(json_path, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)
    md_path = os.path.join(opts.out_dir, "report.md")
    with open(md_path, "w", encoding="utf-8") as fh:
        fh.write(_report_markdown(report))
    report["files"]["report_json"] = json_path
    report["files"]["report_md"] = md_path
    return report
