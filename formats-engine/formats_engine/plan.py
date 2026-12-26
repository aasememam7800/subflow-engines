"""Plan a conversion, using the measured audit rather than a fresh guess.

A plan is built from the audit row for that (container, kind) pair: the codec
and the parameters are the ones this build actually accepted when the engine
wrote that container and read it back. When there is no such row the plan
refuses, because a conversion nobody measured is exactly the claim this piece
exists to avoid.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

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
    measured: bool = False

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
            "measured": self.measured,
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


def choose_muxer(
    catalog: Catalog,
    extension: str,
    intent: str,
    audit: dict[tuple[str, str], dict] | None = None,
) -> str | None:
    candidates = catalog.muxers_for(extension)
    if not candidates:
        return None
    preferred = MUXER_PREFERENCE.get(intent, ())

    def score(name: str) -> tuple[int, int, int, int]:
        row = (audit or {}).get((name, intent))
        measured_ok = 1 if row and row.get("status") == "verified" else 0
        has_kind = 1 if catalog.muxer_defaults(name).get(intent) else 0
        in_pref = len(preferred) - preferred.index(name) if name in preferred else 0
        return (measured_ok, has_kind, in_pref, -len(name))

    return sorted(candidates, key=score, reverse=True)[0]


IMAGE_MUXERS = {"image2", "webp", "avif", "ico", "apng", "mjpeg"}


def _argv_from_row(
    catalog: Catalog, row: dict, input_path: str, target_path: str
) -> tuple[tuple[str, ...], str | None, str | None, str | None]:
    params = row.get("params") or {}
    codecs = row.get("codecs") or {}
    argv: list[str] = [
        catalog.binaries.ffmpeg, "-hide_banner", "-nostdin", "-y", "-i", input_path,
    ]
    video_codec = params.get("video_codec") or codecs.get("video")
    audio_codec = params.get("audio_codec") or codecs.get("audio")
    subtitle_codec = params.get("subtitle_codec") or codecs.get("subtitle")
    video_opts = list(params.get("video_opts") or ())
    audio_opts = list(params.get("audio_opts") or ())

    if subtitle_codec:
        if video_codec:
            argv += ["-map", "0:v:0", "-map", "0:s:0"]
            argv += ["-c:v", video_codec, *video_opts, "-c:s", subtitle_codec]
        else:
            argv += ["-map", "0:s:0", "-c:s", subtitle_codec]
    elif video_codec:
        argv += ["-map", "0:v:0"]
        if audio_codec:
            argv += ["-map", "0:a:0?"]
        argv += ["-c:v", video_codec, *video_opts]
        if audio_codec:
            argv += ["-c:a", audio_codec, *audio_opts]
        else:
            argv += ["-an"]
    else:
        argv += ["-map", "0:a:0"]
        if not video_codec:
            argv += ["-vn", "-sn", "-dn"]
        argv += ["-c:a", audio_codec, *audio_opts]
    if row["muxer"] in IMAGE_MUXERS:
        # An image muxer writes one frame to one file; without this it asks
        # for a numbered pattern and writes nothing at the path it was given.
        argv += ["-frames:v", "1"]
        if row["muxer"] == "image2":
            argv += ["-update", "1"]
    argv += ["-strict", "-2", "-f", row["muxer"], target_path]
    return tuple(argv), video_codec, audio_codec, subtitle_codec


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
        return Plan(False, intent, input_path, target_path,
                    refusal="target_without_extension",
                    detail="the target path has no extension, so no container is named")

    if os.path.abspath(input_path) == os.path.abspath(target_path):
        return Plan(False, intent, input_path, target_path, refusal="same_path",
                    detail="input and target are the same file")

    muxer = choose_muxer(catalog, target_extension, intent, audit if strict else None)
    if not muxer:
        return Plan(
            False, intent, input_path, target_path, refusal="unknown_target",
            detail=f"this build has no muxer for .{target_extension}",
        )

    # An input problem is answered first: it is more specific than a
    # measurement gap, and it is what the person can act on.
    row = (audit or {}).get((muxer, intent))
    needs_video = bool((row or {}).get("params", {}).get("video_codec"))
    if info is not None:
        if info.status in ("unreadable", "empty_file"):
            return Plan(False, intent, input_path, target_path, muxer=muxer,
                        refusal="input_unreadable", detail=info.detail or info.reason)
        if intent == "audio" and not info.has_audio:
            return Plan(False, intent, input_path, target_path, muxer=muxer,
                        refusal="input_no_audio",
                        detail="the input has no audio stream to extract")
        if intent == "video" and not any(s.kind == "video" for s in info.streams):
            return Plan(False, intent, input_path, target_path, muxer=muxer,
                        refusal="input_no_video", detail="the input has no video stream")
        if needs_video and intent in ("audio", "subtitle") and not any(
            s.kind == "video" for s in info.streams
        ):
            return Plan(
                False, intent, input_path, target_path, muxer=muxer,
                refusal="container_needs_video",
                detail=(
                    f"the measured {muxer} row for a {intent} stream includes a "
                    "video stream, and this input has none"
                ),
            )
        if intent == "subtitle" and not any(s.kind == "subtitle" for s in info.streams):
            return Plan(False, intent, input_path, target_path, muxer=muxer,
                        refusal="input_no_subtitle",
                        detail="the input has no subtitle stream")


    warnings: list[str] = []
    measured = False

    if strict:
        if audit is None:
            return Plan(
                False, intent, input_path, target_path, muxer=muxer,
                refusal="no_measurement",
                detail="no audit was supplied; run `audit` first, then plan from its rows",
            )
        if row is None:
            return Plan(
                False, intent, input_path, target_path, muxer=muxer,
                refusal="no_measurement",
                detail=(
                    f"the audit never measured {muxer} for a {intent} stream; "
                    "this build has no evidence that the conversion works"
                ),
            )
        if row.get("status") != "verified":
            return Plan(
                False, intent, input_path, target_path, muxer=muxer,
                refusal="audit_failed",
                detail=(
                    f"the audit measured {muxer}/{intent} as {row.get('status')}: "
                    f"{(row.get('detail') or '')[:200]}"
                ),
            )

    if row and row.get("status") == "verified":
        argv, video_codec, audio_codec, subtitle_codec = _argv_from_row(
            catalog, row, input_path, target_path
        )
        measured = True
        detail = (
            f"{muxer} with "
            + ", ".join(
                f"{kind} {codec}" for kind, codec in
                (("video", video_codec), ("audio", audio_codec), ("subtitle", subtitle_codec))
                if codec
            )
            + " (measured)"
        )
    else:
        choice = catalog.pick_encoder(muxer, intent)
        if not choice.name:
            return Plan(
                False, intent, input_path, target_path, muxer=muxer, refusal="no_encoder",
                detail=(
                    f"muxer {muxer} has no usable {choice.kind} encoder in this build; "
                    f"tried: {', '.join(choice.candidates_tried)}"
                ),
            )
        argv = (
            catalog.binaries.ffmpeg, "-hide_banner", "-nostdin", "-y", "-i", input_path,
            "-map", "0:a:0", "-vn", "-sn", "-dn", "-c:a", choice.name,
            "-f", muxer, target_path,
        )
        video_codec = audio_codec = subtitle_codec = None
        if intent == "audio":
            audio_codec = choice.name
        elif intent == "video":
            video_codec = choice.name
        else:
            subtitle_codec = choice.name
        warnings.append(
            "unmeasured: no audit row for this container and kind, so this command "
            "is a guess rather than a measured conversion"
        )
        detail = f"{muxer} with {choice.kind} codec {choice.name} (unmeasured)"

    if muxer in STREAM_CONTAINERS:
        warnings.append(f"{muxer} is a stream container; the output is not seekable")

    return Plan(
        True, intent, input_path, target_path, muxer=muxer,
        video_codec=video_codec, audio_codec=audio_codec,
        subtitle_codec=subtitle_codec, argv=argv, detail=detail,
        warnings=tuple(warnings), measured=measured,
    )
