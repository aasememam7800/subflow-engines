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
import shutil
import subprocess
import tempfile
import time
from typing import Any

from . import contract
from .audit import run_audit
from .catalog import Catalog, catalog_from_dict
from .ffmpeg import Binaries, locate
from .plan import audit_index, choose_muxer, plan_transcode
from .probe import probe_file

DECISION_SCHEMA = "formats-engine/decision/1"

# The error vocabulary of the shared run call. A code here is what the app
# renders; the engine ships no sentences of its own.
ERROR_CANCELLED = "cancelled"
ERROR_RUN_FAILED = "run_failed"
ERROR_TIMED_OUT = "timed_out"
RUN_ERROR_CODES = (ERROR_CANCELLED, ERROR_RUN_FAILED, ERROR_TIMED_OUT)

SUBSCRIBE_EXTENSIONS = {"srt", "ass", "ssa", "vtt", "webvtt", "ttml", "dfxp",
                        "sub", "sbv", "lrc", "scc", "mcc", "jacosub", "microdvd"}


PACKAGE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHIPPED_DATA = os.path.join(PACKAGE_ROOT, "data")


def _seed(paths: dict) -> None:
    """Copy the shipped measurements into a fresh state directory, once.

    The package ships the table it was measured against. The first run on a
    new machine needs those numbers, and it must not go looking for them
    beside the code, so they are written into the store the app named.
    """

    for name in ("capability", "audit", "measurements", "report", "csv"):
        target = paths.get(name)
        if not target or os.path.exists(target):
            continue
        source = os.path.join(SHIPPED_DATA, os.path.basename(target))
        if name == "measurements":
            # The measurements file ships beside the manifest, at the package
            # root, because that is where a reader of the manifest looks.
            source = os.path.join(PACKAGE_ROOT, "measurements.json")
        if os.path.exists(source):
            shutil.copyfile(source, target)
    # The store declares a measurements file, so it exists from the first run
    # even before anything has been measured into it.
    measurements = paths.get("measurements")
    if measurements and not os.path.exists(measurements):
        with open(measurements, "w", encoding="utf-8") as handle:
            json.dump({"schema": "formats-engine/measurements/1",
                       "records": {}}, handle, indent=2, sort_keys=True)


def _measurement_record(paths: dict, job_id: str, record: dict) -> None:
    """Keep one dated row per successful run, so its numbers can be followed."""

    target = paths.get("measurements")
    if not target:
        return
    payload = {"schema": "formats-engine/measurements/1", "records": {}}
    if os.path.exists(target):
        try:
            with open(target, "r", encoding="utf-8") as handle:
                payload = json.load(handle)
        except (OSError, ValueError):
            payload = {"schema": "formats-engine/measurements/1", "records": {}}
    payload.setdefault("records", {})[job_id] = record
    tmp = target + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, sort_keys=True)
    os.replace(tmp, target)


class EngineUnavailable(RuntimeError):
    """The engine has no measured table to work from."""


