"""Turn a build's inventory into a queryable capability catalog."""

from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass, field
from typing import Iterable

from .ffmpeg import Binaries
from .inventory import FormatEntry, Inventory, read_inventory

# Encoder preferences, used only when the muxer's own declared default is not
# available in this build. These are preferences, not claims: every name is
# checked against the build's encoder list before it is used.
ENCODER_PREFERENCE: dict[str, tuple[str, ...]] = {
    "audio": (
        "libmp3lame", "aac", "libvorbis", "libopus", "flac", "pcm_s16le",
        "ac3", "mp2", "wmav2", "alac", "pcm_s24le", "adpcm_ima_wav",
        "libtwolame", "amr_nb", "libspeex",
    ),
    "video": (
        "libx264", "mpeg4", "libvpx-vp9", "libvpx", "libx265", "libaom-av1",
        "mjpeg", "png", "h263", "mpeg2video", "wmv2", "rawvideo", "gif",
    ),
    "subtitle": (
        "srt", "subrip", "ass", "webvtt", "mov_text", "dvdsub",
        "dvb_subtitle", "microdvd",
    ),
}

INTENT_KINDS = {"audio": "audio", "video": "video", "subtitle": "subtitle"}

# When a muxer names a codec whose encoder is called something else, this is
# the name bridge. It is a naming fact about FFmpeg, not a capability claim:
# every target is still checked against the build's encoder list.
CODEC_TO_ENCODER: dict[str, str] = {
    "vorbis": "libvorbis",
    "opus": "libopus",
    "theora": "libtheora",
    "mp3": "libmp3lame",
    "webp": "libwebp",
    "h264": "libx264",
    "hevc": "libx265",
    "av1": "libaom-av1",
    "vp8": "libvpx",
    "vp9": "libvpx-vp9",
}


@dataclass(frozen=True)
class CodecChoice:
    name: str | None
    kind: str
    source: str  # "muxer-default" | "preference" | "none"
    candidates_tried: tuple[str, ...] = ()


AUDIO_CODEC_ALIASES = {
    # codec name reported by ffprobe -> decoder names this build may use
    "dts": ("dca",),
    "dca": ("dts",),
    "adpcm_g722": ("g722",),
    "g722": ("adpcm_g722",),
    "adpcm_g726": ("g726",),
    "adpcm_g726le": ("g726le",),
    "mp3float": ("mp3",),
}


