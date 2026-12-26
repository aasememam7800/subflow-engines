"""Audio helpers: ffmpeg/ffprobe wrappers and sample-accurate PCM work."""
from __future__ import annotations

import os
import shutil
import subprocess
import wave
from typing import Optional

import numpy as np

SR = 24000
_FALLBACK_FFMPEG = "/opt/instinct/media/bin/ffmpeg"
_FALLBACK_FFPROBE = "/opt/instinct/media/bin/ffprobe"


def ffmpeg_bin() -> str:
    return os.environ.get("TTS_FFMPEG") or shutil.which("ffmpeg") or _FALLBACK_FFMPEG


def ffprobe_bin() -> str:
    return os.environ.get("TTS_FFPROBE") or shutil.which("ffprobe") or _FALLBACK_FFPROBE


def _run(args: list, stdin: Optional[bytes] = None) -> bytes:
    proc = subprocess.run(args, input=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if proc.returncode != 0:
        raise RuntimeError(f"{args[0]} failed ({proc.returncode}): {proc.stderr.decode('utf-8', 'replace')[-800:]}")
    return proc.stdout


def probe_duration_ms(path: str) -> int:
    out = _run([ffprobe_bin(), "-v", "error", "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1", path])
    try:
        return int(round(float(out.decode().strip()) * 1000))
    except ValueError:
        return 0


def has_audio_stream(path: str) -> bool:
    out = _run([ffprobe_bin(), "-v", "error", "-select_streams", "a",
                "-show_entries", "stream=index", "-of", "csv=p=0", path])
    return bool(out.strip())


def decode_pcm(path: str, sr: int = SR) -> np.ndarray:
    """Decode any audio file to mono int16 PCM at sr."""
    raw = _run([ffmpeg_bin(), "-v", "error", "-i", path, "-vn", "-f", "s16le",
                "-acodec", "pcm_s16le", "-ac", "1", "-ar", str(sr), "-"])
    return np.frombuffer(raw, dtype="<i2").astype(np.int16, copy=True)


def render_clip(path: str, rate: float = 1.0, sr: int = SR) -> np.ndarray:
    """Decode a clip, time-compressing it with atempo when rate != 1 (pitch kept)."""
    if abs(rate - 1.0) < 1e-6:
        return decode_pcm(path, sr)
    rate = min(4.0, max(0.25, float(rate)))
    raw = _run([ffmpeg_bin(), "-v", "error", "-i", path, "-vn",
                "-filter:a", f"atempo={rate:.6f}", "-f", "s16le",
                "-acodec", "pcm_s16le", "-ac", "1", "-ar", str(sr), "-"])
    return np.frombuffer(raw, dtype="<i2").astype(np.int16, copy=True)


def write_wav(path: str, pcm: np.ndarray, sr: int = SR) -> None:
    pcm = np.asarray(pcm, dtype="<i2")
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())


def encode_mp3(wav_path: str, mp3_path: str, bitrate: str = "192k") -> None:
    _run([ffmpeg_bin(), "-v", "error", "-y", "-i", wav_path, "-vn",
          "-codec:a", "libmp3lame", "-b:a", bitrate, mp3_path])


def to_dbfs(value: float) -> float:
    return 20.0 * np.log10(max(value, 1e-9))


def rms_dbfs(pcm: np.ndarray) -> float:
    if pcm.size == 0:
        return -120.0
    x = pcm.astype(np.float64) / 32768.0
    return float(to_dbfs(float(np.sqrt(np.mean(x * x)))))


def peak_dbfs(pcm: np.ndarray) -> float:
    if pcm.size == 0:
        return -120.0
    return float(to_dbfs(float(np.max(np.abs(pcm.astype(np.float64))) / 32768.0)))


def apply_gain(pcm: np.ndarray, gain_db: float) -> np.ndarray:
    return np.clip(pcm.astype(np.float64) * (10.0 ** (gain_db / 20.0)),
                   -32768, 32767).astype(np.int16)


def fade(pcm: np.ndarray, sr: int = SR, ms_in: int = 8, ms_out: int = 8) -> np.ndarray:
    x = pcm.astype(np.float64).copy()
    a = min(len(x) // 2, int(sr * ms_in / 1000))
    b = min(len(x) // 2, int(sr * ms_out / 1000))
    if a > 0:
        x[:a] *= np.linspace(0.0, 1.0, a)
    if b > 0:
        x[-b:] *= np.linspace(1.0, 0.0, b)
    return x.astype(np.int16)


def normalize_peak(pcm: np.ndarray, target_dbfs: float = -1.0) -> np.ndarray:
    if pcm.size == 0:
        return pcm
    peak = peak_dbfs(pcm)
    return apply_gain(pcm, target_dbfs - peak)


def clip_fraction(pcm: np.ndarray) -> float:
    if pcm.size == 0:
        return 0.0
    return float(np.mean(np.abs(pcm.astype(np.int32)) >= 32767))


def rms_envelope(pcm: np.ndarray, sr: int = SR, frame_ms: int = 10) -> np.ndarray:
    """Frame-wise RMS in dBFS, used by the verifier to find where speech starts."""
    frame = max(1, int(sr * frame_ms / 1000))
    n = len(pcm) // frame
    if n == 0:
        return np.array([])
    x = pcm[: n * frame].astype(np.float64) / 32768.0
    blocks = x.reshape(n, frame)
    rms = np.sqrt(np.mean(blocks * blocks, axis=1))
    return 20.0 * np.log10(np.maximum(rms, 1e-9))


def trim_silence(pcm: np.ndarray, sr: int = SR, rel_db: float = -40.0,
                 keep_ms: int = 25, frame_ms: int = 10):
    """Trim leading and trailing silence, keeping a short guard band.

    Returns (trimmed_pcm, leading_trim_ms) so word boundaries can be shifted.
    """
    if pcm.size == 0:
        return pcm, 0
    env = rms_envelope(pcm, sr, frame_ms)
    if env.size == 0:
        return pcm, 0
    peak = float(np.max(env))
    floor = float(np.percentile(env, 5))
    threshold = max(floor + 8.0, peak + rel_db)
    active = np.where(env > threshold)[0]
    if active.size == 0:
        return pcm, 0
    frame = max(1, int(sr * frame_ms / 1000))
    keep = int(sr * keep_ms / 1000)
    start = max(0, int(active[0]) * frame - keep)
    end = min(len(pcm), (int(active[-1]) + 1) * frame + keep)
    if end <= start:
        return pcm, 0
    return pcm[start:end], int(round(start * 1000 / sr))