class Engine:
    """A loaded capability table plus its audit. Load once, call many times."""

    def __init__(self, catalog: Catalog | None = None,
                 audit: dict[tuple[str, str], dict] | None = None,
                 audit_generated_at: str = "",
                 audit_payload: dict | None = None) -> None:
        if catalog is None:
            raise EngineUnavailable(
                "no_state_location: this engine needs the app's state directory "
                "(Engine.load(state_dir=...)); it keeps its measured tables there "
                "and creates nothing anywhere else")
        self.catalog = catalog
        self.audit = audit
        self.audit_generated_at = audit_generated_at
        self.audit_payload = audit_payload or {}
        # Set by load(): where the app keeps this engine's state. None means
        # the engine was handed explicit table paths and owns no store.
        self.state_dir: str | None = None
        self.paths: dict = {}

    @classmethod
    def load(
        cls,
        capability_path: str | None = None,
        audit_path: str | None = None,
        ffmpeg: str | None = None,
        ffprobe: str | None = None,
        state_dir: str | None = None,
    ) -> "Engine":
        """Load the measured table and its audit from the state directory.

        The app owns the state directory and passes it in. With no state
        location the engine refuses with `no_state_location` and creates
        nothing: an engine that quietly keeps its state beside its own code
        leaves the app's state directory empty and the user's data in a place
        nobody looks.

        A fresh state directory is seeded from the tables shipped with the
        package, so the first run on a new machine has measurements to work
        from instead of failing on a missing table.
        """

        binaries = locate(ffmpeg, ffprobe)
        if state_dir is None and capability_path is None and audit_path is None:
            raise EngineUnavailable(
                "no_state_location: pass state_dir=<the app's state directory>; "
                "this engine keeps its measured tables there and writes nothing "
                "beside its own code")
        paths = {}
        if state_dir is not None:
            paths = contract.state_paths(state_dir)
            os.makedirs(os.path.dirname(paths["capability"]), exist_ok=True)
            _seed(paths)
            capability_path = capability_path or paths["capability"]
            audit_path = audit_path or paths["audit"]
        if not capability_path:
            raise EngineUnavailable(
                "no_state_location: no capability table was given and no state "
                "directory was supplied")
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
        audit_payload: dict = {}
        if audit_path and os.path.exists(audit_path):
            with open(audit_path, "r", encoding="utf-8") as handle:
                audit_payload = json.load(handle)
            audit = audit_index(audit_payload.get("results", []))
            generated = audit_payload.get("generated_at", "")
        engine = cls(catalog, audit, generated, audit_payload)
        engine.state_dir = os.path.abspath(state_dir) if state_dir else None
        engine.paths = paths
        return engine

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

    # -- the shared contract -------------------------------------------

    def manifest(self) -> dict:
        """What this engine is, in the shape all three engines share."""

        return contract.manifest(self.catalog, self.audit_payload)

    def capabilities(self, store: str | None = None) -> dict:
        """What this engine can do, and what each answer costs when measured."""

        return contract.capabilities(self.catalog, self.audit_payload,
                                     store or self.state_dir)

    def run(
        self,
        job: dict,
        progress=None,
        cancel=None,
        timeout: float | None = None,
    ) -> dict:
        """Carry out a job and return the shared run result.

        `job` is {job_id, engine, operation, inputs, options, outputs_dir}:
        operation is `probe` or `convert`, inputs is a list of {kind, path},
        and options carries {intent, target_format, target_path, deep}.

        Progress is reported through `progress` as contract progress events;
        `cancel` is a threading.Event (or any callable) checked between progress
        lines, and a cancelled job removes the file it was writing rather than
        leaving a half-written one behind.
        """

        request = _normalise_job(job)
        started_at = contract._now()
        started = time.monotonic()
        source = request["inputs"][0]["path"]
        target = _target_path(request, source)
        decision = self.decide(
            source,
            target if request["operation"] == "convert" else None,
            intent=request["options"]["intent"],
            deep=request["options"]["deep"],
        )
        row = self._audit_row(decision, target)
        result = contract.run_result(request, decision, contract.routing_for(
            decision, self.audit_payload, row))

        if request["operation"] == "probe" or target is None:
            result["status"] = "ok" if decision["ok"] else "failed"
            if not decision["ok"]:
                result["errors"] = [{"code": decision["refusal"],
                                     "detail": decision["detail"]}]
            else:
                result["metrics"]["wall_clock_seconds"] = contract.measured(
                    round(time.monotonic() - started, 3), "s", started_at,
                    "one probe", "this run")
            result["warnings"] = list(decision["warnings"])
            _explain_missing_cost(result)
            return result

        if not decision["ok"]:
            result["status"] = "failed"
            result["errors"] = [{"code": decision["refusal"],
                                 "detail": decision["detail"]}]
            result["warnings"] = list(decision["warnings"])
            _explain_missing_cost(result)
            return result

        result["warnings"] = list(decision["warnings"])
        total_us = None
        if decision["input"]["duration"]:
            total_us = int(decision["input"]["duration"] * 1_000_000)

        # A run's own numbers are rows in the app's store, which is where the
        # app can look them up later.
        run_ref = f"state:records.{request['job_id']}"
        argv = list(decision["command"])
        argv = argv[:-1] + ["-progress", "pipe:1", "-nostats", argv[-1]]
        events = 0
        last_done = None
        cancelled = False
        timed_out = False
        with tempfile.TemporaryFile(mode="w+") as stderr_file:
            try:
                process = subprocess.Popen(
                    argv, stdout=subprocess.PIPE, stderr=stderr_file,
                    text=True, bufsize=1,
                )
            except OSError as exc:
                result["status"] = "failed"
                result["errors"] = [{"code": ERROR_RUN_FAILED,
                                     "detail": str(exc)}]
                return result
            for line in process.stdout:
                if _is_cancelled(cancel):
                    cancelled = True
                    _stop(process)
                    break
                if timeout is not None and time.monotonic() - started > timeout:
                    timed_out = True
                    _stop(process)
                    break
                if not line.startswith("out_time_us="):
                    continue
                try:
                    done_us = int(line.split("=", 1)[1])
                except ValueError:
                    continue
                events += 1
                last_done = done_us
                if progress is not None:
                    progress(contract.progress_event(
                        request["job_id"], "encode", done_us, total_us))
            if process.stdout is not None:
                process.stdout.close()
            process.wait()
            stderr_file.seek(0)
            error_text = stderr_file.read()

        elapsed = round(time.monotonic() - started, 3)
        result["metrics"]["wall_clock_seconds"] = contract.measured(
            elapsed, "s", started_at,
            f"output {os.path.basename(target)} written by this job", "this run",
            ref=run_ref)

        if cancelled or timed_out:
            _remove_partial(target)
            result["status"] = "cancelled" if cancelled else "failed"
            result["errors"] = [{
                "code": ERROR_CANCELLED if cancelled else ERROR_TIMED_OUT,
                "detail": ("the job was cancelled" if cancelled
                           else f"the job passed its {timeout}s limit"),
            }]
            result["metrics"]["wall_clock_seconds"] = None
            _explain_missing_cost(result)
            return result

        if process.returncode != 0:
            _remove_partial(target)
            result["status"] = "failed"
            result["errors"] = [{
                "code": ERROR_RUN_FAILED,
                "detail": _tail(error_text),
            }]
            result["metrics"]["wall_clock_seconds"] = None
            _explain_missing_cost(result)
            return result

        if not os.path.exists(target) or os.path.getsize(target) == 0:
            result["status"] = "failed"
            result["errors"] = [{
                "code": ERROR_RUN_FAILED,
                "detail": "ffmpeg reported success but wrote no bytes",
            }]
            result["metrics"]["wall_clock_seconds"] = None
            _explain_missing_cost(result)
            return result

        written = probe_file(target, self.catalog.binaries, self.catalog)
        size = os.path.getsize(target)
        extension = os.path.splitext(target)[1].lstrip(".").lower()
        result["status"] = "ok" if written.status != "unreadable" else "failed"
        result["outputs"] = [{
            "kind": "media",
            "path": target,
            "size_bytes": size,
            "readback": (f"read back as {written.container or 'unknown container'}"
                         f" ({written.status}): {written.detail or 'no detail'}"),
            "format": extension or None,
            "language": None,
            "verified": written.status != "unreadable",
        }]
        _measurement_record(self.paths, request["job_id"], {
            "job_id": request["job_id"],
            "at": started_at,
            "operation": "convert",
            "target": target,
            "size_bytes": size,
            "wall_clock_seconds": elapsed,
            "media_seconds": written.duration,
        })
        result["not_applicable"] = [contract.not_applicable(
            "outputs[0].language",
            "media output carries no text language; a subtitle stream keeps its "
            "own language tag inside the file")]
        media_seconds = written.duration
        result["metrics"]["media_seconds"] = (
            contract.measured(
                media_seconds, "s", started_at,
                f"output {os.path.basename(target)} read back by this job",
                "written file", ref=run_ref)
            if media_seconds else None
        )
        if media_seconds and elapsed:
            result["metrics"]["speed"] = contract.derived(
                round(media_seconds / elapsed, 3), "x",
                "media_seconds / wall_clock_seconds of this job", started_at,
                f"output {os.path.basename(target)} written by this job",
                "this run", ref=run_ref)
        else:
            result["not_applicable"].append(contract.not_applicable(
                "metrics.speed", "no media duration to compare the run against"))
        if written.status == "unreadable":
            result["errors"] = [{
                "code": ERROR_RUN_FAILED,
                "detail": f"the written file does not read back: {written.detail}",
            }]
        # A run outside the measured range, widened by the tolerance, asks for
        # a fresh measurement rather than quietly replacing the number.
        envelope = (result["routing"].get("cost") or {}).get("wall_clock_seconds")
        if envelope and contract.outside_range(envelope, elapsed):
            result["routing"]["refresh"] = {
                "needed": True,
                "basis": (
                    f"this run took {elapsed}s, outside the measured range "
                    f"{envelope['range']['low']}-{envelope['range']['high']}s "
                    f"widened by {int(contract.TOLERANCE_FRACTION * 100)}%"
                ),
            }
        else:
            result["routing"]["refresh"] = {
                "needed": False,
                "basis": "this run is inside the measured range and its tolerance",
            }
        return result

    def measure_cost(self, muxer: str, intent: str,
                     timeout: float = 20.0) -> dict:
        """Re-measure one capability row by writing one sample file.

        The audit row behind a cost can expire; an expired cost is never used
        as a number, so this repeats that row's own attempt - one 0.4 s sample
        written and read back - and returns the fresh cost with how long the
        measurement took, which is the price the dispatcher pays for asking.
        """

        if intent not in contract.INTENTS:
            raise ValueError(f"unknown intent {intent!r}")
        started_at = contract._now()
        started = time.monotonic()
        workdir = tempfile.mkdtemp(prefix="formats-engine-cost-")
        # One reading is not a measurement of a variable cost, so a
        # re-measurement takes the number of ok runs the contract asks for.
        ok_runs = []
        detail = ""
        for _ in range(contract.MIN_SAMPLES):
            rows = run_audit(self.catalog, workdir, intents=(intent,),
                             only=muxer, timeout=timeout)
            row = rows[0].as_dict() if rows else {}
            detail = row.get("detail", detail)
            if row.get("status") == "verified":
                ok_runs.append(row)
        elapsed_ms = round((time.monotonic() - started) * 1000, 3)
        verified = bool(ok_runs)
        # A failed run writes no cost: its wall time covers work that produced
        # nothing usable, so it is reported as null instead. Fewer ok runs than
        # the contract asks for is reported as an unknown cost, not a number.
        parts = (contract._cost(ok_runs[-1], started_at, runs=ok_runs)
                 if ok_runs else None)
        result = {
            "row": f"{muxer}/{intent}",
            "verified": verified,
            "measured_at": started_at,
            "cost": (parts or {}).get("cost"),
            "took_ms": contract.measured(
                elapsed_ms, "ms", started_at,
                f"audit row {muxer}/{intent}, re-run "
                f"{contract.MIN_SAMPLES} times by this call",
                "this run",
                ref=f"file:measurements.json#audit-{muxer}-{intent}"),
            "detail": detail,
        }
        result.update(parts or {})
        result.update(contract._cost_state(parts) if parts else {
            "expired": False, "usable": False, "cost_state": "unknown",
            "note": "no ok run, so this plan has no cost to route on",
        })
        return result

    def _audit_row(self, decision: dict, target: str | None) -> dict | None:
        if not target or not self.audit:
            return None
        extension = os.path.splitext(target)[1].lstrip(".").lower()
        muxer = choose_muxer(self.catalog, extension, decision["intent"], self.audit)
        return self.audit.get((muxer, decision["intent"]))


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


