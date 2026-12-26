"""Parse what a specific FFmpeg build reports about itself.

Everything the engine knows about formats comes from the build's own
listings: `-formats`, `-decoders`, `-encoders`, and per-format
`-h demuxer=NAME` / `-h muxer=NAME` help. Nothing is copied from
documentation, so a different build (another version, a Windows build, a
build with extra libraries) produces a different, accurate inventory instead
of an inherited claim.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .ffmpeg import Binaries, run

_KIND = {"A": "audio", "V": "video", "S": "subtitle", "D": "data", "T": "attachment"}

# Encoder names FFmpeg gives a hardware backend, by the suffix it names them
# with: h264_amf, h264_qsv, h264_nvenc, h264_vaapi, h264_videotoolbox,
# h264_v4l2m2m, h264_mediacodec, h264_omx, h264_rkmpp, h264_vulkan,
# h264_d3d12va, h264_mf. A build can list one of these before the software
# encoder for the same codec.
HARDWARE_ENCODER_SUFFIXES: tuple[str, ...] = (
    "_nvenc", "_qsv", "_amf", "_vaapi", "_videotoolbox", "_v4l2m2m",
    "_mediacodec", "_omx", "_rkmpp", "_vulkan", "_d3d12va", "_mf",
    "_mmal", "_ohcodec", "_cuvid",
)


def is_hardware_encoder(name: str) -> bool:
    """Whether an encoder name names a hardware backend."""

    lowered = (name or "").lower()
    return any(lowered.endswith(suffix) for suffix in HARDWARE_ENCODER_SUFFIXES)

_CODEC_RE = re.compile(r"^\s([AVSDT])([A-Z.]{5})\s+(\S+)\s*(.*)$")
_CODEC_SUFFIX_RE = re.compile(r"\(codec ([A-Za-z0-9_]+)\)\s*$")
_DEFAULT_RE = re.compile(r"Default (video|audio|subtitle) codec:\s*([A-Za-z0-9_]+)")
_EXTENSIONS_RE = re.compile(r"Common extensions:\s*([^\n]+?)\.?\s*$")


@dataclass(frozen=True)
class FormatEntry:
    names: tuple[str, ...]
    demux: bool
    mux: bool
    device: bool = False
    description: str = ""

    @property
    def name(self) -> str:
        return self.names[0]

    @property
    def aliases(self) -> tuple[str, ...]:
        return self.names[1:]

    @property
    def is_container(self) -> bool:
        return self.demux and self.mux and not self.device


@dataclass(frozen=True)
class CodecEntry:
    name: str
    kind: str  # audio / video / subtitle / data / attachment
    experimental: bool
    description: str
    # The codec this encoder produces, as the build's own listing names it in
    # "(codec x)". Equal to `name` when the build prints no suffix, which is
    # what it does when the encoder is named after its codec.
    codec: str = ""

    @property
    def codec_name(self) -> str:
        return self.codec or self.name


@dataclass(frozen=True)
class Inventory:
    formats: tuple[FormatEntry, ...]
    decoders: tuple[CodecEntry, ...]
    encoders: tuple[CodecEntry, ...]
    muxer_info: dict[str, dict[str, str]] = field(default_factory=dict)
    demuxer_info: dict[str, dict[str, str]] = field(default_factory=dict)

    @property
    def demuxers(self) -> tuple[FormatEntry, ...]:
        return tuple(f for f in self.formats if f.demux and not f.device)

    @property
    def muxers(self) -> tuple[FormatEntry, ...]:
        return tuple(f for f in self.formats if f.mux and not f.device)

    @property
    def devices(self) -> tuple[FormatEntry, ...]:
        return tuple(f for f in self.formats if f.device)

    def decoder_names(self, kind: str | None = None) -> set[str]:
        return {c.name for c in self.decoders if kind is None or c.kind == kind}

    def encoder_names(self, kind: str | None = None) -> set[str]:
        return {c.name for c in self.encoders if kind is None or c.kind == kind}

    def encoder_for_codec(self, codec: str, kind: str | None = None) -> str | None:
        """The encoder to use for a codec name on this build, or None.

        `-c:a mp3` works even though no encoder is called `mp3`: FFmpeg picks
        the first encoder that produces that codec. The build lists encoders in
        registration order, which is the order FFmpeg picks from - but a build
        can list a hardware encoder first (h264_amf, h264_qsv, h264_nvenc), and
        on a machine without that device it cannot initialise while the
        software encoder listed after it can. The audit proves that a format
        can be written and read back, not that a particular device works, so a
        software encoder is preferred. A hardware encoder is still the answer
        when it is the only one this build has for that codec.
        """

        candidates = [
            entry.name for entry in self.encoders
            if entry.codec_name == codec and (kind is None or entry.kind == kind)
        ]
        if not candidates:
            return None
        software = [name for name in candidates if not is_hardware_encoder(name)]
        return (software or candidates)[0]

    def muxer(self, name: str) -> FormatEntry | None:
        for entry in self.muxers:
            if entry.name == name:
                return entry
        return None


def parse_formats(text: str) -> tuple[FormatEntry, ...]:
    """Parse `ffmpeg -formats`.

    The listing is fixed-width: one leading space, a demux flag, a mux flag, a
    device flag, then the comma-separated names, then the description.
    """

    entries: list[FormatEntry] = []
    for line in text.splitlines():
        if len(line) < 6:
            continue
        demux_flag, mux_flag, device_flag = line[1], line[2], line[3]
        if demux_flag not in "D. " or mux_flag not in "E. " or device_flag not in "d. ":
            continue
        body = line[5:].strip()
        if not body or body.startswith("--") or body.startswith("="):
            continue
        fields = body.split(None, 1)
        names_field = fields[0]
        if names_field.startswith("=") or names_field == ",":
            continue
        description = fields[1].strip() if len(fields) > 1 else ""
        if description.startswith("="):
            continue
        names = tuple(n for n in names_field.split(",") if n)
        if not names:
            continue
        entries.append(
            FormatEntry(
                names=names,
                demux=demux_flag == "D",
                mux=mux_flag == "E",
                device=device_flag == "d",
                description=description,
            )
        )
    return tuple(entries)


def parse_codecs(text: str) -> tuple[CodecEntry, ...]:
    entries: list[CodecEntry] = []
    for line in text.splitlines():
        match = _CODEC_RE.match(line)
        if not match:
            continue
        kind_char, flags, name, description = match.groups()
        if name.startswith("="):
            continue
        codec_match = _CODEC_SUFFIX_RE.search(description)
        entries.append(
            CodecEntry(
                name=name,
                kind=_KIND.get(kind_char, "unknown"),
                experimental="X" in flags,
                description=description.strip(),
                codec=codec_match.group(1) if codec_match else "",
            )
        )
    return tuple(entries)


def parse_format_help(text: str) -> dict[str, str]:
    """Read a format's own declaration: its extensions and default codecs."""

    info: dict[str, str] = {}
    for line in text.splitlines():
        match = _DEFAULT_RE.search(line)
        if match:
            info[match.group(1)] = match.group(2)
            continue
        match = _EXTENSIONS_RE.search(line)
        if match:
            info["extensions"] = match.group(1).strip().rstrip(".")
    return info



