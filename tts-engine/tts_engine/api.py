"""The one call the application makes.

Everything else in this package is internal and may change. `DubRequest`,
`DubResult`, `LanguageOutput` and `dub()` are the contract: the app builds a
request, calls dub(), and reads paths out of the result. No other import is
needed, and no engine detail leaks across this boundary.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Union

from .dub import (PROGRESS_STAGES, STAGE_DONE, STAGE_VERIFYING, DubOptions,
                  RunCancelled, dub_targets)
from .providers import get_provider
from .sync import SyncOptions
from .targets import Target
from .verify import verify_dir

API_VERSION = 1


@dataclass
class DubRequest:
    """What to dub, into which languages, and where to put it."""
    subtitles: str
    out_dir: str
    languages: Sequence[Union[Target, str]]
    provider: str = "edge"
    fmt: str = "mp3"
    max_speed: float = 1.6
    min_gap_ms: int = 40
    overflow_policy: str = "report"
    max_shift_ms: int = 1500
    total_ms: Optional[int] = None
    max_parallel: int = 4
    strip_markup: bool = True
    keep_clips: bool = True
    verify: bool = True
    allow_script_mismatch: bool = False
    encoding: str = ""
    progress: Optional[Callable[[dict], None]] = None
    job_id: str = ""
    max_cues: int = 20000
    max_input_bytes: int = 8 * 1024 * 1024


@dataclass
class LanguageOutput:
    language: str
    voice: str
    audio: str
    subtitles: str
    words: str
    report: str
    ok: bool
    reasons: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


@dataclass
class DubResult:
    outputs: Dict[str, LanguageOutput]
    ok: bool
    api_version: int = API_VERSION
    cancelled: bool = False
    reason: str = ""


def _targets(languages) -> List[Target]:
    out = []
    for item in languages:
        if isinstance(item, Target):
            out.append(item)
        else:
            out.append(Target(str(item)))
    if not out:
        raise ValueError("at least one language is required")
    return out


def _options(request: DubRequest, provider_name: str) -> DubOptions:
    return DubOptions(
        voice="",
        out_dir=request.out_dir,
        provider=provider_name,
        fmt=request.fmt,
        max_parallel=request.max_parallel,
        strip_markup=request.strip_markup,
        total_ms=request.total_ms,
        keep_clips=request.keep_clips,
        allow_script_mismatch=request.allow_script_mismatch,
        encoding=request.encoding,
        job_id=request.job_id,
        max_cues=request.max_cues,
        max_input_bytes=request.max_input_bytes,
        sync=SyncOptions(max_speed=request.max_speed, min_gap_ms=request.min_gap_ms,
                         overflow_policy=request.overflow_policy,
                         max_shift_ms=request.max_shift_ms),
    )


def _emit(progress, job_id: str, stage: str, done: int = 0, total: int = 1,
          detail: str = "") -> None:
    """One progress event, in the same shape the engine's own runs emit."""
    if stage not in PROGRESS_STAGES:
        raise ValueError(f"unknown progress stage {stage!r}: PROGRESS_STAGES names "
                         f"{', '.join(PROGRESS_STAGES)}")
    if progress is None:
        return
    total = max(1, int(total))
    progress({"job_id": job_id, "stage": stage, "done": int(done), "total": total,
              "fraction": round(min(1.0, max(0.0, done / float(total))), 4),
              "detail": detail})


async def dub_async(request: DubRequest, provider=None, cancel=None) -> DubResult:
    provider = provider or get_provider(request.provider)
    targets = _targets(request.languages)
    try:
        reports = await dub_targets(request.subtitles, targets, _options(request, provider.name),
                                    provider, cancel=cancel, progress=request.progress)
    except RunCancelled as exc:
        # The app gets an outcome it can show: the languages that finished, and
        # ok false, because a cancelled run is never a verified result.
        partial = {label: _language_output(report, request.verify)
                   for label, report in (exc.partial or {}).items()}
        return DubResult(outputs=partial, ok=False, cancelled=True, reason=str(exc))
    outputs = {}
    for position, (language, report) in enumerate(reports.items()):
        _emit(request.progress, request.job_id or "job", STAGE_VERIFYING, position,
              len(reports), language)
        outputs[language] = _language_output(report, request.verify)
    _emit(request.progress, request.job_id or "job", STAGE_DONE, len(reports), len(reports),
          f"{len(outputs)} language(s)")
    return DubResult(outputs=outputs, ok=all(o.ok for o in outputs.values()))


def _language_output(report: dict, verify: bool) -> LanguageOutput:
    checks = verify_dir(report["out_dir"]) if verify else {"ok": True, "reasons": []}
    language = report.get("language", "")
    return LanguageOutput(
        language=language,
        voice=report["voice"],
        audio=report["files"].get("mp3") or report["files"]["wav"],
        subtitles=report["files"]["srt"],
        words=report["files"]["words_vtt"],
        report=report["files"]["report_json"],
        ok=bool(checks["ok"]) and report["totals"]["failed"] == 0,
        reasons=list(checks.get("reasons", [])),
        warnings=list(report["warnings"]),
    )


def dub(request: DubRequest, provider=None, cancel=None) -> DubResult:
    """Synchronous entry point. Inside an event loop, use dub_async."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(dub_async(request, provider, cancel=cancel))
    raise RuntimeError("a loop is already running; await dub_async() instead")
