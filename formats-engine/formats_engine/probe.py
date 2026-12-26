"""Read a media file with ffprobe and decide whether it can be processed."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field

from .catalog import Catalog
from .ffmpeg import Binaries, run

READY = "ready"
NO_AUDIO = "no_audio_stream"
UNDECODABLE = "undecodable_audio"
UNREADABLE = "unreadable"
EMPTY = "empty_file"


@dataclass(frozen=True)
class Stream:
    index: int
    kind: str
    codec_name: str
    codec_long_name: str
    duration: float | None
    channels: int | None = None
    sample_rate: int | None = None
    width: int | None = None
    height: int | None = None
    language: str | None = None

    def as_dict(self) -> dict:
        payload = {
            "index": self.index,
            "type": self.kind,
            "codec": self.codec_name,
            "codec_long": self.codec_long_name,
            "duration": self.duration,
        }
        for key in ("channels", "sample_rate", "width", "height", "language"):
            value = getattr(self, key)
            if value is not None:
                payload[key] = value
        return payload


@dataclass(frozen=True)
class MediaInfo:
    path: str
    status: str
    reason: str
    container: tuple[str, ...] = ()
    streams: tuple[Stream, ...] = ()
    duration: float | None = None
    size_bytes: int | None = None
    detail: str = ""
    raw_error: str = ""

    @property
    def has_audio(self) -> bool:
        return any(stream.kind == "audio" for stream in self.streams)

    @property
    def audio_stream(self) -> Stream | None:
        for stream in self.streams:
            if stream.kind == "audio":
                return stream
        return None

    @property
    def ok(self) -> bool:
        return self.status == READY

    def as_dict(self) -> dict:
        return {
            "path": self.path,
            "status": self.status,
            "reason": self.reason,
            "container": list(self.container),
            "duration": self.duration,
            "size_bytes": self.size_bytes,
            "streams": [stream.as_dict() for stream in self.streams],
            "detail": self.detail,
        }


def _float(value) -> float | None:
    try:
        return round(float(value), 3)
    except (TypeError, ValueError):
        return None


def _int(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def probe_file(path: str, binaries: Binaries, catalog: Catalog | None = None) -> MediaInfo:
    """Probe one file and return a decision the caller can act on."""

    if not os.path.exists(path):
        return MediaInfo(path=path, status=UNREADABLE, reason="file_not_found",
                         detail="the path does not exist")
    size = os.path.getsize(path)
    if size == 0:
        return MediaInfo(path=path, status=EMPTY, reason="empty_file",
                         size_bytes=0, detail="the file is zero bytes")

    completed = run(
        [
            binaries.ffprobe, "-v", "error", "-print_format", "json",
            "-show_format", "-show_streams", path,
        ],
        check=False,
        timeout=60,
    )
    if completed.returncode != 0:
        tail = " | ".join(
            line for line in completed.stderr.strip().splitlines()[-4:]
        )[:600]
        return MediaInfo(
            path=path, status=UNREADABLE, reason="probe_failed",
            size_bytes=size, detail="ffprobe could not read the file",
            raw_error=tail,
        )
    try:
        payload = json.loads(completed.stdout or "{}")
    except json.JSONDecodeError:
        return MediaInfo(path=path, status=UNREADABLE, reason="probe_json_invalid",
                         size_bytes=size, detail="ffprobe returned unparsable output")

    streams: list[Stream] = []
    for item in payload.get("streams", []):
        codec_type = item.get("codec_type", "unknown")
        streams.append(
            Stream(
                index=_int(item.get("index")) or 0,
                kind=codec_type,
                codec_name=item.get("codec_name", ""),
                codec_long_name=item.get("codec_long_name", ""),
                duration=_float(item.get("duration")),
                channels=_int(item.get("channels")),
                sample_rate=_int(item.get("sample_rate")),
                width=_int(item.get("width")),
                height=_int(item.get("height")),
                language=(item.get("tags") or {}).get("language"),
            )
        )

    format_block = payload.get("format", {}) or {}
    container = tuple(
        name for name in (format_block.get("format_name", "") or "").split(",") if name
    )
    duration = _float(format_block.get("duration"))

    info = MediaInfo(
        path=path, status=UNREADABLE, reason="no_streams", container=container,
        streams=tuple(streams), duration=duration, size_bytes=size,
    )
    if not streams:
        return MediaInfo(**{**info.__dict__, "detail": "the container has no streams"})
    return decide(info, catalog)


def decide(info: MediaInfo, catalog: Catalog | None = None) -> MediaInfo:
    """Apply the engine's rule: is the audio pipeline able to work on this file?"""

    audio_streams = [stream for stream in info.streams if stream.kind == "audio"]
    if not audio_streams:
        return MediaInfo(**{**info.__dict__, "status": NO_AUDIO,
                            "reason": "no_audio_stream",
                            "detail": "the file has no audio stream"})
    if catalog is not None:
        decodable = [
            stream for stream in audio_streams
            if stream.codec_name and catalog.audio_decoder_available(stream.codec_name)
        ]
        if not decodable:
            names = ", ".join(sorted({s.codec_name for s in audio_streams}))
            return MediaInfo(
                **{**info.__dict__, "status": UNDECODABLE,
                   "reason": "undecodable_audio_codec",
                   "detail": f"no decoder for audio codec(s): {names}"}
            )
    return MediaInfo(**{**info.__dict__, "status": READY, "reason": "ok",
                        "detail": "audio can be decoded"})