def _normalise_job(job: dict) -> dict:
    """Check a job against the contract's job shape and fill what is optional."""

    if not isinstance(job, dict):
        raise ValueError("a job is a dictionary")
    operation = job.get("operation") or "probe"
    if operation not in contract.OPERATIONS:
        raise ValueError(f"unknown operation {operation!r}")
    inputs = list(job.get("inputs") or [])
    if len(inputs) != 1 or not (inputs[0] or {}).get("path"):
        raise ValueError("a job takes exactly one input with a path")
    options = dict(job.get("options") or {})
    intent = options.get("intent")
    if intent is not None and intent not in contract.INTENTS:
        raise ValueError(f"unknown intent {intent!r}")
    if operation == "convert" and not (
        options.get("target_format") or options.get("target_path")
    ):
        raise ValueError("a convert job needs target_format or target_path")
    return {
        "job_id": job.get("job_id"),
        "engine": job.get("engine") or contract.ENGINE_ID,
        "operation": operation,
        "inputs": [{"kind": inputs[0].get("kind") or "media",
                    "path": inputs[0]["path"]}],
        "options": {
            "intent": intent,
            "target_format": options.get("target_format"),
            "target_path": options.get("target_path"),
            "deep": bool(options.get("deep", False)),
        },
        "outputs_dir": job.get("outputs_dir") or ".",
    }