def _help(binaries: Binaries, kind: str, name: str) -> dict[str, str]:
    completed = run(
        [binaries.ffmpeg, "-hide_banner", "-h", f"{kind}={name}"], check=False
    )
    return parse_format_help(completed.stdout + "\n" + completed.stderr)


def read_inventory(binaries: Binaries, with_help: bool = True) -> Inventory:
    formats = parse_formats(
        run([binaries.ffmpeg, "-hide_banner", "-formats"]).stdout
    )
    decoders = parse_codecs(
        run([binaries.ffmpeg, "-hide_banner", "-decoders"]).stdout
    )
    encoders = parse_codecs(
        run([binaries.ffmpeg, "-hide_banner", "-encoders"]).stdout
    )
    muxer_info: dict[str, dict[str, str]] = {}
    demuxer_info: dict[str, dict[str, str]] = {}
    if with_help:
        for entry in formats:
            if entry.device:
                continue
            if entry.mux:
                info = _help(binaries, "muxer", entry.name)
                if info:
                    muxer_info[entry.name] = info
            if entry.demux:
                info = _help(binaries, "demuxer", entry.name)
                if info:
                    demuxer_info[entry.name] = info
    return Inventory(
        formats=formats,
        decoders=decoders,
        encoders=encoders,
        muxer_info=muxer_info,
        demuxer_info=demuxer_info,
    )
