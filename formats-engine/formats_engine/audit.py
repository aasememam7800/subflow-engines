"""Prove, per container, that this build can actually write it.

A format counts as supported here only after the engine has written a real
file with it and read the file back. Anything that fails is recorded as a
failure with the tool's own message, and anything not attempted is recorded
as excluded with the reason for skipping it.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import time
from dataclasses import dataclass, field

from .catalog import Catalog, CodecChoice
from .ffmpeg import Binaries, FFmpegError, run

VERIFIED = "verified"
FAILED = "failed"
EXCLUDED = "excluded"
WRITTEN_UNREADABLE = "written_unreadable"

# Muxers that cannot be checked by writing one local file: network endpoints,
# pipes, and sinks that are not media files. Skipping them is a decision, not
# a result, and it is reported as such.
EXCLUDED_MUXERS: dict[str, str] = {
    "rtmp": "network endpoint",
    "rtmpe": "network endpoint",
    "rtmps": "network endpoint",
    "rtmpt": "network endpoint",
    "rtmpte": "network endpoint",
    "rtmpts": "network endpoint",
    "rtsp": "network endpoint",
    "whip": "network ingest endpoint",
    "hls": "network playlist, needs a segment tree and a server path",
    "dash": "network playlist, needs a segment tree and a server path",
    "sap": "network announce",
    "rtp": "network endpoint",
    "rtp_mpegts": "network endpoint",
    "icecast": "network endpoint",
    "smoothstreaming": "network playlist",
    "webm_chunk": "chunked stream output",
    "webm_dash_manifest": "stream manifest",
    "hds": "network playlist",
    "segment": "segmenter, writes a tree of files",
    "stream_segment": "segmenter, writes a tree of files",
    "tee": "fan-out to other outputs",
    "fifo": "named pipe",
    "udp": "network endpoint",
    "tcp": "network endpoint",
    "image2pipe": "pipe output",
    "null": "discards the output, so nothing can be read back",
    "md5": "checksum sink, not a media file",
    "framecrc": "checksum sink, not a media file",
    "framehash": "checksum sink, not a media file",
    "framemd5": "checksum sink, not a media file",
    "hash": "checksum sink, not a media file",
    "streamhash": "checksum sink, not a media file",
    "uncodedframecrc": "checksum sink, not a media file",
    "crc": "checksum sink, not a media file",
    "mkvtimestamp_v2": "timestamp text file, not a media container",
    "ffmetadata": "metadata file, not a media container",
    "chromaprint": "fingerprint file, not a media container",
    "data": "raw data sink",
    "crypto": "needs a key and iv supplied by the caller",
}

# Encoders that need a particular sample rate or channel layout to accept input.
ENCODER_INPUT_HINTS: dict[str, tuple[str, ...]] = {
    "libopus": ("-ar", "48000"),
    "libvorbis": ("-ar", "48000"),
    "amr_nb": ("-ar", "8000", "-ac", "1"),
    "libopencore_amrnb": ("-ar", "8000", "-ac", "1"),
    "libspeex": ("-ar", "16000"),
    "ac3": ("-ar", "48000"),
    "eac3": ("-ar", "48000"),
    "truehd": ("-ar", "48000", "-ac", "2"),
    "mlp": ("-ar", "48000", "-ac", "2"),
    "aptx": ("-ar", "48000", "-ac", "2"),
    "aptx_hd": ("-ar", "48000", "-ac", "2"),
    "sbc": ("-ar", "48000", "-ac", "2"),
    "g722": ("-ar", "16000", "-ac", "1"),
    "g723_1": ("-ar", "8000", "-ac", "1"),
    "g726": ("-ar", "8000", "-ac", "1"),
    "adpcm_g726": ("-ar", "8000", "-ac", "1"),
    "adpcm_g726le": ("-ar", "8000", "-ac", "1"),
    "g726le": ("-ar", "8000", "-ac", "1"),
    "ilbc": ("-ar", "8000", "-ac", "1"),
    "wmav1": ("-ar", "44100"),
    "wmav2": ("-ar", "44100"),
    "lc3": ("-ar", "48000", "-ac", "1"),
}

IMAGE_MUXERS = {"image2", "webp", "avif", "ico", "apng"}
IMAGE_VIDEO_CODECS = {"png", "mjpeg", "bmp", "gif", "webp", "tiff", "jpeg2000", "ljpeg"}

# Video encoders that only accept particular frame sizes or bit rates. These
# are the parameters the encoder itself demands, not a preference.
VIDEO_CODEC_HINTS: dict[str, dict[str, tuple[str, ...]]] = {
    "dvvideo": {
        "video": ("-s", "720x576", "-pix_fmt", "yuv420p", "-r", "25"),
        "audio": ("-ar", "48000", "-ac", "2"),
    },
    "dnxhd": {"video": ("-s", "1920x1080", "-pix_fmt", "yuv422p", "-b:v", "90M")},
    "prores": {"video": ("-s", "1920x1080", "-pix_fmt", "yuv422p10le")},
    "mpeg2video": {
        "video": ("-s", "720x576", "-pix_fmt", "yuv422p", "-b:v", "50M"),
        "audio": ("-ar", "48000"),
    },
    "h263": {"video": ("-s", "176x144")},
    "h261": {"video": ("-s", "176x144")},
    "amv": {"video": ("-s", "176x144")},
    "msmpeg4": {"video": ("-s", "176x144")},
    "msmpeg4v3": {"video": ("-s", "176x144")},
}

# One frame size and rate that satisfies the strictest common video encoders
# (MPEG-1 needs 25 fps, H.263 needs a CIF size).
VIDEO_SOURCE = "testsrc=size=352x288:rate=25:duration=0.4"
AUDIO_SOURCE = "sine=frequency=440:duration=0.4:sample_rate=44100"

SAMPLE_SRT = """1
00:00:00,000 --> 00:00:00,300
formats engine audit