def _target_path(request: dict, source: str) -> str | None:
    options = request["options"]
    if options.get("target_path"):
        return options["target_path"]
    if not options.get("target_format"):
        return None
    stem = os.path.splitext(os.path.basename(source))[0]
    return os.path.join(request["outputs_dir"], f"{stem}.{options['target_format']}")


def _explain_missing_cost(result: dict) -> None:
    """A run that produced nothing usable reports no cost, and says why."""

    if result["metrics"].get("wall_clock_seconds") is None:
        result["not_applicable"].append(contract.not_applicable(
            "metrics.wall_clock_seconds",
            "a failed or cancelled run writes no cost: its wall time covers "
            "work that produced nothing usable",
        ))


def _stop(process) -> None:
    """Stop a job inside the bound the capability answer promises.

    Terminate first, so a well-behaved FFmpeg can finish what it is doing, and
    wait no longer than the grace. A process that ignores terminate is killed
    and reaped, so a cancelled run always returns a dead process rather than
    an unbounded wait.
    """

    process.terminate()
    try:
        process.wait(timeout=contract.CANCEL_GRACE_SECONDS)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def _is_cancelled(cancel) -> bool:
    if cancel is None:
        return False
    is_set = getattr(cancel, "is_set", None)
    if callable(is_set):
        return bool(is_set())
    return bool(cancel()) if callable(cancel) else bool(cancel)


def _remove_partial(path: str | None) -> None:
    """A cancelled or failed job leaves no half-written file behind."""

    if path and os.path.exists(path):
        try:
            os.remove(path)
        except OSError:
            pass


def _tail(text: str, lines: int = 3) -> str:
    kept = [line for line in (text or "").strip().splitlines() if line.strip()]
    return " | ".join(kept[-lines:])[:400]
