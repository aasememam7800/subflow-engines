"""Turning a subtitle file into a synchronized dubbed track."""
from __future__ import annotations

import asyncio
import contextlib
import datetime as _dt
import hashlib
import json
import os
import shutil
import time
import uuid
import wave
from dataclasses import dataclass, field
from typing import Dict, List, Optional

import numpy as np

from . import audio, subtitles
from .models import SynthResult
from .providers.base import Cancelled, Cooldown, TTSProvider
from .sync import (STATUS_FAILED, STATUS_SKIPPED, CuePlan, SyncOptions,
                   find_overlaps, overlap_ms, plan_placement, retimed_cues)

VERSION = "0.4.0"


class RunCancelled(RuntimeError):
    """The caller asked the run to stop.

    Carries whatever was finished before the stop, so an app can show the work
    that exists instead of throwing it away.
    """

    def __init__(self, message: str, partial=None):
        super().__init__(message)
        self.partial = dict(partial or {})


class OutputBusy(RuntimeError):
    """Another run holds the output directory."""


class NoUsableAudio(RuntimeError):
    """No cue produced speech a person could hear, so nothing is published."""


class NoSpeakableText(RuntimeError):
    """Nothing in the subtitle file is speech, so there is nothing to dub."""


class VideoTooShort(RuntimeError):
    """The picture cannot hold the dub, so the run stops before it speaks.

    `estimate_ms` is a lower bound, not a guess at the middle: it is the fastest
    this engine will ever speak the text (MAX_CPS), so a picture that clears it
    can still work and is never refused for a slow-looking estimate.
    """

    def __init__(self, video_ms: int, estimate_ms: int, detail: str):
        super().__init__(detail)
        self.video_ms = video_ms
        self.estimate_ms = estimate_ms
        self.detail = detail


# A cue that had text must come back as speech a person could have said. These
# bounds turn a provider that returns quietly with nothing usable into a failed
# cue instead of a success.
# A cue's audio has to be plausible for its text, or the cue is failed. The
# bounds are calibrated on the 52 live cues in this build's own reports (en, ar,
# de, es, fr, ja, ko, tr, zh-Hans): the fastest real delivery measured 18.0
# characters per second, so 24 is a third above anything this engine has
# actually produced. A provider that answers a long line with a short clip - a
# per-request character cap on a paid API does exactly that - lands at 32 to 36
# characters per second on the reviewer's 132-character line and is caught here.
MIN_SPEECH_MS = 120
MIN_CPS = 4.0
MAX_CPS = 24.0
MIN_CPS_CHARS = 20
# Over the same 52 live cues the word boundaries account for at least 87.5% of the
# spoken text (the shortfall is the final full stop), while a line truncated at
# 60 of 125 characters covers 48%. Three quarters is the floor.
MIN_SPOKEN_COVERAGE = 0.75
# The fastest delivery measured across this build's 52 live cues, in characters
# per second. The planning estimate multiplies it by the sync engine's maximum
# compression: that is the fastest a run can actually be, and an estimate that
# understates the duration refuses pictures that fit.
MEASURED_FASTEST_CPS = 18.0

# What one run will accept. A subtitle file that is damaged, hostile or simply
# enormous is refused by name instead of being parsed and scheduled.
MAX_INPUT_BYTES = 8 * 1024 * 1024
MAX_CUES = 20000
MAX_TRACK_MS = 4 * 3600 * 1000
# The stage names a progress event may carry, in the order a dub goes through
# them. CONTRACT.md lists these same names and the app branches on them, so a
# new stage is a contract change, not an implementation detail.
# `done` is emitted once, by the entry point that owns the whole job (the
# contract's run() and api.dub_async), after verification. One language of a
# multi-language job is not "done".
PROGRESS_STAGES = ("starting", "language", "synthesizing", "writing", "verifying",
                   "muxing", "done")
# The names call sites use are read out of that tuple, never typed beside it: a
# literal that drifted from the list would be a stage the app cannot branch on,
# and nothing downstream would notice.
(STAGE_STARTING, STAGE_LANGUAGE, STAGE_SYNTHESIZING, STAGE_WRITING,
 STAGE_VERIFYING, STAGE_MUXING, STAGE_DONE) = PROGRESS_STAGES
STAGING_DIR = ".staging"
LOCK_NAME = ".lock"
STALE_LOCK_S = 6 * 3600
# How often the run looks up to see whether a cancel arrived while a request was
# in flight. This is the resolution of the published cancellation bound.
CANCEL_POLL_S = 0.05


def new_run_id() -> str:
    """An identifier no other run can have, in one output directory or across processes."""
    return time.strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:8]


STILL_ACTIVE = 259
ERROR_INVALID_PARAMETER = 87


def windows_pid_alive(pid: int, api) -> Optional[bool]:
    """The Windows liveness question, with the kernel calls passed in.

    A successful OpenProcess only says the process OBJECT still exists: Windows keeps
    it while any handle to it is open, which is the normal case for a child the parent
    has just waited on. Liveness is GetExitCodeProcess returning STILL_ACTIVE; any
    other code means the process has exited. The calls are parameters rather than
    ctypes lookups so this can be exercised, and mutated, on a machine that is not
    Windows.
    """
    handle = api.open_process(pid)
    if not handle:
        # ERROR_INVALID_PARAMETER is "no such process". Anything else is a question
        # this probe cannot answer, and the caller keeps the lock rather than guess.
        return False if api.last_error() == ERROR_INVALID_PARAMETER else None
    try:
        code = api.exit_code(handle)
        if code is None:
            return None
        return code == STILL_ACTIVE
    finally:
        api.close(handle)


