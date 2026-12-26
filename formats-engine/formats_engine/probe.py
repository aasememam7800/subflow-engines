"""Read a media file with ffprobe and decide whether it can be processed."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field

from .catalog import Catalog
from .ffmpeg import Binaries, FFmpegError, run

READY = "ready"
NO_AUDIO = "no_audio_stream"
UNDECODABLE = "undecodable_audio"
UNREADABLE = "unreadable"
EMPTY = "empty_file"
DAMAGED = "damaged"

# A single bounded ffprobe seek around the declared end catches large truncations
# without decoding the file. Keep enough room to tolerate normal packet rounding
# and small timestamp/container differences while leaving the 0.9 deep threshold
# unchanged.
_TAIL_LOOKBACK_SECONDS = 5.0
_TAIL_INTERVAL_SECONDS = 10.0
_TAIL_MIN_SHORTFALL_SECONDS = 1.0
_TAIL_SHORTFALL_FRACTION = 0.02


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
    decoded_duration: float | None = None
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
            "decoded_duration": self.decoded_duration,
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


def _duration_tag(value) -> float | None:
    """Parse ffprobe's stream DURATION tag (HH:MM:SS.nnn)."""

    numeric = _float(value)
    if numeric is not None:
        return numeric
    if not isinstance(value, str):
        return None
    parts = value.strip().split(":")
    try:
        if len(parts) == 3:
            hours, minutes = int(parts[0]), int(parts[1])
            seconds = float(parts[2])
            return round(hours * 3600 + minutes * 60 + seconds, 3)
        if len(parts) == 2:
            minutes = int(parts[0])
            seconds = float(parts[1])
            return round(minutes * 60 + seconds, 3)
    except ValueError:
        return None
    return None


