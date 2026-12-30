"""Frame sampling with ffmpeg.

Timestamps come from the sample index and the requested rate, so they never
depend on container metadata. Every failure that will happen in the field has its
own name: no ffmpeg on the machine, no video stream in the file, a stream ffmpeg
cannot decode, and a file past the frame budget.
"""
from __future__ import annotations

import json as _json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image

from .imageops import load_image
from .workdir import work_directory


class VideoError(RuntimeError):
    pass


class FfmpegMissing(VideoError):
    code = "ffmpeg_missing"
    """ffmpeg is not on this machine; it is never bundled in the installer."""


class NoVideoStream(VideoError):
    code = "no_video_stream"
    """The file opened but carries no picture."""


class UndecodableVideo(VideoError):
    code = "video_undecodable"


class ProbeUnreadable(VideoError):
    """ffprobe answered and the answer could not be read: the length is unknown."""

    code = "video_length_unknown"
    """The stream is there and ffmpeg will not decode it."""


def find_ffmpeg(explicit: str | None = None) -> str:
    candidate = explicit or os.environ.get("OCR_FFMPEG") or shutil.which("ffmpeg")
    if not candidate or not Path(candidate).exists():
        raise FfmpegMissing(
            "ffmpeg was not found on this machine and is not part of the installer: "
            "set OCR_FFMPEG to its path")
    return str(candidate)


def _ffprobe(binary: str) -> str | None:
    # ffprobe.exe on Windows: without it the length check was skipped entirely
    for name in ("ffprobe", "ffprobe.exe"):
        beside = Path(binary).with_name(name)
        if beside.is_file():
            return str(beside)
        found = shutil.which(name)
        if found:
            return found
    return None