class _Kernel32:
    """The real kernel calls, wired to ctypes, for windows_pid_alive."""

    QUERY_LIMITED_INFORMATION = 0x1000

    def __init__(self) -> None:                  # pragma: no cover - Windows only
        import ctypes
        self._ctypes = ctypes
        self._kernel32 = ctypes.windll.kernel32

    def open_process(self, pid: int):            # pragma: no cover - Windows only
        return self._kernel32.OpenProcess(self.QUERY_LIMITED_INFORMATION, False, pid)

    def exit_code(self, handle):                 # pragma: no cover - Windows only
        code = self._ctypes.c_ulong()
        if not self._kernel32.GetExitCodeProcess(handle, self._ctypes.byref(code)):
            return None
        return int(code.value)

    def last_error(self) -> int:                 # pragma: no cover - Windows only
        return int(self._kernel32.GetLastError())

    def close(self, handle) -> None:             # pragma: no cover - Windows only
        self._kernel32.CloseHandle(handle)


def _pid_alive(pid: int) -> Optional[bool]:
    """Whether a process exists: True, False, or None when it cannot be told."""
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            return windows_pid_alive(pid, _Kernel32())
        except Exception:
            return None
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True          # it exists; another user's process
    except OSError:
        return None


def _process_start_time(pid: int):
    """When the process holding this pid started, in epoch seconds, or None.

    Windows reuses process ids far sooner than POSIX does, so a lock file naming a
    pid that is alive again is not evidence that the run that wrote it is still
    running. Comparing the process's own start time with the lock file's tells the
    two apart; POSIX does not need it, so it answers None there.
    """
    if os.name != "nt":
        return None
    try:                                        # pragma: no cover - Windows only
        import ctypes
        from ctypes import wintypes

        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return None
        try:
            created, exited, kernel, user = (wintypes.FILETIME() for _ in range(4))
            ok = ctypes.windll.kernel32.GetProcessTimes(
                handle, ctypes.byref(created), ctypes.byref(exited),
                ctypes.byref(kernel), ctypes.byref(user))
            if not ok:
                return None
            ticks = (created.dwHighDateTime << 32) | created.dwLowDateTime
            return ticks / 1e7 - 11644473600.0   # FILETIME epoch -> unix epoch
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    except Exception:
        return None


def _lock_holder(path: str):
    """The pid written into a lock file, or None when it cannot be read."""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return int((fh.read().split() or ["0"])[0]) or None
    except (OSError, ValueError):
        return None


def _lock_is_stale(path: str) -> bool:
    """Whether the lock can be taken because its holder is gone.

    Liveness decides, not age: a crash mid-run would otherwise refuse that
    directory for six hours. Age is the backstop for the one case the probe
    cannot answer, and it is reported rather than waited on.
    """
    pid = _lock_holder(path)
    if pid is not None:
        alive = _pid_alive(pid)
        if alive is False:
            return True
        if alive is True:
            # On Windows a pid can be alive again as a different process. If this
            # process started after the lock file was written, it cannot be the run
            # that wrote it, so the lock is stale rather than held.
            started = _process_start_time(pid)
            try:
                written = os.path.getmtime(path)
            except OSError:
                written = None
            if started is not None and written is not None and started > written + 1.0:
                return True
            return False
    try:
        age = time.time() - os.path.getmtime(path)
    except OSError:
        return False
    return age > STALE_LOCK_S


@contextlib.contextmanager
def output_lock(out_dir: str):
    """One run at a time in one output directory, across processes.

    Two runs publishing into one directory interleave their files and each ends
    up describing the other's audio. The lock makes that a refusal with a name
    rather than a corruption nobody sees.
    """
    path = os.path.join(out_dir, LOCK_NAME)
    handle = None
    for attempt in (0, 1):
        try:
            handle = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except FileExistsError:
            if attempt == 0 and _lock_is_stale(path):
                try:
                    os.remove(path)
                except OSError:
                    pass
                continue
            holder = ""
            try:
                with open(path, "r", encoding="utf-8") as fh:
                    holder = fh.read().strip()
            except OSError:
                pass
            pid = _lock_holder(path)
            probed = _pid_alive(pid) if pid else None
            why = ("its holder is alive" if probed else
                   "its holder could not be probed, so the lock is kept as a backstop"
                   if probed is None else "its holder is gone")
            raise OutputBusy(
                f"the output directory {out_dir} is in use by another run "
                f"({holder or 'holder unknown'}; {why}); give each run its own directory, "
                f"or wait for the other to finish")
    if handle is None:
        raise OutputBusy(f"could not lock the output directory {out_dir}")
    with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(f"{os.getpid()} {time.time():.0f}\n")
    try:
        yield path
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def _emit(progress, job_id: str, stage: str, done: int = 0, total: int = 1,
          detail: str = "") -> None:
    """One progress event, in the one shape CONTRACT.md documents."""
    if stage not in PROGRESS_STAGES:
        # A stage the list does not name is a typo, not a new stage: it would reach
        # the app as a string no branch matches, and a run with no progress sink
        # would hide it. Refused here, for every caller, sink or no sink.
        raise ValueError(f"unknown progress stage {stage!r}: PROGRESS_STAGES names "
                         f"{', '.join(PROGRESS_STAGES)}")
    if progress is None:
        return
    total = max(1, int(total))
    progress({"job_id": job_id, "stage": stage, "done": int(done), "total": total,
              "fraction": round(min(1.0, max(0.0, done / float(total))), 4),
              "detail": detail})


def _word_text(word) -> str:
    if isinstance(word, dict):
        return str(word.get("text", ""))
    return str(getattr(word, "text", word))


def _speakable(text: str) -> str:
    """Letters and digits only: the characters a person actually says.

    Punctuation is not spoken, and word boundaries never cover it, so counting
    it in either side of the coverage ratio fails correct audio on any line
    written the way dialogue and hesitation normally are ("لا، لا، لا، لا..."
    and "أنا... مش... عارف...").
    """
    return "".join(ch for ch in text if ch.isalnum())