@dataclass
class Catalog:
    binaries: Binaries
    inventory: Inventory
    generated_at: str = ""

    # -- derived indexes -------------------------------------------------
    _read_ext: dict[str, list[str]] = field(default_factory=dict, repr=False)
    _write_ext: dict[str, list[str]] = field(default_factory=dict, repr=False)
    _encoders_by_kind: dict[str, set[str]] = field(default_factory=dict, repr=False)
    _decoders_by_kind: dict[str, set[str]] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        for entry in self.inventory.demuxers:
            extensions = set(entry.aliases)
            extensions |= _split_extensions(
                self.inventory.demuxer_info.get(entry.name, {}).get("extensions", "")
            )
            if entry.name in self.inventory.muxer_info:
                extensions |= _split_extensions(
                    self.inventory.muxer_info[entry.name].get("extensions", "")
                )
            for ext in sorted(extensions):
                self._read_ext.setdefault(ext.lower(), []).append(entry.name)
        for entry in self.inventory.muxers:
            extensions = set(entry.aliases)
            extensions |= _split_extensions(
                self.inventory.muxer_info.get(entry.name, {}).get("extensions", "")
            )
            for ext in sorted(extensions):
                self._write_ext.setdefault(ext.lower(), []).append(entry.name)
        for kind in ("audio", "video", "subtitle", "data", "attachment"):
            self._encoders_by_kind[kind] = self.inventory.encoder_names(kind)
            self._decoders_by_kind[kind] = self.inventory.decoder_names(kind)
        if not self.generated_at:
            self.generated_at = _dt.datetime.now(_dt.timezone.utc).replace(
                microsecond=0
            ).isoformat()

    # -- lookups ---------------------------------------------------------
    @property
    def read_extensions(self) -> dict[str, list[str]]:
        return self._read_ext

    @property
    def write_extensions(self) -> dict[str, list[str]]:
        return self._write_ext

    def demuxers_for(self, extension: str) -> list[str]:
        return list(self._read_ext.get(_norm(extension), []))

    def muxers_for(self, extension: str) -> list[str]:
        return list(self._write_ext.get(_norm(extension), []))

    def can_read_extension(self, extension: str) -> bool:
        return bool(self.demuxers_for(extension))

    def can_write_extension(self, extension: str) -> bool:
        return bool(self.muxers_for(extension))

    def decoder_available(self, codec_name: str) -> bool:
        return codec_name in self._decoders_by_kind.get("audio", set()) or any(
            codec_name in names for names in self._decoders_by_kind.values()
        )

    def audio_decoder_available(self, codec_name: str) -> bool:
        """Whether this build can decode that codec name.

        A codec name and a decoder name are not always the same word: ffprobe
        reports `dts` and `adpcm_g722`, while this build registers the same
        decoders as `dca` and `g722`. Asking for one name, finding nothing and
        concluding the build cannot decode it is how two working formats were
        unpublished.
        """

        decoders = self._decoders_by_kind.get("audio", set())
        if codec_name in decoders:
            return True
        for alias in AUDIO_CODEC_ALIASES.get(codec_name, ()):
            if alias in decoders:
                return True
        return False

    def encoder_available(self, codec_name: str, kind: str) -> bool:
        return codec_name in self._encoders_by_kind.get(kind, set())

    def resolve_encoder_name(self, kind: str, name: str) -> str:
        """The encoder that `-c:<kind> name` selects on this build.

        A muxer declares a codec name, and a codec name is not always an
        encoder name: the mp3 muxer declares `mp3` and this build encodes it
        with `libmp3lame`; matroska declares `vorbis` and the encoder is
        `libvorbis`; on a build with the AMR encoder, `amr_nb` is encoded by
        `libopencore_amrnb`. FFmpeg accepts the codec name and picks the first
        encoder that produces that codec, so a row that records the name it
        ran should record that encoder, not the name that was declared.
        """

        if not name:
            return name
        if self.encoder_available(name, kind):
            return name
        return self.inventory.encoder_for_codec(name, kind) or name

    def muxer_defaults(self, muxer: str) -> dict[str, str]:
        return dict(self.inventory.muxer_info.get(muxer, {}))

    def format_entry(self, name: str) -> FormatEntry | None:
        for entry in self.inventory.formats:
            if entry.name == name:
                return entry
        return None

    def encoder_candidates(self, muxer: str, intent: str, limit: int = 3) -> list[CodecChoice]:
        """Ordered encoders to try for a muxer, declared default first."""

        kind = INTENT_KINDS.get(intent, intent)
        declared = self.muxer_defaults(muxer).get(kind)
        ordered: list[str] = []
        if declared:
            ordered.append(declared)
            bridged = CODEC_TO_ENCODER.get(declared)
            if bridged:
                ordered.append(bridged)
        ordered.extend(ENCODER_PREFERENCE.get(kind, ()))
        choices: list[CodecChoice] = []
        seen: set[str] = set()
        for name in ordered:
            if name in seen:
                continue
            seen.add(name)
            if name != declared and not self.encoder_available(name, kind):
                continue
            source = "muxer-default" if name == declared else "preference"
            choices.append(CodecChoice(name, kind, source, tuple(seen)))
            if len(choices) >= limit:
                break
        return choices

    def pick_encoder(self, muxer: str, intent: str) -> CodecChoice:
        kind = INTENT_KINDS.get(intent, intent)
        defaults = self.muxer_defaults(muxer)
        declared = defaults.get(kind)
        tried: list[str] = []
        if declared:
            # The muxer's own declaration is the first thing to try, even when
            # its name is a codec name rather than an encoder name: `-c:a
            # adpcm_g726` resolves to the g726 encoder.
            tried.append(declared)
            return CodecChoice(declared, kind, "muxer-default", tuple(tried))
        for candidate in ENCODER_PREFERENCE.get(kind, ()):
            if candidate in tried:
                continue
            tried.append(candidate)
            if self.encoder_available(candidate, kind):
                return CodecChoice(candidate, kind, "preference", tuple(tried))
        return CodecChoice(None, kind, "none", tuple(tried))

    # -- serialisation ---------------------------------------------------
    def _demuxer_declared_extensions(self) -> set[str]:
        declared: set[str] = set()
        for entry in self.inventory.demuxers:
            declared |= {alias.lower() for alias in entry.aliases}
            declared |= _split_extensions(
                self.inventory.demuxer_info.get(entry.name, {}).get("extensions", "")
            )
        return declared

    def counts(self) -> dict[str, int]:
        return {
            "demuxers": len(self.inventory.demuxers),
            "muxers": len(self.inventory.muxers),
            "formats_both": len([f for f in self.inventory.formats if f.demux and f.mux]),
            "read_extensions": len(self._read_ext),
            "write_extensions": len(self._write_ext),
            "read_and_write_extensions": len(
                set(self._read_ext) & set(self._write_ext)
            ),
            "audio_decoders": len(self._decoders_by_kind.get("audio", set())),
            "audio_encoders": len(self._encoders_by_kind.get("audio", set())),
            "video_decoders": len(self._decoders_by_kind.get("video", set())),
            "video_encoders": len(self._encoders_by_kind.get("video", set())),
            "subtitle_decoders": len(self._decoders_by_kind.get("subtitle", set())),
            "subtitle_encoders": len(self._encoders_by_kind.get("subtitle", set())),
        }

    def to_dict(self) -> dict:
        return {
            "schema": "formats-engine/capability/1",
            # When this catalogue was read off the binary, which is when the
            # numbers in it were taken: provenance, not the moment the file was
            # written.
            "recorded_at": self.generated_at,
            "build": self.binaries.as_dict(),
            "counts": self.counts(),
            "formats": [
                {
                    "name": entry.name,
                    "aliases": list(entry.aliases),
                    "demux": entry.demux,
                    "mux": entry.mux,
                    "device": entry.device,
                    "description": entry.description,
                    "defaults": self.muxer_defaults(entry.name) if entry.mux else {},
                }
                for entry in self.inventory.formats
            ],
            "extensions": {
                "read": {k: sorted(v) for k, v in sorted(self._read_ext.items())},
                "write": {k: sorted(v) for k, v in sorted(self._write_ext.items())},
            },
            "extension_sources": {
                "demuxer_declared": sorted(self._demuxer_declared_extensions()),
                "muxer_declared_only": sorted(
                    set(self._read_ext) - self._demuxer_declared_extensions()
                ),
            },
            "demuxer_extensions": {
                name: info.get("extensions", "")
                for name, info in sorted(self.inventory.demuxer_info.items())
                if info.get("extensions")
            },
            "codecs": {
                kind: sorted(names)
                for kind, names in sorted(self._decoders_by_kind.items())
            }
            | {
                # The build's own order, not alphabetical: when several
                # encoders produce one codec, `-c:v <codec>` picks the first
                # one the build registered, and that is the order this lists.
                f"encoder_{kind}": [
                    entry.name for entry in self.inventory.encoders
                    if entry.kind == kind
                ]
                for kind in sorted(self._encoders_by_kind)
            }
            | {
                "experimental_encoders": sorted(
                    entry.name for entry in self.inventory.encoders if entry.experimental
                ),
            }
            | {
                "encoder_codecs": {
                    entry.name: entry.codec_name for entry in self.inventory.encoders
                },
            },
        }


