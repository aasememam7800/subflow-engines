"""Audio helpers: ffmpeg/ffprobe wrappers and sample-accurate PCM work."""
from __future__ import annotations

import os
import shutil
import re
import subprocess
import threading
import time
import wave
from typing import Optional

import numpy as np

SR = 24000
# No subprocess runs without a bound: a hung decoder on a corrupt file must not
# block a worker for ever. Override with TTS_TOOL_TIMEOUT_S if a machine is slow.
DEFAULT_TIMEOUT_S = 600.0
DECODE_TIMEOUT_S = 300.0
ENCODE_TIMEOUT_S = 1800.0
PROBE_TIMEOUT_S = 60.0


def tool_timeout(default: float = DEFAULT_TIMEOUT_S) -> float:
    raw = os.environ.get("TTS_TOOL_TIMEOUT_S")
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    return value if value > 0 else default


def _tool(env_var: str, name: str) -> str:
    """The named override first, then PATH. An explicit setting beats an ambient
    PATH: a machine that happens to carry an old ffmpeg would otherwise win over the
    one the app shipped, silently. No bundled-path fallback either: a path that exists
    only on the machine that built the engine masks a missing binary.

    Because there is no bundled-path fallback, an integrator must make the binary
    findable before a job runs: put the app's tools folder on the child's PATH, or
    set TTS_FFMPEG and TTS_FFPROBE. The override is the reliable route; PATH is the
    fallback for a machine that already has ffmpeg installed.
    """
    env = os.environ.get(env_var)
    if env:
        if not os.path.exists(env):
            raise RuntimeError(f"{env_var} points at {env}, which does not exist")
        return env
    found = shutil.which(name)
    if found:
        return found
    raise RuntimeError(f"{name} not found on PATH: install it, or set {env_var}")


def resolve_tool(name: str) -> str:
    """Where this binary will be found, without raising: '' when it is missing."""
    env_var = "TTS_FFMPEG" if name == "ffmpeg" else "TTS_FFPROBE"
    try:
        return _tool(env_var, name)
    except RuntimeError:
        return ""


def tool_version(path: str) -> Optional[str]:
    """The version a binary reports, or None when it cannot be read."""
    try:
        out = _run([path, "-version"], timeout=PROBE_TIMEOUT_S).decode("utf-8", "replace")
    except (RuntimeError, OSError):
        return None
    match = re.search(r"version\s+(\d+\.\d+)", out)
    return match.group(1) if match else None


def ffmpeg_bin() -> str:
    return _tool("TTS_FFMPEG", "ffmpeg")


def ffprobe_bin() -> str:
    return _tool("TTS_FFPROBE", "ffprobe")


# How often a running tool step looks up to see whether the run was cancelled.
TOOL_POLL_S = 0.1
_CANCEL = threading.local()


class ToolCancelled(RuntimeError):
    """The caller asked the run to stop while an external tool was running."""


def set_cancel_check(check) -> None:
    """Give this thread's tool steps a way to see the run's cancel flag.

    Per thread, because two runs in one process must not read each other's
    cancel state.
    """
    _CANCEL.check = check


def clear_cancel_check() -> None:
    _CANCEL.check = None


def _cancel_requested() -> bool:
    check = getattr(_CANCEL, "check", None)
    try:
        return bool(check and check())
    except Exception:
        return False


