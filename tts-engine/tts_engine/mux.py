"""Putting the dub back onto the picture."""
from __future__ import annotations

import os

from . import audio


def mux_dub(video_path: str, dub_audio: str, out_path: str, mode: str = "replace",
            original_gain_db: float = -12.0, audio_bitrate: str = "192k") -> str:
    """Write a video carrying the dub, as long as the video itself.

    mode="replace" drops the original audio (a dub replaces the voices);
    mode="mix" keeps it under the dub at `original_gain_db` so music and
    effects survive, which is what most dubbing does.

    The picture is never cut to the length of the dub: the audio is padded to
    the video's duration and the output is bounded by the video.
    """
    if not os.path.exists(video_path):
        raise FileNotFoundError(video_path)
    if not os.path.exists(dub_audio):
        raise FileNotFoundError(dub_audio)
    if mode not in ("replace", "mix"):
        raise ValueError("mode must be 'replace' or 'mix'")
    duration_ms = audio.probe_duration_ms(video_path)
    if duration_ms <= 0:
        raise RuntimeError(f"cannot read the duration of {video_path}")
    duration_s = f"{duration_ms / 1000:.3f}"
    used_mode = mode
    if mode == "mix" and not audio.has_audio_stream(video_path):
        used_mode = "replace"  # nothing to mix under the dub

    args = [audio.ffmpeg_bin(), "-v", "error", "-y", "-i", video_path, "-i", dub_audio]
    if used_mode == "replace":
        args += ["-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
                 "-af", "apad", "-t", duration_s,
                 "-c:a", "aac", "-b:a", audio_bitrate, out_path]
    else:
        args += ["-filter_complex",
                 f"[0:a:0]volume={original_gain_db}dB[bg];"
                 f"[bg][1:a:0]amix=inputs=2:duration=first:dropout_transition=0,apad[a]",
                 "-map", "0:v:0", "-map", "[a]", "-c:v", "copy",
                 "-t", duration_s, "-c:a", "aac", "-b:a", audio_bitrate, out_path]
    try:
        audio._run(args, timeout=audio.tool_timeout(audio.ENCODE_TIMEOUT_S))
    except Exception:
        if os.path.exists(out_path):
            os.remove(out_path)  # never leave a half-written file behind
        raise
    return out_path