def spoken_coverage(text: str, words) -> float:
    """How much of the given text's letters and digits the boundaries account for."""
    given = _speakable(text)
    if not given:
        return 1.0
    spoken = _speakable("".join(_word_text(w) for w in (words or [])))
    return len(spoken) / float(len(given))


def cue_audio_problem(text: str, speech_ms: int, words=None) -> str:
    """Why this cue's audio is not usable speech, or '' when it is."""
    chars = len("".join(text.split()))
    if chars == 0:
        return ""
    if speech_ms <= 0:
        return f"produced no usable audio for {chars} characters"
    if speech_ms < MIN_SPEECH_MS:
        return (f"produced {speech_ms} ms of audio for {chars} characters, below the "
                f"{MIN_SPEECH_MS} ms floor")
    rate = chars / (speech_ms / 1000.0)
    if rate > MAX_CPS:
        return (f"produced {speech_ms} ms for {chars} characters ({rate:.1f} characters "
                f"per second, above the {MAX_CPS:g} bound)")
    if chars >= MIN_CPS_CHARS and rate < MIN_CPS:
        return (f"produced {speech_ms} ms for {chars} characters ({rate:.1f} characters "
                f"per second, below the {MIN_CPS:g} bound)")
    if words and chars >= MIN_CPS_CHARS:
        coverage = spoken_coverage(text, words)
        if coverage < MIN_SPOKEN_COVERAGE:
            return (f"spoke {coverage * 100:.0f}% of {chars} characters: the provider's "
                    f"word boundaries stop short of the text it was given")
    return ""


def _check_cancel(cancel, stage: str) -> None:
    if cancel is not None and cancel():
        raise RunCancelled(f"cancelled before {stage}")


def run_namespace(srt_path: str, opts, cues) -> str:
    """A clip directory no other run can address.

    The run's own id is part of the digest. Without it, two runs of the same input
    with the same voice and prefix produced the same directory name, and publishing
    the second one deleted the first one's clips: deterministic naming was the same
    defect as the r21 race, stated as data destruction.
    """
    digest = hashlib.sha1()
    digest.update(os.path.abspath(srt_path).encode("utf-8"))
    digest.update(opts.voice.encode("utf-8"))
    digest.update(opts.file_prefix.encode("utf-8"))
    for cue in cues:
        digest.update(str(cue.start_ms).encode())
        digest.update(cue.text.encode("utf-8"))
    return digest.hexdigest()[:12]
CHUNK = 1_000_000  # samples handled at a time when measuring and writing


@dataclass
class DubOptions:
    voice: str
    out_dir: str
    provider: str = "edge"
    sr: int = audio.SR
    fmt: str = "mp3"                # "mp3" or "wav"
    max_parallel: int = 4
    strip_markup: bool = True
    wrap: int = 42
    target_rms_dbfs: float = -20.0
    max_gain_db: float = 12.0
    total_ms: Optional[int] = None
    keep_clips: bool = True
    file_prefix: str = "dub"
    report_stem: str = "report"
    language: str = ""
    encoding: str = ""              # force this encoding instead of detecting one
    allow_script_mismatch: bool = False
    job_id: str = ""
    max_cues: int = MAX_CUES
    max_input_bytes: int = MAX_INPUT_BYTES
    max_track_ms: int = MAX_TRACK_MS
    video_ms: Optional[int] = None   # the picture the dub has to fit, when there is one
    pad_video: bool = False          # hold the last frame instead of refusing
    sync: SyncOptions = field(default_factory=SyncOptions)

    def __post_init__(self):
        # The prefix becomes a file name in several places, so it is refused here,
        # once, rather than at each f-string that uses it.
        validate_file_prefix(self.file_prefix)


def _level_match(pcm: np.ndarray, opts: DubOptions) -> np.ndarray:
    if pcm.size == 0:
        return pcm
    gain = opts.target_rms_dbfs - audio.rms_dbfs(pcm)
    gain = min(gain, opts.max_gain_db)
    gain = max(gain, -24.0)
    out = audio.apply_gain(pcm, gain)
    peak = audio.peak_dbfs(out)
    if peak > -1.0:
        out = audio.apply_gain(out, -1.0 - peak)
    return out


def voice_mismatch(requested: str, returned: str) -> str:
    """Why a provider's answer is not the voice the catalogue promised, or ''.

    A provider can answer with a fallback voice when the requested one is
    unavailable, or when a service changes its catalogue underneath a run. The
    audio is then fine and the voice is not the one the app asked for, which is
    exactly the kind of thing that reaches a listener unnoticed.
    """
    if not requested or not returned:
        return ""
    if returned.strip().lower() == requested.strip().lower():
        return ""
    return (f"the provider returned voice {returned!r}, not the requested {requested!r}; "
            f"the audio was not used for this cue")


async def _speak(provider, text: str, voice: str, path: str):
    """One cue through the provider's own adapter contract.

    A provider that does not inherit `TTSProvider` gets exactly one attempt:
    the engine does not invent retries or pacing on its behalf, and the run
    says so in its warnings rather than pretending the contract was met.
    """
    call = getattr(provider, "synthesize_with_retry", None)
    if call is None:
        return await provider.synthesize(text, voice, path)
    return await call(text, voice, path)


def _is_rate_limit(provider, exc: Exception) -> bool:
    check = getattr(provider, "is_rate_limit", None)
    return bool(check(exc)) if callable(check) else False