def _norm(extension: str) -> str:
    return extension.lower().lstrip(".")


def _split_extensions(value: str) -> set[str]:
    return {
        part.strip().lower().lstrip(".")
        for part in value.split(",")
        if part.strip().lstrip(".")
    }


def build_catalog(binaries: Binaries, with_help: bool = True) -> Catalog:
    inventory = read_inventory(binaries, with_help=with_help)
    return Catalog(binaries=binaries, inventory=inventory)


def catalog_from_dict(payload: dict, binaries: Binaries) -> Catalog:
    """Rebuild a Catalog from a saved capability.json (no ffmpeg calls)."""

    from .inventory import CodecEntry, FormatEntry

    formats = tuple(
        FormatEntry(
            names=(item["name"], *item.get("aliases", [])),
            demux=item["demux"],
            mux=item["mux"],
            device=item.get("device", False),
            description=item.get("description", ""),
        )
        for item in payload["formats"]
    )
    decoders: list[CodecEntry] = []
    encoders: list[CodecEntry] = []
    experimental = set(payload.get("codecs", {}).get("experimental_encoders", []))
    encoder_codecs = payload.get("codecs", {}).get("encoder_codecs", {})
    for key, names in payload.get("codecs", {}).items():
        if key in ("experimental_encoders", "encoder_codecs"):
            continue
        target = encoders if key.startswith("encoder_") else decoders
        kind = key.split("_", 1)[1] if key.startswith("encoder_") else key
        for name in names:
            target.append(
                CodecEntry(
                    name=name,
                    kind=kind,
                    experimental=name in experimental,
                    description="",
                    codec=encoder_codecs.get(name, "") if target is encoders else "",
                )
            )
    defaults = {
        item["name"]: item.get("defaults", {})
        for item in payload["formats"]
        if item.get("defaults")
    }
    demuxer_defaults = {
        name: {"extensions": value}
        for name, value in payload.get("demuxer_extensions", {}).items()
    }
    inventory = Inventory(
        formats=formats,
        decoders=tuple(decoders),
        encoders=tuple(encoders),
        muxer_info=defaults,
        demuxer_info=demuxer_defaults,
    )
    return Catalog(
        binaries=binaries,
        inventory=inventory,
        generated_at=payload.get("recorded_at", ""),
    )