def probe(path: str | Path, ffmpeg: str | None = None) -> dict:
    """What the container holds: codec, size, duration. Raises by name.

    Two durations come back: the container's, which includes the audio track, and
    the video stream's own, which is the one a frame count must be derived from. A
    screen recording whose AAC audio runs 0.6 s longer than its picture would
    otherwise be counted a frame short and refused."""
    binary = find_ffmpeg(ffmpeg)
    ffprobe = _ffprobe(binary)
    name = os.path.basename(str(path))
    if not ffprobe:
        # no probe means no length, and a length this engine cannot establish is a
        # refusal rather than a silent truncation
        raise UndecodableVideo(
            f"{name!r} cannot be measured: ffprobe was not found beside ffmpeg or "
            f"on PATH, and without it the length is unknown, so the frame budget "
            f"cannot be applied")
    proc = subprocess.run(
        [ffprobe, "-v", "error", "-show_streams", "-show_format", "-of", "json",
         str(path)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    if proc.returncode != 0:
        raise UndecodableVideo(f"{name!r} could not be probed: "
                               f"{proc.stderr.strip()[:300]}")
    try:
        document = _json.loads(proc.stdout or "{}")
    except ValueError:
        # ffprobe ran and answered something this engine cannot read: a wrong
        # build, a half-copied exe, a stub on PATH. Falling through to
        # "streams: []" reported it as the file carrying nothing at all, which is
        # a fault of the machine blamed on the person's video.
        raise ProbeUnreadable(
            f"{name!r} could not be measured: ffprobe answered and the answer is "
            f"not JSON ({proc.stdout.strip()[:120]!r}), so the container was not "
            f"read and the length is unknown. This is a fault of the ffprobe on "
            f"this machine, not of the file") from None
    streams = document.get("streams") or []
    video_stream = next((stream for stream in streams
                         if stream.get("codec_type") == "video"), {})
    video_seconds = None
    if video_stream.get("duration"):
        try:
            video_seconds = float(video_stream["duration"])
        except (TypeError, ValueError):
            video_seconds = None
    elif video_stream.get("nb_frames") and video_stream.get("avg_frame_rate"):
        try:
            count, rate = video_stream["nb_frames"], video_stream["avg_frame_rate"]
            numerator, denominator = (rate.split("/") + ["1"])[:2]
            video_seconds = float(count) * float(denominator) / float(numerator)
        except (TypeError, ValueError, ZeroDivisionError):
            video_seconds = None
    streams = document.get("streams") or []
    pictures = [row for row in streams if row.get("codec_type") == "video"]
    if not pictures:
        kinds = ", ".join(sorted({str(row.get("codec_type")) for row in streams})) \
            or "nothing at all"
        raise NoVideoStream(f"{name!r} holds no video stream; it carries {kinds}")
    stream = pictures[0]
    duration = None
    for value in ((document.get("format") or {}).get("duration"),
                  stream.get("duration")):
        try:
            duration = float(value)
            break
        except (TypeError, ValueError):
            continue
    return {"codec": stream.get("codec_name"),
            "width": stream.get("width"),
            "height": stream.get("height"),
            "duration": duration,
            # the frame count is derived from this one, never from the container's
            # duration, which the audio track can outlast
            "video_duration": video_seconds if video_seconds is not None else duration}


def sample_frames(path: str | Path, *, fps: float, out_dir: str | Path,
                  ffmpeg: str | None = None, start: float | None = None,
                  max_frames: int | None = None,
                  max_seconds: float | None = None) -> list[tuple[float, Path]]:
    """Write one frame per 1/fps to out_dir and return (timestamp, path) pairs."""
    if fps <= 0:
        raise VideoError("the sampling rate must be greater than zero")
    binary = find_ffmpeg(ffmpeg)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    cmd = [binary, "-hide_banner", "-loglevel", "error", "-y"]
    if start is not None:
        cmd += ["-ss", f"{start:.3f}"]
    cmd += ["-i", str(path)]
    if max_seconds is not None:
        cmd += ["-t", f"{max_seconds:.3f}"]
    if max_frames is not None:
        cmd += ["-frames:v", str(int(max_frames) + 1)]
    cmd += ["-vf", f"fps={fps}", "-q:v", "2", str(out / "frame_%06d.png")]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=3600)
    if proc.returncode != 0:
        raise UndecodableVideo(
            f"{os.path.basename(str(path))!r} could not be decoded: "
            f"{proc.stderr.strip()[:400]}")
    files = sorted(out.glob("frame_*.png"))
    offset = start or 0.0
    return [(offset + index / fps, item) for index, item in enumerate(files)]


def stream_frames(path: str | Path, *, fps: float, out_dir: str | Path,
                  ffmpeg: str | None = None, start: float | None = None,
                  max_frames: int | None = None, max_seconds: float | None = None,
                  chunk_frames: int = 40, on_window_done=None):
    """Yield (timestamp, path) while writing at most chunk_frames at a time.

    Writing every frame of a clip as PNG before reading starts made the disk cost
    of a read grow with the video. This writes a window, yields it, deletes it, and
    moves on, so the frames on disk never exceed one window."""
    binary = find_ffmpeg(ffmpeg)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    written = 0
    offset = start or 0.0
    previous_window: Path | None = None
    while True:
        if max_frames is not None and written >= max_frames:
            return
        remaining = (max_frames - written) if max_frames is not None else chunk_frames
        count = min(chunk_frames, remaining)
        window_start = offset + written / fps
        if max_seconds is not None:
            if window_start >= max_seconds:
                return
            # the deadline has to cap the frames INSIDE this window: it used to stop
            # the next window only, so a 10 s clip read with duration=5 still carried
            # every frame of the first 40-frame window, text after second 5 included
            left = max_seconds - window_start
            count = min(count, max(1, int(left * fps)))
        window_dir = out / f"window-{written:07d}"
        window_dir.mkdir(parents=True, exist_ok=True)
        if previous_window is not None:
            # the caller says when the previous window is finished with: with two
            # workers its frames are still being read when this point is reached,
            # and deleting on request rather than on completion is what made
            # two-worker mode fail on every clip
            if callable(on_window_done):
                on_window_done()
            shutil.rmtree(previous_window, ignore_errors=True)
        cmd = [binary, "-hide_banner", "-loglevel", "error", "-y",
               "-ss", f"{window_start:.3f}", "-i", str(path),
               "-frames:v", str(count), "-vf", f"fps={fps}",
               "-q:v", "2", str(window_dir / "frame_%06d.png")]
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=1800)
        if proc.returncode != 0:
            raise UndecodableVideo(
                f"{os.path.basename(str(path))!r} could not be decoded: "
                f"{proc.stderr.strip()[:400]}")
        files = sorted(window_dir.glob("frame_*.png"))
        if not files:
            shutil.rmtree(window_dir, ignore_errors=True)
            return
        for index, item in enumerate(files):
            yield (window_start + index / fps, item)
        written += len(files)
        previous_window = window_dir
        if len(files) < count:
            # the short last window is still being read when the stream ends, so it
            # goes through the same hook as a full one
            if previous_window is not None:
                if callable(on_window_done):
                    on_window_done()
                shutil.rmtree(previous_window, ignore_errors=True)
            return


def frame_at(path: str | Path, seconds: float, ffmpeg: str | None = None,
             temp_dir: str | None = None) -> Image.Image:
    binary = find_ffmpeg(ffmpeg)
    with work_directory(prefix="ocr-frame-", dir=temp_dir) as tmp:
        target = Path(tmp) / "frame.png"
        proc = subprocess.run(
            [binary, "-hide_banner", "-loglevel", "error", "-y", "-ss",
             f"{seconds:.3f}", "-i", str(path), "-frames:v", "1", str(target)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        if proc.returncode != 0 or not target.exists():
            raise UndecodableVideo(f"could not extract a frame at {seconds}s: "
                                   f"{proc.stderr.strip()[:300]}")
        return load_image(target)
