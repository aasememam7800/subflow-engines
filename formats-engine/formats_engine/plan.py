"""Plan a conversion the engine can back with measured support."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

from .catalog import Catalog
from .probe import MediaInfo

MUXER_PREFERENCE: dict[str, tuple[str, ...]] = {
    "audio": (
        "ipod", "mp3", "wav", "flac", "ogg", "opus", "matroska", "mov", "mp4",
        "asf", "aiff", "caf", "ac3", "adts", "mpegts",
    ),
    "video": (
        "mp4", "mov", "matroska", "webm", "avi", "mpegts", "flv", "m4v", "3gp",
        "ogv", "wmv", "nut", "gif", "yuv4mpegpipe",
    ),
    "subtitle": ("srt", "ass", "webvtt", "microdvd", "subviewer", "ttml"),
}

STREAM_CONTAINERS = {"mpegts", "mpegtsraw", "rtp", "rtp_mpegts", "mpeg", "dvd"}


@dataclass(frozen=True)
class Plan:
    ok: bool
    intent: str
    input_path: str
    target_path: str
    muxer: str | None = None
    video_codec: str | None = None
    audio_codec: str | None = None
    subtitle_codec: str | None = None
    argv: tuple[str, ...] = ()
    refusal: str | None = None
    detail: str = ""
    warnings: tuple[str, ...] = ()

    def as_dict(self) -> dict:
        return {
            "ok": self.ok,
            "intent": self.intent,
            "input": self.input_path,
            "target": self.target_path,
            "muxer": self.muxer,
            "codecs": {
                "video": self.video_codec,
                "audio": self.audio_codec,
                "subtitle": self.subtitle_codec,
            },
            "argv": list(self.argv),
            "refusal": self.refusal,
            "detail": self.detail,
            "warnings": list(self.warnings),
        }


def audit_index(results) -> dict[tuple[str, str], dict]:
    """Index audit rows by container and intent.

    A row counts as passing only when its status is `verified`; a row that was
    written but could not be read back does not pass.
    """

    index: dict[tuple[str, str], dict] = {}
    for item in results:
        payload = dict(item if isinstance(item, dict) else item.as_dict())
        payload["ok"] = payload.get("status") == "verified"
        index[(payload["muxer"], payload["intent"])] = payload
    return index


def choose_muxer(catalog: Catalog, extension: str, intent: str) -> str | None:
    candidates = catalog.muxers_for(extension)
    if not candidates:
        return None
    kind = "audio" if intent == "audio" else intent
    preferred = MUXER_PREFERENCE.get(intent, ())

    def score(name: str) -> tuple[int, int, int]:
        defaults = catalog.muxer_defaults(name)
        has_kind = 1 if defaults.get(kind) else 0
        in_pref = len(preferred) - preferred.index(name) if name in preferred else 0
        return (has_kind, in_pref, -len(name))

    return sorted(candidates, key=score, reverse=True)[0]


def plan_transcode(
    catalog: Catalog,
    input_path: str,
    target_path: str,
    intent: str = "audio",
    info: MediaInfo | None = None,
    audit: dict[tuple[str, str], dict] | None = None,
    strict: bool = True,
) -> Plan:
    """Return a plan, or a refusal with the reason this build cannot do it."""

    if intent not in ("audio", "video", "subtitle"):
        raise ValueError(f"unknown intent {intent!r}")
    target_extension = os.path.splitext(target_path)[1].lstrip(".").lower()
    if not target_extension:
        return Plan(False, intent, input_path, target_path, refusal="target_without_extension",
                    detail="the target path has no extension, so no container is named")

    if os.path.abspath(input_path) == os.path.abspath(target_path):
        return Plan(False, intent, input_path, target_path, refusal="same_path",
                    detail="input and target are the same file")

    muxer = choose_muxer(catalog, target_extension, intent)
    if not muxer:
        return Plan(
            False, intent, input_path, target_path, refusal="unknown_target",
            detail=f"this build has no muxer for .{target_extension}",
        )

    choice = catalog.pick_encoder(muxer, intent)
    if not choice.name:
        return Plan(
            False, intent, input_path, target_path, muxer=muxer, refusal="no_encoder",
            detail=(
                f"muxer {muxer} has no usable {choice.kind} encoder in this build; "
                f"tried: {', '.join(choice.candidates_tried)}"
            ),
        )

    warnings: list[str] = []
    if strict and audit is not None:
        measured = audit.get((muxer, intent))
        if measured and not measured.get("ok"):
            return Plan(
                False, intent, input_path, target_path, muxer=muxer,
                refusal="audit_failed",
                detail=(
                    f"measured audit says {muxer} cannot take a {intent}-only stream: "
                    f"{measured.get('detail', '')[:200]}"
                ),
            )
        if measured is None:
            warnings.append(f"no measured audit for {muxer}/{intent}; support is inferred")

    if info is not None:
        if info.status == "unreadable" or info.status == "empty_file":
            return Plan(False, intent, input_path, target_path, muxer=muxer,
                        refusal="input_unreadable", detail=info.detail or info.reason)
        if intent == "audio" and not info.has_audio:
            return Plan(False, intent, input_path, target_path, muxer=muxer,
                        refusal="input_no_audio",
                        detail="the input has no audio stream to extract")
        if intent == "video" and not any(s.kind == "video" for s in info.streams):
            return Plan(False, intent, input_path, target_path, muxer=muxer,
                        refusal="input_no_video",
                        detail="the input has no video stream")

    if muxer in STREAM_CONTAINERS:
        warnings.append(f"{muxer} is a stream container; the output is not seekable")

    encoder = catalog.inventory.encoders
    experimental = {entry.name for entry in encoder if entry.experimental}

    argv: list[str] = [
        catalog.binaries.ffmpeg, "-hide_banner", "-nostdin", "-y", "-i", input_path,
    ]
    if intent == "audio":
        argv += ["-map", "0:a:0", "-vn", "-sn", "-dn", "-c:a", choice.name]
        if choice.name in experimental:
            argv += ["-strict", "-2"]
            warnings.append(f"{choice.name} is experimental in this build")
        argv += ["-f", muxer, target_path]
        audio_codec = choice.name
        video_codec = None
        subtitle_codec = None
    elif intent == "video":
        video_choice = choice
        audio_choice = catalog.pick_encoder(muxer, "audio")
        argv += ["-map", "0:v:0", "-map", "0:a:0?", "-c:v", video_choice.name]
        if video_choice.name in experimental:
            argv += ["-strict", "-2"]
            warnings.append(f"{video_choice.name} is experimental in this build")
        if audio_choice.name:
            argv += ["-c:a", audio_choice.name]
        else:
            argv += ["-an"]
            warnings.append("no audio encoder for this container; the output is silent")
        if muxer in ("mp4", "mov", "ipod", "3gp", "m4v"):
            argv += ["-movflags", "+faststart"]
        argv += ["-f", muxer, target_path]
        video_codec = video_choice.name
        audio_codec = audio_choice.name
        subtitle_codec = None
    else:
        argv += ["-map", "0:s:0", "-c:s", choice.name, "-f", muxer, target_path]
        video_codec = None
        audio_codec = None
        subtitle_codec = choice.name

    return Plan(
        True, intent, input_path, target_path, muxer=muxer,
        video_codec=video_codec, audio_codec=audio_codec,
        subtitle_codec=subtitle_codec, argv=tuple(argv),
        detail=f"{muxer} with {choice.kind} codec {choice.name} ({choice.source})",
        warnings=tuple(warnings),
    )
