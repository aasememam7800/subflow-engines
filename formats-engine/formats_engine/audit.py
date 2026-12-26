"""Prove, per container, that this build can actually write it.

A format counts as supported here only after the engine has written a real
file with it, identified the file as that container, and decoded it. Anything
that fails is recorded with the tool's own message, and anything not attempted
is recorded as excluded with the reason for skipping it.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import re
import time
from dataclasses import dataclass, field

from . import contract
from .ffmpeg import build_identity
from .catalog import Catalog, CodecChoice
from .ffmpeg import Binaries, FFmpegError, run

VERIFIED = "verified"
FAILED = "failed"
EXCLUDED = "excluded"
WRITTEN_UNREADABLE = "written_unreadable"

# Muxers that cannot be checked by writing one local file: network endpoints,
# pipes, and sinks that are not media files. Skipping them is a decision, not
# a result, and it is reported as such. Only names that are muxers in this
# build belong here; `stale_exclusions` checks that.
# Rows this build cannot reach through its own entry point, by intent. A muxer
# can be fine for one intent and unusable for another (roq and swf write video
# and refuse a bare audio stream), so the exclusion is per row, not per muxer.
EXCLUDED_ROWS: dict[tuple[str, str], str] = {
    ("cpk", "audio"): "this build refuses to write an audio stream into "
                      "film_cpk: three codecs tried, each exits 234 with "
                      "'Nothing was written into output file'",
    ("roq", "audio"): "the container's duration field is not the duration of "
                      "its audio (an intact 10 s file reports 5.05 s), so a "
                      "truncated file cannot be told from a complete one by "
                      "either the tail or the decode; it is not published as "
                      "verified when it cannot be shown to be complete",
    ("swf", "audio"): "the container's duration field is not the duration of "
                      "its audio (an intact 10 s file reports 10.61 s and a "
                      "60% cut reports 6.36 s), so a truncated file cannot be "
                      "told from a complete one; it is not published as "
                      "verified when it cannot be shown to be complete",
}

EXCLUDED_MUXERS: dict[str, str] = {
    "hls": "network playlist, needs a segment tree and a server path",
    "dash": "network playlist, needs a segment tree and a server path",
    "sap": "network announce",
    "rtsp": "network endpoint",
    "rtp": "network endpoint",
    "rtp_mpegts": "network endpoint",
    "smoothstreaming": "network playlist",
    "webm_chunk": "chunked stream output",
    "webm_dash_manifest": "stream manifest",
    "hds": "network playlist",
    "segment": "segmenter, writes a tree of files",
    "stream_segment": "segmenter, writes a tree of files",
    "tee": "fan-out to other outputs",
    "fifo": "named pipe",
    "image2pipe": "pipe output",
    "whip": "network ingest endpoint",
    "null": "discards the output, so nothing can be read back",
    "md5": "checksum sink, not a media file",
    "psp": "measured as verified, but writes nothing at the target path, so no "
           "conversion through the entry point can reach it",
    "framecrc": "checksum sink, not a media file",
    "framehash": "checksum sink, not a media file",
    "framemd5": "checksum sink, not a media file",
    "hash": "checksum sink, not a media file",
    "streamhash": "checksum sink, not a media file",
    "uncodedframecrc": "checksum sink, not a media file",
    "crc": "checksum sink, not a media file",
    "mkvtimestamp_v2": "timestamp text file, not a media container",
    "ffmetadata": "metadata file, not a media container",
    "data": "raw data sink",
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
    "g726le": ("-ar", "8000", "-ac", "1"),
    "adpcm_g726": ("-ar", "8000", "-ac", "1"),
    "adpcm_g726le": ("-ar", "8000", "-ac", "1"),
    "ilbc": ("-ar", "8000", "-ac", "1"),
    "wmav1": ("-ar", "44100"),
    "wmav2": ("-ar", "44100"),
    "lc3": ("-ar", "48000", "-ac", "1"),
    "roq_dpcm": ("-ar", "22050", "-ac", "1"),
    "dts": ("-ar", "48000"),
}

# Containers whose own rules go beyond the codec's: a sample rate the muxer
# demands, a raster it demands, or a video stream it will not do without.
CONTAINER_HINTS: dict[str, dict[str, object]] = {
    "mxf": {"audio": ("-ar", "48000")},
    "mxf_d10": {"audio": ("-ar", "48000")},
    "mxf_opatom": {"audio": ("-ar", "48000")},
    "gxf": {"audio": ("-ar", "48000")},
    "dv": {"audio": ("-ar", "48000", "-ac", "2")},
    "dts": {"audio": ("-ar", "48000")},
    "roq": {"audio": ("-ar", "22050", "-ac", "1")},
    "psp": {"needs_video": True},
    "amv": {"needs_video": True},
    "ico": {"video": ("-s", "256x256")},
}

IMAGE_MUXERS = {"image2", "webp", "avif", "ico", "apng", "mjpeg"}
# ffprobe names a single-image file after the pipe demuxer that reads it.
IMAGE_PIPE_NAMES = {"jpeg_pipe", "png_pipe", "webp_pipe", "gif_pipe", "bmp_pipe",
                    "tiff_pipe", "pnm_pipe", "sgi_pipe", "sunrast_pipe"}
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

# The line FFmpeg prints for each output stream: the codec it wrote and the
# encoder that wrote it, e.g.
#   Stream #1:0 -> #0:1 (pcm_s16le (native) -> amr_nb (libopencore_amrnb))
_STREAM_MAP_RE = re.compile(
    r"Stream #\d+:\d+ -> #0:\d+ \(.*? -> ([^ ()]+) \(([^)]+)\)\)"
)


def _encoder_from_log(stderr: str, codec: str) -> str | None:
    """The encoder FFmpeg named for the output stream carrying this codec.

    This is the run's own account of what it used, so it holds even on a build
    whose encoder listing prints no `(codec x)` suffix to resolve a codec name
    from. FFmpeg prints `native` instead of the encoder's name when the encoder
    is the codec's own and is named after the codec; that is not an encoder
    name, and a caller asking this question is asking for one, so it answers
    None.
    """

    for match in _STREAM_MAP_RE.finditer(stderr or ""):
        if match.group(1) != codec:
            continue
        ran = match.group(2)
        if ran in (codec, "native"):
            return None
        return ran
    return None


@dataclass
class AuditResult:
    muxer: str
    intent: str
    status: str
    extension: str = ""
    codecs: dict = field(default_factory=dict)
    params: dict = field(default_factory=dict)
    output_bytes: int = 0
    elapsed_s: float = 0.0
    # The whole check's wall clock, which is not elapsed_s: elapsed_s is the
    # time inside the attempts, and a row also pays for sample generation, the
    # probe, and a readback decode - each a process start. The sum of elapsed_s
    # over a pass is seconds while the pass is minutes, so without this field a
    # reader cannot explain a pass time from the record and has to time the box.
    wall_s: float = 0.0
    # Every ok run behind the cost, in order: three separate runs of the same
    # operation on the same input with the same build, not one run read three
    # times. A median needs more than one number to be a median.
    samples_s: list = field(default_factory=list)
    samples_bytes: list = field(default_factory=list)
    readback: str = ""
    detail: str = ""
    attempts: int = 0
    identified: list = field(default_factory=list)
    declared: bool = True
    headerless: bool = False
    # Which revision of the measuring code produced this row. A change to the
    # logic that decides a number invalidates the rows it would have changed,
    # on the commit that made that change, with no clock involved.
    measured_by: str = ""
    # The build this row was measured on. A row measured on another machine
    # describes that machine, whatever table it ends up in.
    measured_on: str = ""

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
            "params": dict(self.params),
            "output_bytes": self.output_bytes,
            "elapsed_s": round(self.elapsed_s, 3),
            "wall_s": round(self.wall_s, 3),
            "samples_s": [round(value, 3) for value in self.samples_s],
            "samples_bytes": list(self.samples_bytes),
            "readback": self.readback,
            "detail": self.detail[:600],
            "attempts": self.attempts,
            "identified": list(self.identified),
            "declared": self.declared,
            "headerless": self.headerless,
            "measured_by": self.measured_by,
            "measured_on": self.measured_on,
        }


@dataclass
class Attempt:
    ok: bool
    wrote: bool
    codecs: dict = field(default_factory=dict)
    params: dict = field(default_factory=dict)
    out_path: str = ""
    detail: str = ""
    elapsed: float = 0.0
    headerless: bool = False
    identified: list = field(default_factory=list)


def stale_exclusions(catalog: Catalog) -> list[str]:
    """Exclusion entries that name something this build does not mux."""

    muxers = {entry.name for entry in catalog.inventory.muxers}
    return sorted(set(EXCLUDED_MUXERS) - muxers)


def _ext_for(muxer: str, catalog: Catalog) -> str:
    if muxer == "image2":
        # image2 is a sequence writer; a single frame needs a real image format.
        return "png"
    declared = catalog.muxer_defaults(muxer).get("extensions", "")
    candidates = [
        part.strip().lower().lstrip(".")
        for part in declared.split(",")
        if part.strip().lstrip(".").isalnum()
    ]
    if candidates:
        # The most specific extension: the one fewest other muxers claim.
        return sorted(
            candidates,
            key=lambda ext: (len(catalog.muxers_for(ext)), len(ext), ext),
        )[0]
    entry = catalog.format_entry(muxer)
    if entry and entry.aliases:
        for alias in entry.aliases:
            if alias.isalnum():
                return alias
        return entry.aliases[0]
    return muxer if muxer.isalnum() else "bin"


def _container_names(catalog: Catalog, muxer: str, extension: str) -> set[str]:
    """Container names a file written by this muxer may legitimately carry."""

    names = {muxer}
    entry = catalog.format_entry(muxer)
    if entry:
        names |= set(entry.aliases)
    names |= set(catalog.demuxers_for(extension))
    names |= set(catalog.muxers_for(extension))
    return names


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


def _verify(
    binaries: Binaries,
    out_path: str,
    muxer: str,
    intent: str,
    timeout: float,
    allowed_formats: set[str] | None = None,
    expected_formats: set[str] | None = None,
) -> tuple[bool, str, str, list]:
    """Read the written file back and check it is the container asked for.

    Headerless formats (raw PCM, raw video) cannot be probed without being told
    their format, so the read-back retries with the format named. Those rows
    are marked headerless because the file carries no header to check.
    """

    payload, error = _probe(binaries, out_path, timeout)
    readback = "probed"
    hinted = False
    if payload is None:
        payload, forced_error = _probe(binaries, out_path, timeout, forced_format=muxer)
        if payload is None:
            return False, "", f"written file does not probe: {error or forced_error}", []
        readback = "probed with format hint"
        hinted = True
    kinds = {stream.get("codec_type") for stream in payload.get("streams", [])}
    identified = [
        name for name in
        (payload.get("format", {}) or {}).get("format_name", "").split(",") if name
    ]
    if intent == "audio" and "audio" not in kinds:
        return False, readback, f"written file has streams {sorted(k for k in kinds if k)}", identified
    if intent == "video" and "video" not in kinds:
        return False, readback, f"written file has streams {sorted(k for k in kinds if k)}", identified
    if intent == "subtitle" and "subtitle" not in kinds:
        return False, readback, f"written file has streams {sorted(k for k in kinds if k)}", identified
    image_written = bool(set(identified) & IMAGE_PIPE_NAMES)
    if allowed_formats is not None and not (set(identified) & allowed_formats) and not image_written:
        if expected_formats:
            return (
                False, readback,
                f"written file identifies as {identified or ['unknown']}, "
                f"not as {sorted(expected_formats)}",
                identified,
            )
        readback = f"{readback}, written as {','.join(identified) or 'unknown'}"
    if not _decodes(
        binaries, out_path, muxer if hinted else None, timeout, intent
    ):
        return False, readback, "written file does not decode", identified
    return True, f"{readback}+decoded", "", identified


def _attempt(
    catalog: Catalog,
    muxer: str,
    intent: str,
    extension: str,
    workdir: str,
    timeout: float,
    choice: CodecChoice,
    with_audio: bool = True,
    with_video: bool = False,
    audio_choice: CodecChoice | None = None,
) -> Attempt:
    binaries = catalog.binaries
    out_path = os.path.join(workdir, f"probe-{muxer}-{intent}.{extension}")
    if os.path.exists(out_path):
        os.remove(out_path)
    codecs: dict = {}
    params: dict = {}
    container = CONTAINER_HINTS.get(muxer, {})
    argv: list[str] = [binaries.ffmpeg, "-hide_banner", "-nostdin", "-y"]
    inputs: list[str] = []
    maps: list[str] = []
    outputs: list[str] = []

    def merge_options(*groups: list[str]) -> list[str]:
        merged: list[str] = []
        seen: set[str] = set()
        for group in groups:
            index = 0
            while index < len(group):
                flag = group[index]
                value = group[index + 1] if index + 1 < len(group) else None
                if flag not in seen:
                    seen.add(flag)
                    merged.append(flag)
                    if value is not None:
                        merged.append(value)
                index += 2
        return merged

    def video_options(codec: str, declared: str | None = None) -> list[str]:
        names = [codec] + ([declared] if declared and declared != codec else [])
        hints: list[str] = []
        for name in names:
            hints = list(VIDEO_CODEC_HINTS.get(name, {}).get("video", ()))
            if hints:
                break
        if not hints and not any(name in IMAGE_VIDEO_CODECS for name in names):
            hints = ["-pix_fmt", "yuv420p"]
        extra = container.get("video", ())
        return merge_options(hints, list(extra) if isinstance(extra, tuple) else [])

    def audio_options(codec: str, declared: str | None = None) -> list[str]:
        names = [codec] + ([declared] if declared and declared != codec else [])
        hints: list[str] = []
        for name in names:
            hints = list(ENCODER_INPUT_HINTS.get(name, ()))
            if hints:
                break
        if "-ac" not in hints and intent != "video":
            hints = ["-ac", "1", *hints]
        extra = container.get("audio", ())
        # The codec's own requirement wins over the container's preference.
        return merge_options(hints, list(extra) if isinstance(extra, tuple) else [])

    def encoder(kind: str, name: str | None) -> str | None:
        """The encoder this build will actually run for that codec name."""

        if not name:
            return None
        return catalog.resolve_encoder_name(kind, name)

    if intent == "audio":
        sound = encoder("audio", choice.name)
        codecs["audio"] = sound
        # An audio conversion starts from an audio file, so the row is measured
        # that way. A row measured with a video track in it is not an audio
        # cost: a caller extracting sound from a recording has no picture to
        # give it, and run() refuses the target outright.
        inputs += ["-f", "lavfi", "-i", AUDIO_SOURCE]
        aopts = audio_options(sound, choice.name)
        maps = ["-map", "0:a:0"]
        outputs = ["-c:a", sound, *aopts]
        params = {"audio_codec": sound, "audio_opts": aopts}
    elif intent == "video":
        picture = encoder("video", choice.name)
        codecs["video"] = picture
        inputs += ["-f", "lavfi", "-i", VIDEO_SOURCE]
        vopts = video_options(picture, choice.name)
        params = {"video_codec": picture, "video_opts": vopts}
        if with_audio:
            # The muxer's declared audio codec is a codec name, not necessarily
            # an encoder name (matroska declares `vorbis`, this build encodes
            # it as `libvorbis`), so the caller supplies the candidate to try.
            sound_choice = audio_choice or catalog.pick_encoder(muxer, "audio")
            sound = encoder("audio", sound_choice.name) if sound_choice else None
            if sound:
                inputs += ["-f", "lavfi", "-i", AUDIO_SOURCE]
                aopts = audio_options(sound, sound_choice.name)
                maps = ["-map", "0:v:0", "-map", "1:a:0"]
                outputs = ["-c:v", picture, *vopts, "-c:a", sound,
                           *aopts, "-shortest"]
                codecs["audio"] = sound
                params.update({"audio_codec": sound, "audio_opts": aopts})
            else:
                with_audio = False
        if not with_audio:
            maps = ["-map", "0:v:0"]
            outputs = ["-c:v", picture, *vopts, "-an"]
        if muxer in IMAGE_MUXERS:
            outputs += ["-frames:v", "1"]
            if muxer == "image2":
                outputs += ["-update", "1"]
    else:
        caption = encoder("subtitle", choice.name)
        codecs["subtitle"] = caption
        sample = os.path.join(workdir, "sample.srt")
        if not os.path.exists(sample):
            with open(sample, "w", encoding="utf-8") as handle:
                handle.write(SAMPLE_SRT)
        # A subtitle conversion starts from a subtitle file, so the row is
        # measured that way. A row measured with a video track in it is not a
        # subtitle cost: nobody converting a bare .srt can reach it, and the
        # number would be quoted for storage planning that never happens.
        inputs += ["-i", sample]
        maps = ["-map", "0:s:0"]
        outputs = ["-c:s", caption]
        params = {"subtitle_codec": caption}
        # No video-stream fallback on purpose: a container that cannot carry
        # a subtitle track on its own is not a subtitle target, however well
        # its muxer handles one alongside picture.

    argv += inputs + maps + outputs + ["-strict", "-2", "-f", muxer, out_path]
    started = time.time()
    try:
        completed = run(argv, check=False, timeout=timeout)
    except FFmpegError as exc:
        return Attempt(False, False, codecs, params, out_path, str(exc)[:400],
                       time.time() - started)
    elapsed = time.time() - started
    if completed.returncode != 0:
        detail = " | ".join(
            line for line in completed.stderr.strip().splitlines()[-3:]
        )[:400]
        return Attempt(False, False, codecs, params, out_path, detail, elapsed)
    if not os.path.exists(out_path) or os.path.getsize(out_path) == 0:
        return Attempt(False, False, codecs, params, out_path,
                       "ffmpeg reported success but wrote no bytes", elapsed)
    # The run's own log names the encoder it used for each stream. Where the
    # build's listing could not resolve a codec name to an encoder, this is
    # the record of what actually ran.
    for kind in ("video", "audio", "subtitle"):
        key = f"{kind}_codec"
        name = params.get(key) or codecs.get(kind)
        if not name or catalog.encoder_available(name, kind):
            continue
        ran = _encoder_from_log(completed.stderr, name)
        if ran:
            params[key] = ran
            codecs[kind] = ran
    ok, readback, detail, identified = _verify(
        binaries, out_path, muxer, intent, timeout,
        allowed_formats=_container_names(catalog, muxer, extension),
        expected_formats=set(catalog.demuxers_for(extension)),
    )
    if not ok:
        return Attempt(False, True, codecs, params, out_path, detail, elapsed,
                       identified=identified)
    return Attempt(True, True, codecs, params, out_path, readback, elapsed,
                   headerless="hint" in readback, identified=identified)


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
        if "subtitle" in intents and "subtitle" not in wanted and defaults.get("video"):
            # A video container carries a subtitle track even when its help
            # does not name a default subtitle codec (mp4 and mov do not).
            wanted.append("subtitle")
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
        container = CONTAINER_HINTS.get(name, {})
        for intent in wanted:
            row_started = time.monotonic()

            def _emit(result, _started=row_started):
                result.wall_s = round(time.monotonic() - _started, 3)
                results.append(result)

            if (name, intent) in EXCLUDED_ROWS:
                _emit(AuditResult(name, intent, EXCLUDED,
                                  detail=EXCLUDED_ROWS[(name, intent)]))
                continue
            choices = catalog.encoder_candidates(name, intent, limit=candidates)
            if not choices:
                _emit(
                    AuditResult(name, intent, FAILED, extension=extension,
                                detail="this build has no encoder for that kind of stream")
                )
                continue
            modes: list[dict] = [{}]
            if intent == "audio" and (defaults.get("video") or container.get("needs_video")):
                # Some containers only carry audio next to a video stream.
                modes.append({"with_video": True})
            elif intent == "video":
                # A video row is proven with sound first, then without. A row
                # proven with `-an` plans a conversion that silently drops the
                # audio, so whether the container can carry sound has to be
                # measured rather than assumed from its declared default.
                modes = [{"with_audio": True}, {"with_audio": False}]

            attempts = 0
            first: AuditResult | None = None
            chosen: AuditResult | None = None
            unreadable: AuditResult | None = None
            plain: AuditResult | None = None
            for mode in modes:
                carries_extra = bool(mode.get("with_audio") or mode.get("with_video"))
                audio_choices: list[CodecChoice | None] = [None]
                if intent == "video" and mode.get("with_audio"):
                    audio_choices = list(
                        catalog.encoder_candidates(name, "audio", limit=candidates)
                    ) or [None]
                pairs = [
                    (choice, sound)
                    for choice in choices
                    for sound in audio_choices
                ]
                for choice, sound in pairs:
                    attempts += 1
                    attempt = _attempt(
                        catalog, name, intent, extension, workdir, timeout,
                        choice=choice, with_audio=mode.get("with_audio", False),
                        with_video=mode.get("with_video", False),
                        audio_choice=sound,
                    )
                    size = (os.path.getsize(attempt.out_path)
                            if os.path.exists(attempt.out_path) else 0)
                    result = AuditResult(
                        name, intent,
                        VERIFIED if attempt.ok else (
                            WRITTEN_UNREADABLE if attempt.wrote else FAILED
                        ),
                        extension=extension, codecs=attempt.codecs,
                        params=attempt.params, output_bytes=size,
                        elapsed_s=attempt.elapsed,
                        readback=attempt.detail if attempt.ok else "",
                        detail="" if attempt.ok else attempt.detail,
                        attempts=attempts,
                        identified=list(attempt.identified),
                        declared=intent in declared,
                        headerless=attempt.headerless,
                        measured_by=measurement_code_identity(),
                        measured_on=build_identity(catalog.binaries),
                    )
                    if first is None:
                        first = result
                    if not carries_extra and plain is None:
                        plain = result
                    if attempt.ok:
                        # Two more runs of the same operation, so the row has
                        # min_samples real measurements and a real range.
                        result.samples_s = [round(attempt.elapsed, 3)]
                        result.samples_bytes = [size]
                        for _ in range(contract.MIN_SAMPLES - 1):
                            again = _attempt(
                                catalog, name, intent, extension, workdir, timeout,
                                choice=choice,
                                with_audio=mode.get("with_audio", False),
                                with_video=mode.get("with_video", False),
                                audio_choice=sound,
                            )
                            if not again.ok:
                                break
                            again_size = (os.path.getsize(again.out_path)
                                          if os.path.exists(again.out_path) else 0)
                            result.samples_s.append(round(again.elapsed, 3))
                            result.samples_bytes.append(again_size)
                        result.elapsed_s = sorted(result.samples_s)[
                            len(result.samples_s) // 2]
                        result.output_bytes = sorted(result.samples_bytes)[
                            len(result.samples_bytes) // 2]
                    if attempt.ok:
                        chosen = result
                        break
                    if attempt.wrote:
                        if intent == "video" and mode.get("with_audio"):
                            # A file written with sound that does not read back
                            # is not this container's answer yet: the sound may
                            # be why it failed, and the row without sound may
                            # still verify. Keep it as the fallback.
                            if unreadable is None:
                                unreadable = result
                            continue
                        # The muxer produced a file: that is its answer, and
                        # another codec will not make the build read it back.
                        chosen = result
                        break
                if chosen is not None:
                    break
            if chosen is not None and chosen.status == VERIFIED:
                _emit(chosen)
            else:
                # Nothing verified. A file that was written is a stronger fact
                # than a refusal, and the attempt without an extra stream is
                # the container's own answer.
                written = [
                    item for item in (plain, unreadable, chosen)
                    if item is not None and item.status == WRITTEN_UNREADABLE
                ]
                _emit(written[0] if written else (plain or chosen or first))
    return results


def summarise(results: list[AuditResult]) -> dict:
    by_status: dict[str, int] = {}
    by_intent: dict[str, dict[str, int]] = {}
    for item in results:
        by_status[item.status] = by_status.get(item.status, 0) + 1
        bucket = by_intent.setdefault(item.intent, {})
        bucket[item.status] = bucket.get(item.status, 0) + 1
    verified = {item.muxer for item in results if item.status == VERIFIED}
    unreadable = {item.muxer for item in results if item.status == WRITTEN_UNREADABLE}
    failed = {item.muxer for item in results if item.status == FAILED}
    headerless = [item for item in results if item.status == VERIFIED and item.headerless]
    failed_declared = [item for item in results
                       if item.status == FAILED and item.declared]
    failed_probed = [item for item in results
                     if item.status == FAILED and not item.declared]
    return {
        "failed_declared": len(failed_declared),
        "failed_probed": len(failed_probed),
        "checks": len(results),
        "by_status": by_status,
        "by_intent": by_intent,
        "containers_verified": len(verified),
        "containers_attempted": len(verified | unreadable | failed),
        "containers_written_unreadable_only": len(unreadable - verified),
        "headerless_verified": len(headerless),
        "failed_containers": len(failed),
    }


# The modules whose logic can change a measured number: how a command is built,
# which encoder is chosen, how the written file is judged, how the binaries are
# found, and the policy numbers (sample count, tolerance) that decide what a row
# publishes. Editing any of them invalidates a row it would have changed.
MEASUREMENT_MODULES = ("audit.py", "catalog.py", "contract.py", "ffmpeg.py",
                       "probe.py")

_CODE_IDENTITY: str | None = None


def measurement_code_identity() -> str:
    """A digest of the code that measures and judges a row."""

    global _CODE_IDENTITY
    if _CODE_IDENTITY is not None:
        return _CODE_IDENTITY
    import hashlib

    digest = hashlib.sha256()
    here = os.path.dirname(os.path.abspath(__file__))
    for name in MEASUREMENT_MODULES:
        path = os.path.join(here, name)
        digest.update(name.encode("utf-8"))
        try:
            with open(path, "rb") as handle:
                digest.update(handle.read())
        except OSError:
            digest.update(b"unreadable")
    _CODE_IDENTITY = digest.hexdigest()[:16]
    return _CODE_IDENTITY


def _replace_with_retry(source: str, target: str, attempts: int = 6) -> None:
    """Replace a file, waiting out a destination another process has open.

    On Windows a replace fails with a sharing violation while any process holds
    the destination open, and a consumer that reads the table while a job writes
    it is ordinary. The retry is short and bounded: a reader that holds the file
    for longer than this is a different problem, and the caller is told.
    """

    delay = 0.02
    for attempt in range(attempts):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(delay)
            delay *= 2


def atomic_write(path: str, payload: dict) -> None:
    """Write a table so a crash leaves the previous one, never half of this one.

    A truncated audit table is not a slow path: load() cannot parse it, so the
    engine never comes up again. The write goes to a temporary file beside the
    target and replaces it in one step, and the temporary is removed if the
    write fails.
    """

    directory = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(directory, exist_ok=True)
    handle_path = os.path.join(directory,
                               f".{os.path.basename(path)}.tmp-{os.getpid()}")
    try:
        with open(handle_path, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=1, ensure_ascii=False)
            handle.flush()
            os.fsync(handle.fileno())
        _replace_with_retry(handle_path, path)
    except BaseException:
        try:
            os.remove(handle_path)
        except OSError:
            pass
        raise


def write_results(path: str, catalog: Catalog, results: list[AuditResult]) -> dict:
    payload = {
        "schema": "formats-engine/audit/2",
        # When the numbers in this file were measured, not when the file was
        # written. A re-run elsewhere gives a different value because the
        # measurement is different; it is provenance for every row below, and
        # every cost envelope's measured_at comes from it.
        "recorded_at": _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat(),
        "build": {**catalog.binaries.as_dict(),
                  "identity": build_identity(catalog.binaries),
                  "measurement_code": measurement_code_identity()},
        "summary": summarise(results),
        "results": [item.as_dict() for item in results],
    }
    atomic_write(path, payload)
    return payload


def load_audit(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)