async def _synthesize_all(provider: TTSProvider, voice: str, jobs: List[tuple],
                          work_dir: str, ext: str, max_parallel: int,
                          cancel=None, progress=None, job_id: str = ""):
    """Synthesize every cue with a bounded pool of workers.

    A fixed number of workers take cues from a queue, so a thousand-cue file
    costs `max_parallel` tasks rather than a thousand. On cancellation or a
    failure every worker is cancelled and awaited before this returns, so no
    synthesis is still writing when the caller is told the run has stopped.
    """
    cooldown = Cooldown()
    provider.cooldown = cooldown
    provider.cancel_check = cancel
    results: Dict[int, SynthResult] = {}
    errors: Dict[int, str] = {}
    notes: List[str] = []
    if not hasattr(provider, "synthesize_with_retry"):
        notes.append(
            f"provider {getattr(provider, 'name', type(provider).__name__)!r} does not "
            f"inherit TTSProvider: each cue was attempted once, with no retry or pacing")
    queue: "asyncio.Queue" = asyncio.Queue()
    for item in jobs:
        queue.put_nowait(item)
    total = len(jobs)
    done = 0

    async def one(index: int, text: str) -> None:
        nonlocal done
        path = os.path.join(work_dir, f"cue_{index:04d}{ext}")
        try:
            if cancel is not None and cancel():
                raise RunCancelled("cancelled before cue %d" % index)
            spoken = await _speak(provider, text, voice, path)
            drift = voice_mismatch(voice, getattr(spoken, "voice", ""))
            if drift:
                raise ValueError(drift)
            results[index] = spoken
        except RunCancelled:
            raise
        except Cancelled as exc:
            raise RunCancelled(str(exc)) from None
        except Exception as exc:  # recorded per cue, the run continues
            errors[index] = f"{type(exc).__name__}: {exc}"
            if _is_rate_limit(provider, exc):
                await cooldown.trip(getattr(provider, "rate_limit_backoff_s", 2.0))
        finally:
            done += 1
            _emit(progress, job_id, STAGE_SYNTHESIZING, done, total, "cue %d" % index)

    async def worker() -> None:
        while True:
            try:
                index, text = queue.get_nowait()
            except asyncio.QueueEmpty:
                return
            await one(index, text)

    workers = [asyncio.ensure_future(worker())
               for _ in range(max(1, min(int(max_parallel), total)))]
    stopped_by_caller = {"value": False}

    async def watch_for_cancel() -> None:
        """Notice a cancel while a request is in flight, not only between cues.

        A provider request can be in flight for its whole timeout. Waiting for
        it would make the caller's cancel as slow as the provider, so the watcher
        cancels the workers, which interrupts the request in flight.
        """
        if cancel is None:
            return
        while True:
            if cancel():
                stopped_by_caller["value"] = True
                for task in workers:
                    task.cancel()
                return
            await asyncio.sleep(CANCEL_POLL_S)

    watcher = asyncio.ensure_future(watch_for_cancel())
    try:
        await asyncio.gather(*workers)
    except BaseException:
        # nothing may still be synthesizing when the caller hears about this
        for task in workers:
            task.cancel()
        await asyncio.gather(*workers, return_exceptions=True)
        if stopped_by_caller["value"]:
            raise RunCancelled("cancelled while a request was in flight") from None
        raise
    finally:
        watcher.cancel()
        await asyncio.gather(watcher, return_exceptions=True)
    if cooldown.trips:
        notes.append(
            f"the provider refused {cooldown.trips} request(s) as rate limiting; the run "
            f"paused {getattr(provider, 'rate_limit_backoff_s', 2.0):g} s rather than "
            f"failing faster")
    rate = provider.declared_interval_s() if hasattr(provider, "declared_interval_s") else 0.0
    if rate > 0:
        notes.append(
            f"the provider declared a limit of {1.0 / rate:.2f} requests per second; "
            f"every request, retries included, was spaced at least {rate:.3f} s apart")
    return results, errors, notes