def probe_file(
    path: str,
    binaries: Binaries,
    catalog: Catalog | None = None,
    deep: bool = False,
    timeout: float = 600.0,
    require: str = "audio",
) -> MediaInfo:
    """Probe one file and return a decision the caller can act on.

    The default check reads the header and makes one bounded ffprobe seek near
    the declared audio end. That can catch a large tail shortfall without
    decoding the file. `deep=True` also decodes the whole audio stream and
    compares how much it produced with what the header promised.
    """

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
        tags = item.get("tags") or {}
        stream_duration = _float(item.get("duration"))
        if stream_duration is None and codec_type == "audio":
            stream_duration = _duration_tag(tags.get("DURATION") or tags.get("duration"))
        streams.append(
            Stream(
                index=_int(item.get("index")) or 0,
                kind=codec_type,
                codec_name=item.get("codec_name", ""),
                codec_long_name=item.get("codec_long_name", ""),
                duration=stream_duration,
                channels=_int(item.get("channels")),
                sample_rate=_int(item.get("sample_rate")),
                width=_int(item.get("width")),
                height=_int(item.get("height")),
                language=tags.get("language"),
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
    info = decide(info, catalog, require)
    if info.status == READY and require == "audio":
        info = _tail_check(info, binaries, timeout)
    if deep and info.status == READY:
        if require == "video":
            info = _video_check(info, binaries, timeout)
        elif require == "audio":
            info = _deep_check(info, binaries, timeout)
    return info


def _video_check(info: MediaInfo, binaries: Binaries, timeout: float) -> MediaInfo:
    """Decode a bounded head of the picture and say whether frames came out.

    Decoding the whole video would cost more than the conversion it verifies,
    so this decodes two seconds from the start. It establishes that the video
    stream decodes at all; it does not establish that every frame does, and
    the contract says so.
    """

    completed = run(
        [binaries.ffmpeg, "-hide_banner", "-v", "error", "-i", info.path,
         "-t", "2", "-f", "null", "-"],
        check=False, timeout=max(30.0, min(timeout, 300.0)),
    )
    if completed.returncode != 0:
        return MediaInfo(**{**info.__dict__, "status": UNDECODABLE,
                            "reason": "video_decode_failed",
                            "detail": "the video stream did not decode: "
                                      + " | ".join(completed.stderr.strip()
                                                   .splitlines()[-3:])[:400]})
    return info


def _audio_expected_duration(info: MediaInfo) -> float | None:
    """How long the audio stream itself should be, in seconds.

    A video track that runs longer than the sound is healthy: a fade-out, a
    credit roll or a trimmed track all end before the picture does. So the
    audio stream's own duration - including the DURATION tag Matroska, WebM
    and NUT carry - is the only figure a shortfall can be measured against.
    The container duration is a stand-in only when there is no video track
    that could outlast the audio.
    """

    stream = info.audio_stream
    if stream is not None and stream.duration and stream.duration > 0:
        return stream.duration
    if any(item.kind == "video" for item in info.streams):
        return None
    if info.duration and info.duration > 0:
        return info.duration
    return None


def _tail_check(info: MediaInfo, binaries: Binaries,
                timeout: float = 600.0) -> MediaInfo:
    """Inspect a bounded packet window near the promised audio end."""

    # Prefer the audio stream's own duration, including Matroska/WebM/NUT
    # DURATION tags, and never measure a shortfall against a longer video.
    expected = _audio_expected_duration(info)
    if expected is None:
        return info

    start = max(0.0, expected - _TAIL_LOOKBACK_SECONDS)
    interval = f"{start:.3f}%+{_TAIL_INTERVAL_SECONDS:.3f}"
    try:
        completed = run(
            [
                binaries.ffprobe, "-v", "error", "-read_intervals", interval,
                "-select_streams", "a:0", "-show_packets",
                "-show_entries", "packet=pts_time,dts_time",
                "-of", "json", info.path,
            ],
            check=False,
            timeout=5,
        )
    except FFmpegError as exc:
        return MediaInfo(
            **{**info.__dict__, "status": UNREADABLE, "reason": "probe_failed",
               "detail": "ffprobe could not inspect the audio tail",
               "raw_error": str(exc)[:600]}
        )
    try:
        packets = json.loads(completed.stdout or "{}").get("packets", [])
    except json.JSONDecodeError:
        packets = []

    timestamps = []
    for packet in packets:
        timestamp = _float(packet.get("pts_time"))
        if timestamp is None:
            timestamp = _float(packet.get("dts_time"))
        if timestamp is not None:
            timestamps.append(timestamp)

    if not timestamps:
        # A container that carries no timestamped packets at the tail (apm and
        # swf among them) cannot be checked this way. Not being able to look is
        # not the same as finding damage: the file keeps the verdict the header
        # gave it, and the gap is recorded rather than turned into a failure the
        # file does not have.
        # The tail cannot be measured here, so the decode is the evidence
        # instead: a file that stops early decodes short, and the decode is
        # compared with the duration the header promised. Leaving the header's
        # verdict standing without this is how a file missing 40 percent of its
        # audio came back verified.
        decoded = _deep_check(info, binaries, timeout)
        if decoded.status == DAMAGED:
            return decoded
        return MediaInfo(
            **{**decoded.__dict__, "reason": "tail_unverified",
               "detail": (
                   f"the header says {expected:.2f}s; the container carries no "
                   "timestamped packets at the end, so the tail could not be "
                   "measured, and the decode came within tolerance of the header"
               )}
        )

    last_timestamp = max(timestamps)
    shortfall = expected - last_timestamp
    tolerance = max(
        _TAIL_MIN_SHORTFALL_SECONDS,
        expected * _TAIL_SHORTFALL_FRACTION,
    )
    if shortfall > tolerance:
        return MediaInfo(
            **{**info.__dict__, "status": DAMAGED, "reason": "truncated",
               "detail": (
                   f"the header says {expected:.2f}s but the last audio packet "
                   f"is at {last_timestamp:.2f}s"
               )}
        )
    return info


def _deep_check(info: MediaInfo, binaries: Binaries, timeout: float) -> MediaInfo:
    """Decode the audio and compare it with the duration the header promised."""

    completed = run(
        [
            binaries.ffmpeg, "-hide_banner", "-nostdin", "-v", "error",
            "-progress", "pipe:1", "-nostats", "-i", info.path,
            "-map", "0:a:0", "-f", "null", "-",
        ],
        check=False,
        timeout=timeout,
    )
    decoded = None
    for line in (completed.stdout or "").splitlines():
        if line.startswith("out_time_us="):
            try:
                decoded = int(line.split("=", 1)[1])
            except ValueError:
                continue
    decoded_seconds = round(decoded / 1_000_000, 3) if decoded and decoded > 0 else None
    if completed.returncode != 0:
        tail = " | ".join(
            line for line in completed.stderr.strip().splitlines()[-3:]
        )[:400]
        return MediaInfo(
            **{**info.__dict__, "status": DAMAGED, "reason": "decode_failed",
               "decoded_duration": decoded_seconds,
               "detail": f"the audio does not decode cleanly: {tail}",
               "raw_error": tail}
        )
    premature = "premature" in (completed.stderr or "").lower()
    promised = _audio_expected_duration(info)
    nothing_decoded = promised if promised is not None else info.duration
    if nothing_decoded and decoded_seconds is None:
        return MediaInfo(
            **{**info.__dict__, "status": DAMAGED, "reason": "truncated",
               "detail": (
                   f"the header says {nothing_decoded:.2f}s and nothing decoded"
               )}
        )
    if premature:
        return MediaInfo(
            **{**info.__dict__, "status": DAMAGED, "reason": "truncated",
               "decoded_duration": decoded_seconds,
               "detail": "the decoder reported the file ended prematurely"}
        )
    if promised and decoded_seconds is not None:
        if decoded_seconds < promised * 0.9:
            return MediaInfo(
                **{**info.__dict__, "status": DAMAGED, "reason": "truncated",
                   "decoded_duration": decoded_seconds,
                   "detail": (
                       f"the audio stream says {promised:.2f}s but only "
                       f"{decoded_seconds:.2f}s decoded"
                   )}
            )
    return MediaInfo(**{**info.__dict__, "decoded_duration": decoded_seconds})


def decide(info: MediaInfo, catalog: Catalog | None = None,
           require: str = "audio") -> MediaInfo:
    """Apply the engine's rule: can this file carry what the job asked for?

    `require` is the stream kind the output is supposed to carry, taken from
    the job's intent. Asking for audio every time made every subtitle output
    and every silent video output fail its own readback.
    """

    if require in ("video", "subtitle"):
        wanted = [stream for stream in info.streams if stream.kind == require]
        if not wanted:
            if require == "video":
                return MediaInfo(**{**info.__dict__, "status": NO_AUDIO,
                                    "reason": "no_video_stream",
                                    "detail": "the file has no video stream"})
            return MediaInfo(**{**info.__dict__, "status": NO_AUDIO,
                                "reason": "no_subtitle_stream",
                                "detail": "the file has no subtitle stream"})
        return MediaInfo(**{**info.__dict__, "status": READY, "reason": "ok",
                            "detail": "the %s stream is present" % require})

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