2
00:00:00,300 --> 00:00:00,600
second line
"""


@dataclass
class AuditResult:
    muxer: str
    intent: str
    status: str
    extension: str = ""
    codecs: dict = field(default_factory=dict)
    output_bytes: int = 0
    elapsed_s: float = 0.0
    readback: str = ""
    detail: str = ""
    attempts: int = 0

    @property
    def ok(self) -> bool:
        return self.status == VERIFIED

    def as_dict(self) -> dict:
        return {
            "muxer": self.muxer,
            "intent": self.intent,
            "status": self.status,
            "extension": self.extension,
            "codecs": dict(self.codecs),
            "output_bytes": self.output_bytes,
            "elapsed_s": round(self.elapsed_s, 3),
            "readback": self.readback,
            "detail": self.detail[:600],
            "attempts": self.attempts,
        }


def _ext_for(muxer: str, catalog: Catalog) -> str:
    if muxer in IMAGE_MUXERS:
        return "png"
    declared = catalog.muxer_defaults(muxer).get("extensions", "")
    for part in declared.split(","):
        cleaned = part.strip().lower().lstrip(".")
        if cleaned.isalnum():
            return cleaned
    entry = catalog.format_entry(muxer)
    if entry and entry.aliases:
        for alias in entry.aliases:
            if alias.isalnum():
                return alias
        return entry.aliases[0]
    return muxer if muxer.isalnum() else "bin"


def _probe(binaries: Binaries, path: str, timeout: float, forced_format: str | None = None):
    argv = [binaries.ffprobe, "-v", "error"]
    if forced_format:
        argv += ["-f", forced_format]
    argv += ["-print_format", "json", "-show_streams", "-show_format", path]
    completed = run(argv, check=False, timeout=timeout)
    if completed.returncode != 0:
        return None, " | ".join(completed.stderr.strip().splitlines()[-3:])[:400]
    try:
        return json.loads(completed.stdout or "{}"), ""
    except json.JSONDecodeError:
        return None, "unparsable ffprobe output"


def _decodes(
    binaries: Binaries,
    path: str,
    forced_format: str | None,
    timeout: float,
    intent: str = "audio",
) -> bool:
    """Decode the written file. A file that decodes is readable."""

    argv = [binaries.ffmpeg, "-hide_banner", "-nostdin", "-v", "error"]
    if forced_format:
        argv += ["-f", forced_format]
    argv += ["-i", path]
    if intent == "subtitle":
        # A subtitle stream cannot go to the null muxer, so decode it to SRT.
        argv += ["-map", "0:s:0", "-f", "srt", "-"]
    else:
        argv += ["-f", "null", "-"]
    completed = run(argv, check=False, timeout=timeout)
    return completed.returncode == 0 and "error" not in completed.stderr.lower()


def _verify(binaries, out_path, muxer, intent, timeout) -> tuple[bool, str, str]:
    """Read the written file back. Headerless formats need their format named."""

    payload, error = _probe(binaries, out_path, timeout)
    readback = "probed"
    if payload is None:
        payload, forced_error = _probe(binaries, out_path, timeout, forced_format=muxer)
        if payload is None:
            return False, "", f"written file does not probe: {error or forced_error}"
        readback = "probed with format hint"
    kinds = {stream.get("codec_type") for stream in payload.get("streams", [])}
    if intent == "audio" and "audio" not in kinds:
        return False, readback, f"written file has streams {sorted(kinds)}"
    if intent == "video" and "video" not in kinds:
        return False, readback, f"written file has streams {sorted(kinds)}"
    if intent == "subtitle" and "subtitle" not in kinds:
        return False, readback, f"written file has streams {sorted(kinds)}"
    if not _decodes(
        binaries, out_path, muxer if readback != "probed" else None, timeout, intent
    ):
        return False, readback, "written file does not decode"
    return True, f"{readback}+decoded", ""


def _attempt(
    catalog: Catalog,
    muxer: str,
    intent: str,
    extension: str,
    workdir: str,
    timeout: float,
    choice: CodecChoice,
    with_audio: bool = True,
) -> tuple[bool, bool, dict, str, str, float]:
    binaries = catalog.binaries
    out_path = os.path.join(workdir, f"probe-{muxer}-{intent}.{extension}")
    if os.path.exists(out_path):
        os.remove(out_path)
    codecs: dict = {}
    argv: list[str] = [binaries.ffmpeg, "-hide_banner", "-nostdin", "-y", "-strict", "-2"]
    experimental = {entry.name for entry in catalog.inventory.encoders if entry.experimental}

    if intent == "audio":
        codecs["audio"] = choice.name
        hints = ENCODER_INPUT_HINTS.get(choice.name, ())
        argv += ["-f", "lavfi", "-i", AUDIO_SOURCE]
        if "-ac" not in hints:
            argv += ["-ac", "1"]
        argv += [*hints, "-c:a", choice.name]
        if choice.name in experimental:
            argv += ["-strict", "-2"]
    elif intent == "video":
        codecs["video"] = choice.name
        argv += ["-f", "lavfi", "-i", VIDEO_SOURCE]
        if with_audio:
            audio_choice = catalog.pick_encoder(muxer, "audio")
            if audio_choice.name:
                argv += ["-f", "lavfi", "-i", AUDIO_SOURCE]
                codecs["audio"] = audio_choice.name
                argv += ["-c:a", audio_choice.name, *ENCODER_INPUT_HINTS.get(audio_choice.name, ())]
                if audio_choice.name in experimental:
                    argv += ["-strict", "-2"]
            else:
                with_audio = False
        hints = VIDEO_CODEC_HINTS.get(choice.name, {})
        if "video" in hints:
            argv += list(hints["video"])
        elif choice.name not in IMAGE_VIDEO_CODECS:
            argv += ["-pix_fmt", "yuv420p"]
        if with_audio and "audio" in hints:
            argv += list(hints["audio"])
        argv += ["-c:v", choice.name]
        argv += ["-shortest"] if with_audio else ["-an"]
        if muxer in IMAGE_MUXERS:
            argv += ["-frames:v", "1"]
            if muxer == "image2":
                argv += ["-update", "1"]
    else:
        codecs["subtitle"] = choice.name
        sample = os.path.join(workdir, "sample.srt")
        if not os.path.exists(sample):
            with open(sample, "w", encoding="utf-8") as handle:
                handle.write(SAMPLE_SRT)
        video_declared = catalog.muxer_defaults(muxer).get("video")
        video_choice = catalog.pick_encoder(muxer, "video") if video_declared else None
        if video_choice and video_choice.name:
            codecs["video"] = video_choice.name
            argv += ["-f", "lavfi", "-i", VIDEO_SOURCE, "-i", sample]
            argv += ["-map", "0:v:0", "-map", "1:s:0"]
            argv += ["-pix_fmt", "yuv420p", "-c:v", video_choice.name]
            argv += ["-c:s", choice.name]
        else:
            argv += ["-i", sample, "-map", "0:s:0", "-c:s", choice.name]

    argv += ["-f", muxer, out_path]
    started = time.time()
    try:
        completed = run(argv, check=False, timeout=timeout)
    except FFmpegError as exc:
        return False, False, codecs, out_path, str(exc)[:400], time.time() - started
    elapsed = time.time() - started
    if completed.returncode != 0:
        detail = " | ".join(
            line for line in completed.stderr.strip().splitlines()[-3:]
        )[:400]
        return False, False, codecs, out_path, detail, elapsed
    if not os.path.exists(out_path) or os.path.getsize(out_path) == 0:
        return False, False, codecs, out_path, "ffmpeg reported success but wrote no bytes", elapsed
    ok, readback, detail = _verify(binaries, out_path, muxer, intent, timeout)
    if not ok:
        return False, True, codecs, out_path, detail, elapsed
    return True, True, codecs, out_path, readback, elapsed


def run_audit(
    catalog: Catalog,
    workdir: str,
    intents: tuple[str, ...] = ("audio", "video", "subtitle"),
    timeout: float = 20.0,
    only: str | None = None,
    shard: tuple[int, int] = (0, 1),
    candidates: int = 6,
) -> list[AuditResult]:
    os.makedirs(workdir, exist_ok=True)
    muxers = sorted(catalog.inventory.muxers, key=lambda entry: entry.name)
    index, total = shard
    results: list[AuditResult] = []
    for position, entry in enumerate(muxers):
        if position % total != index:
            continue
        name = entry.name
        if only and name != only:
            continue
        if name in EXCLUDED_MUXERS:
            for intent in intents:
                results.append(
                    AuditResult(name, intent, EXCLUDED, detail=EXCLUDED_MUXERS[name])
                )
            continue
        defaults = catalog.muxer_defaults(name)
        declared = [kind for kind in ("audio", "video", "subtitle") if defaults.get(kind)]
        wanted = [intent for intent in intents if intent in declared] or list(intents)
        if (
            "video" in wanted
            and defaults.get("video") in IMAGE_VIDEO_CODECS
            and defaults.get("audio")
        ):
            # The declared video codec is a cover image, not a video stream.
            results.append(
                AuditResult(
                    name, "video", EXCLUDED,
                    detail="declared video codec is a cover image, not a video stream",
                )
            )
            wanted = [intent for intent in wanted if intent != "video"]
        extension = _ext_for(name, catalog)
        for intent in wanted:
            choices = catalog.encoder_candidates(name, intent, limit=candidates)
            if not choices:
                results.append(
                    AuditResult(name, intent, FAILED, extension=extension,
                                detail="this build has no encoder for that kind of stream")
                )
                continue
            attempts = 0
            first: AuditResult | None = None
            chosen: AuditResult | None = None
            declared_audio = bool(defaults.get("audio"))
            for choice in choices:
                modes = (
                    (True, False) if intent == "video" and declared_audio
                    else (False,) if intent == "video"
                    else (True,)
                )
                for with_audio in modes:
                    attempts += 1
                    ok, wrote, codecs, out_path, detail, elapsed = _attempt(
                        catalog, name, intent, extension, workdir, timeout,
                        choice=choice, with_audio=with_audio,
                    )
                    size = os.path.getsize(out_path) if os.path.exists(out_path) else 0
                    result = AuditResult(
                        name, intent, VERIFIED if ok else (
                            WRITTEN_UNREADABLE if wrote else FAILED
                        ),
                        extension=extension, codecs=codecs, output_bytes=size,
                        elapsed_s=elapsed,
                        readback=detail if ok else "",
                        detail="" if ok else detail, attempts=attempts,
                    )
                    if first is None:
                        first = result
                    if ok:
                        chosen = result
                        break
                    if wrote:
                        # The muxer produced a file: that is its answer, and
                        # another codec will not make the build read it back.
                        chosen = result
                        break
                    if intent == "video" and with_audio and "audio" not in codecs:
                        break
                if chosen is not None:
                    break
            results.append(chosen or first)
    return results


def summarise(results: list[AuditResult]) -> dict:
    by_status: dict[str, int] = {}
    by_intent: dict[str, dict[str, int]] = {}
    for item in results:
        by_status[item.status] = by_status.get(item.status, 0) + 1
        bucket = by_intent.setdefault(item.intent, {})
        bucket[item.status] = bucket.get(item.status, 0) + 1
    muxers_verified = {item.muxer for item in results if item.status == VERIFIED}
    return {
        "attempts": len(results),
        "by_status": by_status,
        "by_intent": by_intent,
        "muxers_verified": len(muxers_verified),
        "muxers_attempted": len({item.muxer for item in results
                                 if item.status in (VERIFIED, FAILED)}),
    }


def write_results(path: str, catalog: Catalog, results: list[AuditResult]) -> dict:
    payload = {
        "schema": "formats-engine/audit/1",
        "generated_at": _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat(),
        "build": catalog.binaries.as_dict(),
        "summary": summarise(results),
        "results": [item.as_dict() for item in results],
    }
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=1, ensure_ascii=False)
    return payload


def load_audit(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)