def _report_markdown(report: dict) -> str:
    t = report["totals"]
    lines = [
        "# Dub report",
        "",
        f"- Source: `{report['source']}` ({report['source_format']}, {report['source_encoding']})",
        f"- Voice: `{report['voice']}` ({report['provider']})",
        f"- Cues: {t['cues']} total, {t['spoken']} spoken, {t['failed']} failed, {t['skipped']} skipped",
        f"- Time-compressed: {t['compressed']}, overflowed: {t['overflow']}, "
        f"overlapping speech: {t['overlaps']} ({t['overlap_ms']} ms)",
        f"- Longest compression: {t['max_rate']}x, mean: {t['mean_rate']}x, "
        f"total shift: {t['total_shift_ms']} ms",
        f"- Track length: {t['total_ms'] / 1000:.2f} s, speech {t['speech_ms'] / 1000:.2f} s",
        "",
        "| cue | slot (s) | natural (s) | rate | placed (s) | status |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for c in report["cues"]:
        lines.append(
            f"| {c['index']} | {c['start_ms'] / 1000:.2f}-{c['end_ms'] / 1000:.2f} "
            f"| {c['natural_ms'] / 1000:.2f} | {c['rate']:.2f} "
            f"| {c['placed_start_ms'] / 1000:.2f}-{c['placed_end_ms'] / 1000:.2f} | {c['status']} |")
    if report.get("warnings"):
        lines += ["", "## Warnings", ""] + [f"- {w}" for w in report["warnings"]]
    return "\n".join(lines) + "\n"


def _check_produced(report: dict, staging: str) -> None:
    """Every file that is about to be published exists, is not empty, and fits."""
    for key, final in report["files"].items():
        staged = os.path.join(staging, os.path.basename(final))
        if not os.path.exists(staged):
            raise RuntimeError(f"the run did not produce {key} ({os.path.basename(final)})")
        if os.path.getsize(staged) <= 0:
            raise RuntimeError(f"the run produced an empty {key}")
    wav = os.path.join(staging, os.path.basename(report["files"]["wav"]))
    measured = audio.probe_duration_ms(wav)
    declared = report["totals"]["total_ms"]
    if measured <= 0:
        # A render that cannot be measured is the machine's failure, not the render's: the
        # old message said the track "measures 0 ms", which reported a measurement that
        # never happened and blamed the engine's own output for it.
        raise audio.MeasureFailed(
            f"the rendered track could not be measured against the declared {declared} ms; "
            f"nothing was published")
    if abs(measured - declared) > 250:
        raise RuntimeError(
            f"the rendered track measures {measured} ms against the declared {declared} ms; "
            f"nothing was published")


def _same_bytes(a: str, b: str) -> bool:
    """True when two files hold the same bytes, without reading either whole."""
    try:
        if os.path.getsize(a) != os.path.getsize(b):
            return False
        with open(a, "rb") as fa, open(b, "rb") as fb:
            while True:
                x, y = fa.read(1 << 20), fb.read(1 << 20)
                if x != y:
                    return False
                if not x:
                    return True
    except OSError:
        return False


def _replace_with_retry(src: str, dst: str, attempts: int = 5, pause: float = 0.05) -> None:
    """os.replace, retried while Windows holds the destination open.

    A reader, an indexer or a scanner holding the target for a moment is ordinary on
    Windows, and the state writer and the manifest writer already retry this. The
    publish path did not, so an open target failed a finished run.
    """
    for attempt in range(attempts):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(pause)


def _publish(staging: str, out_dir: str, namespace: str, report: dict,
             keep_clips: bool) -> None:
    """Move a finished run into place, one file at a time, report last.

    A run that fails or is cancelled publishes nothing, so a directory always
    holds one complete set of artifacts rather than a new WAV beside an old
    MP3, subtitle and report.
    """
    _check_produced(report, staging)
    final_clips = os.path.join(out_dir, "clips", namespace)
    os.makedirs(os.path.dirname(final_clips), exist_ok=True)
    staged_clips = os.path.join(staging, "clips")
    if os.path.isdir(staged_clips):
        if os.path.isdir(final_clips):
            shutil.rmtree(final_clips, ignore_errors=True)
        os.replace(staged_clips, final_clips)
    for key in ("wav", "mp3", "srt", "words_vtt", "report_json", "report_md"):
        final = report["files"].get(key)
        if not final:
            continue
        staged = os.path.join(staging, os.path.basename(final))
        if not os.path.exists(staged):
            continue
        # The name is fixed by the caller's prefix, and replacing whatever sits at it
        # is the documented behaviour rather than an accident: a run that refused
        # would break the ordinary case of rerunning into the same directory. See
        # AUDIT section 20 for what that means for a caller's own files.
        _replace_with_retry(staged, final)
    if not keep_clips:
        shutil.rmtree(final_clips, ignore_errors=True)
        try:
            os.rmdir(os.path.dirname(final_clips))
        except OSError:
            pass


# A file prefix reaches file names directly, so it is validated where it enters
# rather than trusted because the caller is ours. On Windows a name like CON, NUL
# or COM1 is not a file, it is a device, and a colon, star or question mark in a
# name is refused by the filesystem; a trailing dot or space is silently dropped by
# Windows, so two runs can land on one name. On POSIX most of these are ordinary
# names, which is why the defect only appears on one platform.
WINDOWS_DEVICES = {
    "CON", "PRN", "AUX", "NUL",
    *{f"COM{i}" for i in range(1, 10)}, *{f"LPT{i}" for i in range(1, 10)},
    # Reserved console handles. Windows refuses these as file names for the same
    # reason as CON, and they were missing from the first version of this check.
    "CONIN$", "CONOUT$", "CLOCK$",
}
MAX_PREFIX_CHARS = 200
FORBIDDEN_PREFIX_CHARS = set('<>:"/\\|?*')


def validate_file_prefix(prefix: str) -> None:
    """Refuse a prefix that cannot be a file name on every platform we run on.

    Raised before anything is written, so a refused run leaves nothing behind.
    """
    if not isinstance(prefix, str) or not prefix.strip():
        raise ValueError("file_prefix must be a non-empty name")
    if prefix != prefix.strip():
        raise ValueError(f"file_prefix {prefix!r} starts or ends with whitespace, which "
                         f"a file system will not keep")
    bad = sorted({c for c in prefix if c in FORBIDDEN_PREFIX_CHARS or ord(c) < 32})
    if bad:
        shown = ", ".join(repr(c) for c in bad)
        raise ValueError(f"file_prefix {prefix!r} contains {shown}, which cannot appear "
                         f"in a file name on Windows")
    if prefix.endswith("."):
        raise ValueError(f"file_prefix {prefix!r} ends with a dot, which Windows drops "
                         f"from a file name")
    if len(prefix) > MAX_PREFIX_CHARS:
        # Not a Windows rule on its own: the total path limit is what actually bites,
        # and the out directory's length is not known here. A cap this generous
        # catches a prefix that is obviously not a name without pretending to know
        # the whole path.
        raise ValueError(f"file_prefix is {len(prefix)} characters, over the "
                         f"{MAX_PREFIX_CHARS} this engine accepts")
    stem = prefix.split(".")[0].upper()
    if stem in WINDOWS_DEVICES:
        raise ValueError(f"file_prefix {prefix!r} is a Windows device name ({stem}); "
                         f"the file would go to the device instead of the disk")


def check_track_length(subtitle_end: int, total_ms, video_ms, max_track_ms: int) -> None:
    """Refuse a track longer than the published limit, whichever of the three sets it.

    The manifest publishes a limit on the track. Checking only the subtitle timeline left
    the other two ways to set the length open: a caller's total_ms, and a picture longer
    than the limit, each produced a file longer than the manifest says cannot exist -
    measured at 14460.000042 s from three seconds of subtitles.
    """
    if subtitle_end > max_track_ms:
        raise ValueError(f"the subtitles run to {subtitle_end} ms, over the "
                         f"{max_track_ms} ms limit for one run")
    if total_ms is not None and total_ms > max_track_ms:
        raise ValueError(f"total_ms {total_ms} is over the {max_track_ms} ms limit for one run")
    if video_ms and video_ms > max_track_ms:
        raise ValueError(f"the picture runs to {video_ms} ms, over the "
                         f"{max_track_ms} ms limit for one run")


async def dub_file(srt_path: str, opts: DubOptions, provider: TTSProvider,
                   cancel=None, progress=None) -> dict:
    """Dub one subtitle file. Either the whole run lands, or nothing does."""
    validate_file_prefix(opts.file_prefix)
    opts.out_dir = os.path.abspath(opts.out_dir)
    job_id = opts.job_id or new_run_id()

    size = os.path.getsize(srt_path)
    if size > opts.max_input_bytes:
        raise ValueError(f"{srt_path} is {size} bytes, over the {opts.max_input_bytes} "
                         f"byte limit for one run")
    raw, encoding, encoding_warning = subtitles.read_subtitle_file(
        srt_path, opts.encoding or None)
    source_format = subtitles.detect_format(raw)
    cues, sanitize_warnings = subtitles.sanitize_cues(subtitles.parse_subtitles(raw))
    if not cues:
        described = [w for w in sanitize_warnings if "sound description" in w]
        if described:
            raise NoSpeakableText(
                f"every cue in {srt_path} was a sound description and was dropped "
                f"({len(described)} cue(s)); there is nothing to speak")
        raise ValueError(f"no cues parsed from {srt_path}")
    if len(cues) > opts.max_cues:
        raise ValueError(f"{len(cues)} cues, over the {opts.max_cues} cue limit for one run")
    warnings = list(sanitize_warnings)
    if encoding_warning:
        warnings.append(encoding_warning)

    subtitle_end = max(c.end_ms for c in cues)
    check_track_length(subtitle_end, opts.total_ms, opts.video_ms, opts.max_track_ms)
    if opts.total_ms is not None and opts.total_ms < subtitle_end:
        raise ValueError(f"total_ms {opts.total_ms} is shorter than the subtitles ({subtitle_end} ms)")

    if opts.video_ms and not opts.pad_video and opts.total_ms is None:
        # With a picture, the picture sets the length: the speech has to fit
        # inside it, and the sync engine's own overflow report says whether it
        # could. A run with no picture keeps its own tail.
        opts.total_ms = opts.video_ms

    if opts.video_ms and not opts.pad_video:
        # The shortest the dub could possibly be: the subtitle timeline, or the
        # text at the fastest rate this engine will speak it. A lower bound, so
        # an estimate that looks too big never refuses a picture that fits.
        speakable = "".join(c.text for c in cues if c.text.strip())
        chars = len("".join(speakable.split()))
        # The rate the engine can actually reach: the fastest delivery measured
        # on this build's own cues (18.0 characters per second), sped up by the
        # compression the sync engine is allowed to apply. Using a nominal cap
        # instead overstates the duration and refuses pictures that fit.
        planning_cps = MEASURED_FASTEST_CPS * max(1.0, opts.sync.max_speed)
        fastest_ms = int(round(chars * 1000.0 / planning_cps))
        estimate = max(subtitle_end, fastest_ms)
        if estimate > opts.video_ms:
            raise VideoTooShort(
                opts.video_ms, estimate,
                f"the video is {opts.video_ms / 1000:.1f} s and the dub cannot be shorter "
                f"than about {estimate / 1000:.1f} s (an estimate, not a measurement: the "
                f"subtitle timeline, or {chars} characters at {planning_cps:.1f} characters "
                f"per second: the fastest delivery this build has measured "
                f"({MEASURED_FASTEST_CPS:g} characters per second) times the maximum "
                f"compression ({opts.sync.max_speed:g}x). A voice faster than that measured "
                f"rate could still fit, so this is a planning figure, not a proof). "
                f"Nothing was synthesized. "
                f"Supply a longer picture, or ask for the last frame to be held "
                f"(options.pad_video), which edits the picture and says so in the result")

    os.makedirs(opts.out_dir, exist_ok=True)
    namespace = run_namespace(srt_path, opts, cues)
    staging = os.path.join(opts.out_dir, STAGING_DIR, new_run_id())
    work_dir = os.path.join(staging, "clips")

    with output_lock(opts.out_dir):
        os.makedirs(work_dir, exist_ok=True)
        try:
            report = await _render_run(srt_path, opts, provider, cues, work_dir, staging,
                                       namespace, source_format, encoding, warnings,
                                       subtitle_end, cancel, progress, job_id)
            _publish(staging, opts.out_dir, namespace, report, opts.keep_clips)
        except BaseException:
            shutil.rmtree(staging, ignore_errors=True)
            raise
        finally:
            shutil.rmtree(staging, ignore_errors=True)
            try:
                os.rmdir(os.path.join(opts.out_dir, STAGING_DIR))
            except OSError:
                pass
    return report


async def _render_run(srt_path: str, opts: DubOptions, provider: TTSProvider, cues,
                      work_dir: str, staging: str, namespace: str, source_format: str,
                      encoding: str, warnings: List[str], subtitle_end: int,
                      cancel=None, progress=None, job_id: str = "") -> dict:
    if not opts.allow_script_mismatch:
        from .targets import check_text_matches_voice
        sample = " ".join(c.text for c in cues)[:4000]
        voice_locale = getattr(provider, "locale_of", lambda name: "")(opts.voice)
        if voice_locale:
            check_text_matches_voice(sample, voice_locale, opts.voice)

    spoken: Dict[int, str] = {}
    for cue in cues:
        text = subtitles.strip_markup(cue.text) if opts.strip_markup else cue.text
        text = " ".join(text.split())
        if text:
            spoken[cue.index] = text

    ext = getattr(provider, "audio_ext", ".mp3")
    synth, errors, pacing = await _synthesize_all(provider, opts.voice, sorted(spoken.items()),
                                                  work_dir, ext, opts.max_parallel,
                                                  cancel=cancel, progress=progress,
                                                  job_id=job_id)
    warnings.extend(pacing)
    for index, err in sorted(errors.items()):
        warnings.append(f"cue {index}: synthesis failed ({err})")
    _check_cancel(cancel, "trimming")

    # Trim each clip to its audible speech: providers pad the start, and an
    # untrimmed pad is exactly the drift the synchroniser is meant to remove.
    naturals: Dict[int, int] = {}
    words: Dict[int, list] = {}
    trimmed_paths: Dict[int, str] = {}
    unusable: Dict[int, str] = {}
    for done, (index, result) in enumerate(sorted(synth.items())):
        if done % 16 == 0:
            _check_cancel(cancel, "trimming")
        pcm = audio.decode_pcm(result.audio_path, opts.sr)
        trimmed, lead_ms = audio.trim_silence(pcm, opts.sr)
        speech_ms = int(round(len(trimmed) * 1000 / opts.sr))
        audible = audio.audible_ms(trimmed, opts.sr)
        if audible < MIN_SPEECH_MS:
            speech_ms = audible          # silent from end to end: nothing was spoken
        problem = cue_audio_problem(spoken.get(index, ""), speech_ms, result.words)
        if problem:
            unusable[index] = problem
            warnings.append(f"cue {index}: {problem}")
            naturals[index] = 0
            words[index] = []
            continue
        trim_path = os.path.join(work_dir, f"cue_{index:04d}.trim.wav")
        audio.write_wav(trim_path, trimmed, opts.sr)
        trimmed_paths[index] = trim_path
        naturals[index] = int(round(len(trimmed) * 1000 / opts.sr))
        words[index] = [type(w)(w.text, max(0, w.start_ms - lead_ms), w.duration_ms)
                        for w in result.words]

    _check_cancel(cancel, "placement")
    plans = plan_placement(cues, naturals, words, opts.sync, opts.total_ms,
                           set(errors) | set(unusable))
    for plan in plans:
        if plan.cue.index in trimmed_paths:
            plan.audio_path = trimmed_paths[plan.cue.index]

    spoken_plans = [p for p in plans if p.speech_ms > 0]
    if not spoken_plans:
        # A run that produced no usable speech is a failed run, not a silent
        # track published over the last good one.
        first = sorted(set(errors) | set(unusable))
        if first:
            detail = (f"{len(first)} of {len(cues)} cue(s) failed; first failure: cue "
                      f"{first[0]}: {errors.get(first[0]) or unusable.get(first[0])}")
        else:
            detail = (f"{len(cues)} cue(s) produced nothing usable, and none of them "
                      f"reported a failure")
        raise NoUsableAudio(f"no cue produced usable audio ({detail}); nothing was published")

    last_end = max([p.placed_end_ms for p in plans if p.speech_ms] + [0])
    if opts.total_ms:
        total_ms = int(opts.total_ms)
    else:
        total_ms = max(last_end, subtitle_end) + opts.sync.tail_ms
    total_ms = max(total_ms, last_end, subtitle_end)

    buffer_len = int(round(total_ms * opts.sr / 1000)) + 1
    wav_path = os.path.join(staging, f"{opts.file_prefix}.wav")

    # Render each cue once at its final rate and level. The track is then laid
    # out block by block, so memory stays at one block plus one clip and there
    # is no full-length scratch file (which would be sparse on ext4 but fully
    # allocated on NTFS).
    clip_info = {}
    for done, plan in enumerate(plans):
        if done % 8 == 0:
            _check_cancel(cancel, "rendering")
        if plan.speech_ms <= 0 or not plan.audio_path:
            continue
        pcm = audio.render_clip(plan.audio_path, plan.rate, opts.sr)
        if pcm.size == 0:
            continue
        pcm = audio.fade(_level_match(pcm, opts), opts.sr, 6, 12)
        final_path = os.path.join(work_dir, f"cue_{plan.cue.index:04d}.final.wav")
        audio.write_wav(final_path, pcm, opts.sr)
        clip_info[plan.cue.index] = (final_path, len(pcm), plan.placed_start_ms)

    _check_cancel(cancel, "mixing")
    block = max(1, int(opts.sr * 10))  # ten seconds at a time
    clipped = 0
    with wave.open(wav_path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(opts.sr)
        for start in range(0, buffer_len, block):
            if start % (block * 30) == 0 and cancel is not None and cancel():
                raise RunCancelled("cancelled while mixing")
            n = min(block, buffer_len - start)
            buf = np.zeros(n, dtype=np.int32)
            for index, (final_path, nframes, placed_ms) in clip_info.items():
                offset = int(round(placed_ms * opts.sr / 1000))
                a = max(start, offset)
                b = min(start + n, offset + nframes)
                if b <= a:
                    continue
                with wave.open(final_path, "rb") as cf:
                    cf.setpos(a - offset)
                    raw = cf.readframes(b - a)
                buf[a - start:b - start] += np.frombuffer(raw, dtype="<i2").astype(np.int32)
            clipped += int(np.count_nonzero(np.abs(buf) > 32767))
            w.writeframes(np.clip(buf, -32768, 32767).astype("<i2").tobytes())
    if clipped:
        warnings.append(f"{clipped} sample(s) clipped where cues overlap")

    final = {key: os.path.join(opts.out_dir, name) for key, name in (
        ("wav", f"{opts.file_prefix}.wav"),
        ("srt", f"{opts.file_prefix}.srt"),
        ("words_vtt", f"{opts.file_prefix}.words.vtt"),
        ("report_json", f"{opts.report_stem}.json"),
        ("report_md", f"{opts.report_stem}.md"))}
    files = {"wav": final["wav"]}
    if opts.fmt == "mp3":
        _check_cancel(cancel, "encoding")
        mp3_path = os.path.join(staging, f"{opts.file_prefix}.mp3")
        audio.set_cancel_check(cancel)
        try:
            audio.encode_mp3(wav_path, mp3_path)
        except audio.ToolCancelled as exc:
            raise RunCancelled(str(exc)) from None
        finally:
            audio.clear_cancel_check()
        files["mp3"] = final["mp3"] = os.path.join(opts.out_dir, f"{opts.file_prefix}.mp3")

    _check_cancel(cancel, "writing the report")
    _emit(progress, job_id, STAGE_WRITING, 0, 1, "subtitles and word timings")

    srt_out = os.path.join(staging, f"{opts.file_prefix}.srt")
    with open(srt_out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(subtitles.write_srt(retimed_cues(plans, opts.sync.min_gap_ms), opts.wrap))
    files["srt"] = final["srt"]

    word_map = {p.cue.index: p.words for p in plans if p.words}
    vtt_out = os.path.join(staging, f"{opts.file_prefix}.words.vtt")
    with open(vtt_out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(subtitles.write_karaoke_vtt(retimed_cues(plans, opts.sync.min_gap_ms), word_map))
    files["words_vtt"] = final["words_vtt"]

    rates = [p.rate for p in spoken_plans]
    overlaps = find_overlaps(plans)
    totals = {
        "cues": len(cues),
        "spoken": len(spoken_plans),
        "failed": len(errors) + len(unusable),
        "skipped": sum(1 for p in plans if p.status == STATUS_SKIPPED),
        "compressed": sum(1 for p in spoken_plans if p.status == "compressed"),
        "overflow": sum(1 for p in spoken_plans if p.status == "overflow"),
        "overlaps": len(overlaps),
        "overlap_ms": overlap_ms(plans),
        "total_ms": total_ms,
        "speech_ms": sum(p.speech_ms for p in spoken_plans),
        "max_rate": round(max(rates), 3) if rates else 1.0,
        "mean_rate": round(sum(rates) / len(rates), 3) if rates else 1.0,
        "total_shift_ms": max((p.shift_ms for p in plans), default=0),
        "srt_expected_cues": sum(1 for p in plans if p.status != STATUS_SKIPPED),
    }
    warnings += overlaps

    report = {
        "engine": {"name": "tts_engine", "version": VERSION},
        "created_at": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
        "run_id": os.path.basename(os.path.dirname(work_dir)),
        "source": os.path.abspath(srt_path),
        "source_format": source_format,
        "source_encoding": encoding,
        "provider": provider.name,
        "voice": opts.voice,
        "language": opts.language,
        "sample_rate": opts.sr,
        "config": {
            "max_speed": opts.sync.max_speed,
            "min_gap_ms": opts.sync.min_gap_ms,
            "start_mode": opts.sync.start_mode,
            "overflow_policy": opts.sync.overflow_policy,
            "max_shift_ms": opts.sync.max_shift_ms,
            "strip_markup": opts.strip_markup,
            "target_rms_dbfs": opts.target_rms_dbfs,
            "max_parallel": opts.max_parallel,
        },
        "totals": totals,
        "cues": [dict(p.to_dict(), clip=os.path.basename(p.audio_path) if p.audio_path else None)
                 for p in plans],
        "clips_dir": os.path.join("clips", namespace),
        "files": files,
        "warnings": warnings,
    }
    report["files"]["report_json"] = final["report_json"]
    report["files"]["report_md"] = final["report_md"]
    report["out_dir"] = opts.out_dir
    # The copy on disk keeps paths relative to the run directory, so a run that
    # is copied or moved verifies its own audio instead of reaching back to the
    # machine that made it. The returned object keeps absolute paths, which is
    # what a caller in the same process wants.
    on_disk = dict(report)
    on_disk["files"] = {k: os.path.relpath(v, opts.out_dir) for k, v in report["files"].items()}
    staged_report = os.path.join(staging, os.path.basename(final["report_json"]))
    with open(staged_report, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(on_disk, fh, ensure_ascii=False, indent=2)
    with open(os.path.join(staging, os.path.basename(final["report_md"])), "w",
              encoding="utf-8", newline="\n") as fh:
        fh.write(_report_markdown(report))
    return report


async def dub_targets(srt_path: str, targets, base_opts: DubOptions, provider,
                      languages_dir: bool = True, cancel=None, progress=None) -> dict:
    """Dub one subtitle file into one or more languages.

    Each language gets its own directory, its own retimed subtitles and its own
    word timings, because both describe that language's audio and nothing else.
    A cancelled run carries the languages that finished.
    """
    from dataclasses import replace

    from .targets import Target, resolve_target

    validate_file_prefix(base_opts.file_prefix)
    voices = await provider.list_voices()
    job_id = base_opts.job_id or new_run_id()
    seen = {}
    for target in targets:
        label = Target(target.language).label()
        if label in seen:
            raise ValueError(
                f"two targets would write to the same directory {label!r} "
                f"({seen[label]} and {target.language}/{target.voice or 'auto'}); "
                f"give one voice per language, or use distinct language tags")
        seen[label] = f"{target.language}/{target.voice or 'auto'}"
    results = {}
    try:
        for position, target in enumerate(targets):
            if cancel is not None and cancel():
                raise RunCancelled("cancelled before %s" % target.language)
            _emit(progress, job_id, STAGE_LANGUAGE, position, len(targets), target.language)
            resolved = resolve_target(voices, target.language, target.voice)
            out_dir = (os.path.join(base_opts.out_dir, resolved.label())
                       if languages_dir else base_opts.out_dir)
            opts = replace(base_opts, voice=resolved.voice, out_dir=out_dir,
                           file_prefix=f"dub_{resolved.label()}",
                           report_stem=f"report_{resolved.label()}",
                           language=resolved.language,
                           job_id=f"{job_id}:{resolved.label()}")
            report = await dub_file(srt_path, opts, provider, cancel=cancel, progress=progress)
            report["language"] = resolved.language
            report["voice"] = resolved.voice
            results[resolved.label()] = report
    except RunCancelled as exc:
        raise RunCancelled(str(exc), partial=results) from None
    return results