def _run(args: list, stdin: Optional[bytes] = None,
         timeout: Optional[float] = None) -> bytes:
    """Run one tool, and stop it if the run is cancelled while it works.

    `subprocess.run(timeout=...)` only ends a step when the step's own limit
    expires, which for an encode is minutes: a cancel would wait out the whole
    encode. The child is polled instead, so a cancel kills it and returns.
    """
    limit = timeout or tool_timeout()
    name = os.path.basename(str(args[0]))
    proc = subprocess.Popen(args,
                            stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    deadline = time.monotonic() + limit
    payload = stdin
    while True:
        try:
            out, err = proc.communicate(input=payload, timeout=TOOL_POLL_S)
            break
        except subprocess.TimeoutExpired:
            payload = None
            if _cancel_requested():
                proc.kill()
                proc.communicate()
                raise ToolCancelled(f"{name} was stopped: the run was cancelled")
            if time.monotonic() > deadline:
                proc.kill()
                proc.communicate()
                raise RuntimeError(f"{name} exceeded its {limit:g} s time limit and was killed")
    if proc.returncode != 0:
        raise RuntimeError(f"{args[0]} failed ({proc.returncode}): {err.decode('utf-8', 'replace')[-800:]}")
    return out


class MeasureFailed(RuntimeError):
    """The machine could not measure a file, which is not a fact about the file."""


def probe_duration_ms(path: str) -> int:
    """The length a container states, or 0 when it states none.

    A container may carry no duration field: a valid H.264 elementary stream makes ffprobe
    print N/A, and the rate it reports for such a stream is invented - 25/1 for a 10 fps file
    and 20/1 for the same file read a moment later. Dividing a frame count by an invented
    rate publishes an assumption that reads as a measurement: a genuine 2 s picture at 10 fps
    measured 0.8 s and the run then refused it as too short. So when the field is absent there
    is no length to be had here, 0 means "not stated", and the caller reports a measurement
    it could not make rather than a verdict about the document.
    """
    out = _run([ffprobe_bin(), "-v", "error", "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1", path],
               timeout=tool_timeout(PROBE_TIMEOUT_S))
    try:
        return int(round(float(out.decode().strip()) * 1000))
    except ValueError:
        return 0


def has_audio_stream(path: str) -> bool:
    out = _run([ffprobe_bin(), "-v", "error", "-select_streams", "a",
                "-show_entries", "stream=index", "-of", "csv=p=0", path],
               timeout=tool_timeout(PROBE_TIMEOUT_S))
    return bool(out.strip())


def decode_pcm(path: str, sr: int = SR) -> np.ndarray:
    """Decode any audio file to mono int16 PCM at sr."""
    raw = _run([ffmpeg_bin(), "-v", "error", "-i", path, "-vn", "-f", "s16le",
                "-acodec", "pcm_s16le", "-ac", "1", "-ar", str(sr), "-"],
               timeout=tool_timeout(DECODE_TIMEOUT_S))
    return np.frombuffer(raw, dtype="<i2").astype(np.int16, copy=True)


def render_clip(path: str, rate: float = 1.0, sr: int = SR) -> np.ndarray:
    """Decode a clip, time-compressing it with atempo when rate != 1 (pitch kept)."""
    if abs(rate - 1.0) < 1e-6:
        return decode_pcm(path, sr)
    rate = float(rate)
    if not 0.5 <= rate <= 4.0:
        raise ValueError(f"tempo {rate} outside the 0.5-4.0 range the engine supports")
    raw = _run([ffmpeg_bin(), "-v", "error", "-i", path, "-vn",
                "-filter:a", f"atempo={rate:.6f}", "-f", "s16le",
                "-acodec", "pcm_s16le", "-ac", "1", "-ar", str(sr), "-"],
               timeout=tool_timeout(DECODE_TIMEOUT_S))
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
          "-codec:a", "libmp3lame", "-b:a", bitrate, mp3_path],
         timeout=tool_timeout(ENCODE_TIMEOUT_S))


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
    """Frame-wise RMS in dBFS, computed in blocks so a long track never becomes
    a full-length float64 copy plus a full-length squared copy."""
    frame = max(1, int(sr * frame_ms / 1000))
    n = len(pcm) // frame
    out = np.empty(n, dtype=np.float32)
    step = 240_000  # 10 s of frames per block
    for start in range(0, n, step):
        end = min(n, start + step)
        block = pcm[start * frame:end * frame].astype(np.float32) / 32768.0
        rms = np.sqrt((block.reshape(-1, frame) ** 2).mean(axis=1))
        out[start:end] = 20.0 * np.log10(np.maximum(rms, 1e-9))
    return out


SILENCE_FLOOR_DBFS = -55.0


def audible_ms(pcm: np.ndarray, sr: int = SR, frame_ms: int = 10,
               floor_dbfs: float = SILENCE_FLOOR_DBFS) -> int:
    """Milliseconds of the clip that rise above the silence floor.

    Trimming cannot answer this: a clip that is silent from end to end has no
    peak to trim against, so it comes back untrimmed at full length and looks
    like speech of exactly the right duration. A provider that writes an empty
    or silent file for a line would otherwise pass every duration check.
    """
    if pcm.size == 0:
        return 0
    env = rms_envelope(pcm, sr, frame_ms)
    if env.size == 0:
        return 0
    return int(np.count_nonzero(env > floor_dbfs)) * frame_ms


def stream_pcm_blocks(path: str, sr: int = SR, block_samples: int = 1_000_000):
    """Decode to mono int16 and yield it in blocks, never holding the whole file."""
    proc = subprocess.Popen([ffmpeg_bin(), "-v", "error", "-i", path, "-vn", "-f", "s16le",
                             "-acodec", "pcm_s16le", "-ac", "1", "-ar", str(sr), "-"],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    limit = tool_timeout()
    state = {"timed_out": False}

    def _kill() -> None:
        state["timed_out"] = True
        try:
            proc.kill()
        except OSError:
            pass

    watchdog = threading.Timer(limit, _kill)
    watchdog.daemon = True
    watchdog.start()
    try:
        while True:
            raw = proc.stdout.read(block_samples * 2)
            if not raw:
                break
            yield np.frombuffer(raw, dtype="<i2")
    finally:
        watchdog.cancel()
        stderr = proc.stderr.read()
        proc.stdout.close()
        proc.stderr.close()
        code = proc.wait()
        if state["timed_out"]:
            raise RuntimeError(f"ffmpeg exceeded its {limit:g} s time limit and was killed")
        if code != 0:
            raise RuntimeError(f"ffmpeg failed ({code}): {stderr.decode('utf-8', 'replace')[-800:]}")


def analyze_stream(path: str, sr: int = SR, frame_ms: int = 10):
    """Envelope, sample count and clipped-sample count without loading the track."""
    frame = max(1, int(sr * frame_ms / 1000))
    envs = []
    carry = np.zeros(0, dtype=np.int16)
    total = 0
    clipped = 0
    for block in stream_pcm_blocks(path, sr):
        total += block.size
        clipped += int(np.count_nonzero(np.abs(block.astype(np.int32)) >= 32767))
        data = np.concatenate((carry, block)) if carry.size else block
        n = data.size // frame
        if n:
            x = data[:n * frame].astype(np.float32) / 32768.0
            rms = np.sqrt((x.reshape(n, frame) ** 2).mean(axis=1))
            envs.append((20.0 * np.log10(np.maximum(rms, 1e-9))).astype(np.float32))
            carry = data[n * frame:].copy()
        else:
            carry = data.copy()
    env = np.concatenate(envs) if envs else np.zeros(0, dtype=np.float32)
    return env, total, clipped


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
