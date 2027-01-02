"""Media probe: container/codecs/tracks/duration via ffprobe. — سراج

The engine carries no FFmpeg of its own: ffprobe comes from the
host program's FFmpeg, passed by the host as an explicit path.
There is no PATH search and no environment fallback — a missing
path, or a path that is not a file, is the named refusal
``probe_missing`` before anything runs. (Playback is separate:
libmpv decodes with its own internal libraries.) The parser is
pure: it classifies what ffprobe reported and invents nothing — an
unknown duration stays null, an untagged language stays empty.
"""
from __future__ import annotations

import json
import math
import os
import subprocess
import time
from pathlib import Path

from .player import PlayerError

# Announced format families. Presence here is a claim the format
# matrix (formats-measurement-2027-01-02.json) measures with real
# generated files; DRM-protected and licence-restricted codecs are
# explicit limits, never claimed.
CONTAINER_FAMILIES = (
    "mp4", "mkv", "webm", "mov", "avi", "ts", "m2ts", "flv", "wmv",
    "mpg", "mpeg", "3gp", "ogv", "mp3", "m4a", "aac", "flac", "ogg",
    "opus", "wav", "wma", "aiff", "mka",
)
VIDEO_CODECS = (
    "h264", "hevc", "vp8", "vp9", "av1", "mpeg4", "mpeg2video",
    "theora", "wmv3", "prores", "mjpeg",
)
AUDIO_CODECS = (
    "aac", "mp3", "opus", "vorbis", "flac", "pcm_s16le", "ac3",
    "eac3", "dts", "wmav2", "alac",
)
SUBTITLE_CODECS = ("subrip", "ass", "mov_text", "webvtt", "hdmv_pgs_subtitle")


def _num(value):
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _fps(rate):
    if not rate or "/" not in str(rate):
        return _num(rate)
    top, _, bottom = str(rate).partition("/")
    top, bottom = _num(top), _num(bottom)
    if top is None or not bottom:
        return None
    return round(top / bottom, 3)


def parse_probe(payload: dict) -> dict:
    """Classify one ffprobe JSON payload; pure and total."""
    if not isinstance(payload, dict):
        raise PlayerError("probe_shape", "ffprobe payload is not an object")
    fmt = payload.get("format") or {}
    streams = payload.get("streams") or []
    tracks = []
    for stream in streams:
        if not isinstance(stream, dict):
            continue
        kind = stream.get("codec_type") or "unknown"
        tags = stream.get("tags") or {}
        disposition = stream.get("disposition") or {}
        tracks.append({
            "index": stream.get("index"),
            "kind": kind,
            "codec": stream.get("codec_name") or "",
            "language": tags.get("language") or "",
            "title": tags.get("title") or "",
            "default": bool(disposition.get("default")),
            "forced": bool(disposition.get("forced")),
            "width": stream.get("width"),
            "height": stream.get("height"),
            "fps": _fps(stream.get("avg_frame_rate")
                        or stream.get("r_frame_rate")),
            "channels": stream.get("channels"),
            "sample_rate": _num(stream.get("sample_rate")),
            "bit_rate": _num(stream.get("bit_rate")),
            "duration_seconds": _num(stream.get("duration")),
        })
    duration = _num(fmt.get("duration"))
    if duration is None:
        known = [t["duration_seconds"] for t in tracks
                 if t["duration_seconds"] is not None]
        duration = max(known) if known else None
    return {
        "container": fmt.get("format_name") or "",
        "duration_seconds": duration,
        "size_bytes": _num(fmt.get("size")),
        "bit_rate": _num(fmt.get("bit_rate")),
        "tracks": tracks,
        "video": [t for t in tracks if t["kind"] == "video"],
        "audio": [t for t in tracks if t["kind"] == "audio"],
        "subtitle": [t for t in tracks if t["kind"] == "subtitle"],
        "playable_by_declaration": bool(tracks) and all(
            t["codec"] in VIDEO_CODECS + AUDIO_CODECS + SUBTITLE_CODECS
            for t in tracks),
    }


def _kill_tree(child):
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(child.pid), "/T", "/F"],
                       capture_output=True)
    else:
        child.kill()
    try:
        child.wait(timeout=5)
    except subprocess.TimeoutExpired:
        child.kill()
        child.wait()


def probe_file(path, ffprobe=None, timeout=30, cancel=None) -> dict:
    """Probe ``path`` with the host-supplied ffprobe at ``ffprobe``.

    ``ffprobe`` is an explicit path into the host program's FFmpeg;
    it is never looked up on PATH or in the environment. ``cancel``
    is polled while ffprobe runs; when it fires the child is killed
    and the named refusal ``cancelled`` is raised, so the caller is
    never held for the full probe timeout after cancelling.
    """
    if not ffprobe or not Path(ffprobe).is_file():
        raise PlayerError(
            "probe_missing",
            "ffprobe must be passed explicitly as a path into the "
            "host program's FFmpeg; the engine has no FFmpeg of its "
            "own and does not search PATH"
            + (f" (got {ffprobe!r})" if ffprobe else ""))
    exe = ffprobe
    target = Path(path)
    if not target.is_file():
        raise PlayerError("file_not_found", str(path))
    try:
        child = subprocess.Popen(
            [str(exe), "-v", "error", "-show_format", "-show_streams",
             "-of", "json", str(target)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace")
    except OSError as exc:
        raise PlayerError("probe_failed", str(exc)) from exc
    deadline = time.monotonic() + timeout
    while True:
        try:
            stdout, stderr = child.communicate(timeout=0.02)
            break
        except subprocess.TimeoutExpired:
            if cancel is not None:
                try:
                    fired = bool(cancel())
                except Exception as exc:
                    _kill_tree(child)
                    raise PlayerError("cancel_hook_failed",
                                      str(exc)) from exc
                if fired:
                    _kill_tree(child)
                    raise PlayerError("cancelled",
                                      "probe cancelled; ffprobe killed")
            if time.monotonic() >= deadline:
                _kill_tree(child)
                raise PlayerError(
                    "probe_failed",
                    f"ffprobe timed out after {timeout} s")
    if child.returncode != 0:
        tail = (stderr or "").strip().splitlines()[-1:] or [""]
        raise PlayerError("unsupported_media",
                          f"ffprobe refused the file: {tail[0]}")
    try:
        payload = json.loads(stdout)
    except json.JSONDecodeError as exc:
        raise PlayerError("probe_shape", str(exc)) from exc
    result = parse_probe(payload)
    result["path"] = str(target)
    if not result["tracks"]:
        raise PlayerError("unsupported_media",
                          "no audio/video/subtitle streams found")
    return result
