"""The one call the application uses.

This module is the boundary between the engine and whatever program uses it.
The program calls `Engine.load(...)` once and `engine.decide(...)` for every
file it is given. Nothing else in this package is part of that boundary, so
the internals can change without the program noticing.

The contract is the shape of the dictionary `decide` returns, described in
docs/API.md and marked with `schema`. Fields may be added; a field is never
renamed or removed without a new schema string.
"""

from __future__ import annotations

import json
import os
from typing import Any

from .catalog import Catalog, catalog_from_dict
from .ffmpeg import Binaries, locate
from .plan import audit_index, plan_transcode
from .probe import probe_file

DECISION_SCHEMA = "formats-engine/decision/1"

SUBSCRIBE_EXTENSIONS = {"srt", "ass", "ssa", "vtt", "webvtt", "ttml", "dfxp",
                        "sub", "sbv", "lrc", "scc", "mcc", "jacosub", "microdvd"}


class EngineUnavailable(RuntimeError):
    """The engine has no measured table to work from."""


class Engine:
    """A loaded capability table plus its audit. Load once, call many times."""

    def __init__(self, catalog: Catalog, audit: dict[tuple[str, str], dict] | None,
                 audit_generated_at: str = "") -> None:
        self.catalog = catalog
        self.audit = audit
        self.audit_generated_at = audit_generated_at

    @classmethod
    def load(
        cls,
        capability_path: str = "data/capability.json",
        audit_path: str = "data/audit.json",
        ffmpeg: str | None = None,
        ffprobe: str | None = None,
    ) -> "Engine":
        """Load the measured table and its audit from disk.

        Both files are produced by `catalog` and `audit`. If either is missing
        the engine still loads, and every decision then refuses with
        `no_measurement` rather than guessing.
        """

        binaries = locate(ffmpeg, ffprobe)
        if not os.path.exists(capability_path):
            raise EngineUnavailable(
                f"no capability table at {capability_path}; run "
                "`python3 -m formats_engine.cli catalog` first"
            )
        with open(capability_path, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
        catalog = catalog_from_dict(payload, binaries)
        audit = None
        generated = ""
        if os.path.exists(audit_path):
            with open(audit_path, "r", encoding="utf-8") as handle:
                audit_payload = json.load(handle)
            audit = audit_index(audit_payload.get("results", []))
            generated = audit_payload.get("generated_at", "")
        return cls(catalog, audit, generated)

    def decide(
        self,
        input_path: str,
        target_path: str | None = None,
        intent: str | None = None,
        deep: bool = False,
    ) -> dict[str, Any]:
        """Answer: can this file be taken, and can it be written to that target?

        - Without `target_path`, the question is only whether the input can be
          read and used.
        - With `target_path`, the answer includes the exact command to run, or
          the reason the engine refuses.
        - `intent` is `audio`, `video` or `subtitle`; when it is omitted it is
          inferred from the target extension, and defaults to `audio`.

        This call does not raise for a bad file or an impossible target: it
        returns `ok: false` with a reason code. It raises only for a
        programming error, such as an unknown intent.
        """

        if intent is not None and intent not in ("audio", "video", "subtitle"):
            raise ValueError(f"unknown intent {intent!r}")

        info = probe_file(input_path, self.catalog.binaries, self.catalog, deep=deep)
        if intent is None:
            intent = _infer_intent(target_path, info, self.catalog, self.audit)
        decision: dict[str, Any] = {
            "schema": DECISION_SCHEMA,
            "ok": False,
            "intent": intent,
            "input": _input_block(info),
            "target": _target_block(target_path, self.catalog),
            "command": None,
            "codecs": {"video": None, "audio": None, "subtitle": None},
            "refusal": None,
            "detail": "",
            "warnings": [],
            "measured": False,
            "engine": {
                "build": self.catalog.binaries.version,
                "capability_generated_at": self.catalog.generated_at,
                "audit_generated_at": self.audit_generated_at,
            },
        }

        if info.status in ("unreadable", "empty_file", "damaged"):
            decision["refusal"] = info.reason
            decision["detail"] = info.detail
            return decision

        if target_path is None:
            decision["ok"] = True
            decision["detail"] = "the input can be read"
            return decision

        plan = plan_transcode(
            self.catalog, input_path, target_path, intent=intent,
            info=info, audit=self.audit,
        )
        decision.update(
            {
                "ok": plan.ok,
                "command": list(plan.argv) if plan.ok else None,
                "codecs": {
                    "video": plan.video_codec,
                    "audio": plan.audio_codec,
                    "subtitle": plan.subtitle_codec,
                },
                "refusal": plan.refusal,
                "detail": plan.detail,
                "warnings": list(plan.warnings),
                "measured": plan.measured,
            }
        )
        return decision


def _infer_intent(target_path: str | None, info, catalog: Catalog,
                  audit: dict[tuple[str, str], dict] | None) -> str:
    """Guess the intent only when it cannot silently throw work away.

    A video input going into a container that takes video is a video job, not
    an audio job: defaulting to audio would drop the picture and still report
    success.
    """

    if not target_path:
        return "audio"
    extension = os.path.splitext(target_path)[1].lstrip(".").lower()
    if extension in SUBSCRIBE_EXTENSIONS:
        return "subtitle"
    containers = catalog.muxers_for(extension)
    # Only a container the audit proved can take video counts as a video
    # target: an audio container may declare a cover-art video codec.
    takes_video = any(
        (audit or {}).get((name, "video"), {}).get("status") == "verified"
        for name in containers
    )
    has_video = any(stream.kind == "video" for stream in info.streams)
    has_audio = any(stream.kind == "audio" for stream in info.streams)
    has_subtitle = any(stream.kind == "subtitle" for stream in info.streams)
    if has_video and takes_video:
        return "video"
    if has_subtitle and not has_audio and not has_video:
        return "subtitle"
    return "audio"


def _input_block(info) -> dict[str, Any]:
    audio = info.audio_stream
    video = next((stream for stream in info.streams if stream.kind == "video"), None)
    subtitle = next((stream for stream in info.streams if stream.kind == "subtitle"), None)
    return {
        "path": info.path,
        "usable": info.status not in ("unreadable", "empty_file", "damaged"),
        "status": info.status,
        "reason": info.reason,
        "container": list(info.container),
        "duration": info.duration,
        "decoded_duration": info.decoded_duration,
        "size_bytes": info.size_bytes,
        "detail": info.detail,
        "streams": {
            "audio": None if audio is None else {
                "codec": audio.codec_name,
                "channels": audio.channels,
                "sample_rate": audio.sample_rate,
                "language": audio.language,
            },
            "video": None if video is None else {
                "codec": video.codec_name,
                "width": video.width,
                "height": video.height,
            },
            "subtitle": None if subtitle is None else {
                "codec": subtitle.codec_name,
                "language": subtitle.language,
            },
        },
    }


def _target_block(target_path: str | None, catalog: Catalog) -> dict[str, Any]:
    if not target_path:
        return {"path": None, "extension": None, "containers": []}
    extension = os.path.splitext(target_path)[1].lstrip(".").lower()
    return {
        "path": target_path,
        "extension": extension,
        "containers": catalog.muxers_for(extension),
    }


def decide(
    input_path: str,
    target_path: str | None = None,
    intent: str | None = None,
    deep: bool = False,
    engine: Engine | None = None,
) -> dict[str, Any]:
    """Convenience wrapper: load the default table once and decide."""

    return (engine or Engine.load()).decide(
        input_path, target_path, intent=intent, deep=deep
    )
