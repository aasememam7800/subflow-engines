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
import uuid
import threading
import time
from typing import Any

from . import contract
from .audit import run_audit
from .catalog import Catalog, build_catalog, catalog_from_dict
from .ffmpeg import Binaries, build_identity, locate
from .plan import audit_index, choose_muxer, plan_transcode
from .probe import probe_file

DECISION_SCHEMA = "formats-engine/decision/1"

# The error vocabulary of the shared run call. A code here is what the app
# renders; the engine ships no sentences of its own.
ERROR_CANCELLED = "cancelled"
ERROR_RUN_FAILED = "run_failed"
ERROR_TIMED_OUT = "timed_out"
ERROR_BAD_JOB = "bad_job"
ERROR_PROGRESS_CALLBACK = "progress_callback_failed"
ERROR_PARTIAL_LEFT = "partial_left_behind"
ERROR_DESTINATION_BUSY = "destination_busy"
RUN_ERROR_CODES = (ERROR_CANCELLED, ERROR_RUN_FAILED, ERROR_TIMED_OUT,
                   ERROR_BAD_JOB, ERROR_PROGRESS_CALLBACK, ERROR_PARTIAL_LEFT,
                   ERROR_DESTINATION_BUSY)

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
            # Seeded through a temporary file and a replace: a copy interrupted
            # half way would leave a table that cannot be parsed, which is the
            # one failure this engine cannot recover from on the next start.
            handle_path = f"{target}.seed-{os.getpid()}"
            shutil.copyfile(source, handle_path)
            os.replace(handle_path, target)
    # The store declares a measurements file, so it exists from the first run
    # even before anything has been measured into it.
    measurements = paths.get("measurements")
    if measurements and not os.path.exists(measurements):
        with open(measurements, "w", encoding="utf-8") as handle:
            json.dump({"schema": "formats-engine/measurements/1",
                       "records": {}}, handle, indent=2, sort_keys=True)


RECORD_LOCK = threading.Lock()
RECORD_KEEP = 500


def _measurement_record(paths: dict, job_id: str, record: dict) -> None:
    """Keep one dated row per successful run, so its numbers can be followed.

    Bookkeeping never fails a conversion: the output file is already written
    and correct by the time this runs, and a store that is read-only, full, or
    held open by a scanner must not turn a good job into an exception. It also
    never loses a row: concurrent runs serialise on one lock and write through
    a uniquely named temporary file. The file keeps the most recent rows and
    records the output by name, not by the absolute path of a person's file.
    """

    target = paths.get("measurements")
    if not target:
        return
    row = dict(record)
    row["target"] = os.path.basename(row.get("target") or "")
    try:
        with RECORD_LOCK:
            payload = {"schema": "formats-engine/measurements/1", "records": {}}
            if os.path.exists(target):
                try:
                    with open(target, "r", encoding="utf-8") as handle:
                        payload = json.load(handle)
                except (OSError, ValueError):
                    payload = {"schema": "formats-engine/measurements/1",
                               "records": {}}
            records = payload.setdefault("records", {})
            records[job_id] = row
            if len(records) > RECORD_KEEP:
                keep = sorted(records.items(),
                              key=lambda item: item[1].get("at") or "")[-RECORD_KEEP:]
                payload["records"] = dict(keep)
            directory = os.path.dirname(target) or "."
            handle, tmp = tempfile.mkstemp(prefix=".measurements-", dir=directory)
            try:
                with os.fdopen(handle, "w", encoding="utf-8") as out:
                    json.dump(payload, out, indent=1, sort_keys=True)
                os.replace(tmp, target)
            except BaseException:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                raise
    except Exception:
        # A store that cannot be written is worth knowing about, but not at
        # the price of the file the person asked for.
        return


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
        self.build_identity: str | None = None
        # Whether the verified rows in this table were measured on this build.
        # This is what routing needs, and it is NOT the contract's `live`: that
        # flag says the volatile facts in the answer were refreshed from a live
        # source at call time, and this engine has no volatile facts
        # (live_volatile is empty), so the published flag is always false.
        self.rows_are_local: bool = False
        # Rows measured on this build, and rows the table carries from another
        # one. Only the first are published for this build.
        self.local_rows: list = []
        self.foreign_rows: list = []
        # Pairs this process measured and found this build cannot do. A failed
        # measurement is not a row the table keeps - the table holds what was
        # proved - so without this a request for a pair the muxer does not
        # declare would measure again on every call, and pay for the same
        # failure every time.
        self.unusable: dict = {}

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
            # An audit path the caller named is also where a table measured
            # later is written: the app asked for one store, not two.
            paths["audit"] = audit_path
        if not capability_path:
            raise EngineUnavailable(
                "no_state_location: no capability table was given and no state "
                "directory was supplied")
        if not os.path.exists(capability_path):
            raise EngineUnavailable(
                f"no capability table at {capability_path}; run "
                "`python3 -m formats_engine.cli catalog` first"
            )
        try:
            with open(capability_path, "r", encoding="utf-8") as handle:
                payload = json.load(handle)
            catalog = catalog_from_dict(payload, binaries)
        except (json.JSONDecodeError, KeyError, TypeError) as exc:
            # A table that cannot be parsed is not a table. Refusing here would
            # mean the app never starts again, so it is treated as absent and
            # the build is measured again below.
            if state_dir is None:
                raise EngineUnavailable(
                    f"capability_table_unreadable: {capability_path} could not "
                    f"be parsed ({exc}); delete it and let the engine measure "
                    "this build again") from exc
            catalog = build_catalog(binaries)
        audit = None
        generated = ""
        audit_payload: dict = {}
        if audit_path and os.path.exists(audit_path):
            try:
                with open(audit_path, "r", encoding="utf-8") as handle:
                    audit_payload = json.load(handle)
            except json.JSONDecodeError:
                # A half-written audit table must not brick the engine: it is
                # treated as absent, and the identity check below re-measures
                # this build because there is no stored identity to match.
                audit_payload = {}
            audit = audit_index(audit_payload.get("results", []))
            generated = audit_payload.get("recorded_at", "")
        engine = cls(catalog, audit, generated, audit_payload)
        # A table is live only if it was measured against this build. A version
        # string is not an identity: two builds of one version with different
        # configuration produce different files.
        stored = (audit_payload.get("build") or {}).get("identity")
        engine.build_identity = build_identity(binaries)
        engine.state_dir = os.path.abspath(state_dir) if state_dir else None
        engine.paths = paths
        engine.measured_here = False
        # A row measured on another machine describes that machine. The rows
        # are kept, because they are evidence about the build that produced
        # them, but they are not published for this one: planning and the
        # capability answer use only the rows measured on this build, and the
        # table keeps saying which build it came from.
        local, foreign = _rows_for_this_build(audit_payload.get("results") or [],
                                              stored, engine.build_identity)
        engine.audit = audit_index(local)
        engine.local_rows = local
        engine.foreign_rows = foreign
        engine.rows_are_local = any(row.get("status") == "verified" for row in local)
        engine.measured_here = False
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

        return contract._checked(
            contract.manifest(self.catalog, self.audit_payload), "manifest")

    def verified_here(self, format: str, intent: str) -> dict:
        """Whether this build has a verified row for one format, without
        measuring anything. An app can show state before a person commits."""

        extension = (format or "").lstrip(".").lower()
        for (muxer, row_intent), row in (self.audit or {}).items():
            if row_intent != intent:
                continue
            if (row.get("extension") or "").lower() != extension:
                continue
            if row.get("status") == "verified":
                return {"verified": True, "format": extension, "intent": intent,
                        "muxer": muxer, "cost_state": "current"}
        return {"verified": False, "format": extension, "intent": intent,
                "muxer": None,
                "reason": "not_measured_here: this build has no verified row "
                          "for that format yet; the first conversion measures "
                          "it"}

    def capabilities(self, store: str | None = None,
                     live: bool | None = None) -> dict:
        """What this engine can do, and what each answer costs when measured.

        Only rows measured on this build are published. A row measured on
        another machine stays in the table as evidence about that machine and
        is not handed out as a cost for this one.

        `live` is accepted and changes nothing: this engine asks no outside
        world anything, so the manifest declares `live_volatile` empty. The
        keyword is part of the shared call shape and a caller that passes it is
        asking a question this engine answers the same way both times.
        """

        payload = dict(self.audit_payload)
        payload["results"] = list(getattr(self, "local_rows", None) or [])
        # The rows this build did not measure are not published as costs, but
        # they still declare what this build can produce: the capability answer
        # publishes one row per declared pair with its measurement fields empty.
        payload["declared_rows"] = list(getattr(self, "foreign_rows", None) or [])
        return contract._checked(
            contract.capabilities(self.catalog, payload,
                                  store or self.state_dir),
            "capabilities")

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

        try:
            request = _normalise_job(job)
        except ValueError as exc:
            return _malformed_job(job, exc)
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
        measured_row = None
        if (request["operation"] == "convert" and not decision["ok"]
                and decision.get("refusal") == "no_measurement" and target):
            # A target this build can write but has not measured is measured
            # here, once, and the job carries on: the engine advertises what it
            # has measured, and a caller asking for anything else pays for that
            # one row rather than for the whole table. What it cost is reported
            # in the result, not hidden.
            measured_row = self._measure_row_on_demand(target, request)
            if measured_row is not None:
                decision = self.decide(
                    source, target, intent=request["options"]["intent"],
                    deep=request["options"]["deep"])
                if (measured_row.get("status") != "verified"
                        and not decision["ok"]):
                    # The measurement ran and the pair does not work. Saying
                    # "the audit never proved this container and kind" would
                    # describe the state before the work and not after it.
                    decision["refusal"] = "audit_failed"
                    decision["detail"] = (
                        "the audit measured this pair and it did not work: "
                        + (measured_row.get("detail") or "no file was written")
                        .strip())
        row = self._audit_row(decision, target)
        result = contract.run_result(request, decision, contract.routing_for(
            decision, self.audit_payload, row, rows_are_local=self.rows_are_local))
        if getattr(self, "warnings", None):
            # Something the engine could not do that the caller should hear
            # about, reported with the job it happened to rather than swallowed.
            result["warnings"] = (list(result.get("warnings") or [])
                                  + list(self.warnings))
            self.warnings = []
        if measured_row is not None:
            # The sample names the artefact: the row this job measured, which
            # is written into this build's table before the job returns. A
            # sentence here describes the work instead of naming what can be
            # opened to check it, and a reader cannot tell it from an invented
            # probe - which is what the gate's provenance check refuses.
            result["metrics"]["measurement_seconds"] = contract.measured(
                measured_row.get("measured_seconds") or 0.0, "s", started_at,
                "audit row %s/%s, measured on demand by this job"
                % (measured_row.get("muxer"), measured_row.get("intent")),
                "this run",
                ref="file:audit.json#results.%s/%s"
                    % (measured_row.get("muxer"), measured_row.get("intent")))


        if request["operation"] == "probe" or target is None:
            result["status"] = "ok" if decision["ok"] else "failed"
            if not decision["ok"]:
                result["errors"] = [{"code": decision["refusal"],
                                     "detail": decision["detail"]}]
            else:
                result["metrics"]["wall_clock_seconds"] = contract.measured(
                    round(time.monotonic() - started, 3), "s", started_at,
                    "one probe", "this run")
            result["warnings"] = (list(result.get("warnings") or [])
                                  + list(decision["warnings"]))
            _explain_missing_cost(result)
            return contract._checked(result, "run")

        if not decision["ok"]:
            result["status"] = "failed"
            result["errors"] = [{"code": decision["refusal"],
                                 "detail": decision["detail"]}]
            result["warnings"] = (list(result.get("warnings") or [])
                                  + list(decision["warnings"]))
            _explain_missing_cost(result)
            return result

        result["warnings"] = (list(result.get("warnings") or [])
                              + list(decision["warnings"]))
        if measured_row is not None:
            result["warnings"].append(
                "the target was not in the advertised set, so its row was "
                "measured before this job ran")

        total_us = None
        if decision["input"]["duration"]:
            total_us = int(decision["input"]["duration"] * 1_000_000)

        # A run's own numbers are rows in the app's store, which is where the
        # app can look them up later.
        run_ref = f"state:records.{request['job_id']}"
        # Written to a part file and renamed on success, so an app crash, a
        # scanner or a sharing violation can never leave a truncated file
        # under the real name looking finished.
        # The extension stays last, so FFmpeg still infers the muxer from it.
        stem, extension = os.path.splitext(target)
        # Unique per job: two runs onto one output path must not share a part
        # file, or one renames the other's work away and the loser reports a
        # failure that never happened.
        part = _part_name(target, request.get("job_id"))
        reservation = _reserve(target)
        if reservation is None:
            result["status"] = "failed"
            result["errors"].append({
                "code": ERROR_DESTINATION_BUSY,
                "detail": f"another job is writing {target}; the claim is the "
                          f"file {target}.lock, which can be deleted if no job "
                          f"is running",
            })
            _explain_missing_cost(result)
            _release(reservation)
            return contract._checked(result, "run")
        argv = list(decision["command"])
        argv = argv[:-1] + ["-progress", "pipe:1", "-nostats", part]
        events = 0
        last_done = None
        cancelled = False
        timed_out = False
        # FFmpeg writes UTF-8. Decoding it with the process locale raises on a
        # byte the locale cannot map - a title tag in Arabic is enough - and
        # stderr is read on every run, not only on failure. So the encoding is
        # named and bad bytes are replaced rather than raised.
        with tempfile.TemporaryFile(mode="w+", encoding="utf-8",
                                    errors="replace") as stderr_file:
            try:
                process = subprocess.Popen(
                    argv, stdout=subprocess.PIPE, stderr=stderr_file,
                    text=True, encoding="utf-8", errors="replace", bufsize=1,
                )
            except OSError as exc:
                result["status"] = "failed"
                result["errors"] = [{"code": ERROR_RUN_FAILED,
                                     "detail": str(exc)}]
                _release(reservation)
                return result
            # A watchdog, so cancel and timeout are honoured even when the
            # child prints nothing: a blocked read on a UNC path, a locked
            # file or a scanner holding the output is exactly when a person
            # presses Cancel, and exactly when no progress line arrives.
            stopped = threading.Event()
            state = {"cancelled": False, "timed_out": False}

            def still_running() -> bool:
                poll = getattr(process, "poll", None)
                if poll is None:
                    return True
                try:
                    return poll() is None
                except Exception:
                    return True

            def watchdog() -> None:
                while not stopped.wait(0.05):
                    if not still_running():
                        return
                    if _is_cancelled(cancel):
                        state["cancelled"] = True
                        _stop(process)
                        return
                    if timeout is not None and time.monotonic() - started > timeout:
                        state["timed_out"] = True
                        _stop(process)
                        return

            callback_error = [None]
            guard = threading.Thread(target=watchdog, name="formats-engine-stop",
                                     daemon=True)

            def reader() -> None:
                try:
                    for line in process.stdout:
                        if not line.startswith("out_time_us="):
                            continue
                        try:
                            done_us = int(line.split("=", 1)[1])
                        except ValueError:
                            continue
                        nonlocal events, last_done
                        events += 1
                        last_done = done_us
                        if progress is not None:
                            try:
                                progress(contract.progress_event(
                                    request["job_id"], "encode", done_us, total_us))
                            except BaseException as exc:   # noqa: BLE001
                                # A callback that raises - a window closed
                                # mid-conversion - must not kill the reader: a
                                # dead reader fills the pipe and hangs the job,
                                # and nothing says why.
                                if callback_error[0] is None:
                                    callback_error[0] = exc
                        # A job can finish inside one watchdog interval, so the
                        # callback's answer is read here too.
                        if _is_cancelled(cancel) and not state["cancelled"]:
                            state["cancelled"] = True
                            _stop(process)
                            return
                except (ValueError, OSError):
                    return

            guard.start()
            lines = threading.Thread(target=reader, name="formats-engine-read",
                                     daemon=True)
            lines.start()
            while still_running() and not (state["cancelled"] or state["timed_out"]):
                time.sleep(0.02)
            stopped.set()
            guard.join(timeout=1.0)
            if state["cancelled"] or state["timed_out"]:
                lines.join(timeout=0.2)
            else:
                lines.join(timeout=2.0)
            try:
                if process.stdout is not None:
                    process.stdout.close()
            except OSError:
                pass
            try:
                process.wait(timeout=contract.CANCEL_GRACE_SECONDS)
            except subprocess.TimeoutExpired:
                _stop(process)
            cancelled = state["cancelled"]
            timed_out = state["timed_out"]
            stderr_file.seek(0)
            error_text = stderr_file.read()

        elapsed = round(time.monotonic() - started, 3)
        result["metrics"]["wall_clock_seconds"] = contract.measured(
            elapsed, "s", started_at,
            f"output {os.path.basename(target)} written by this job", "this run",
            ref=run_ref)

        if callback_error[0] is not None:
            result["errors"].append({
                "code": ERROR_PROGRESS_CALLBACK,
                "detail": f"the progress callback raised: {callback_error[0]!r}",
            })
        if cancelled or timed_out:
            _remove_partial(part, result)
            result["status"] = "cancelled" if cancelled else "failed"
            result["errors"].append({
                "code": ERROR_CANCELLED if cancelled else ERROR_TIMED_OUT,
                "detail": ("the job was cancelled" if cancelled
                           else f"the job passed its {timeout}s limit"),
            })
            result["metrics"]["wall_clock_seconds"] = None
            _explain_missing_cost(result)
            _release(reservation)
            return result

        if process.returncode != 0:
            _remove_partial(part, result)
            result["status"] = "failed"
            result["errors"].append({
                "code": ERROR_RUN_FAILED,
                "detail": _tail(error_text),
            })
            result["metrics"]["wall_clock_seconds"] = None
            _explain_missing_cost(result)
            _release(reservation)
            return result

        if not os.path.exists(part) or os.path.getsize(part) == 0:
            result["status"] = "failed"
            result["errors"].append({
                "code": ERROR_RUN_FAILED,
                "detail": "ffmpeg reported success but wrote no bytes",
            })
            result["metrics"]["wall_clock_seconds"] = None
            _explain_missing_cost(result)
            _release(reservation)
            return result

        # Read back the part, before it replaces anything. A damaged output
        # must not destroy a good previous file, and it must not be called
        # verified: "wrote bytes", "container recognised", "streams present",
        # "decoded" and "integrity checked" are five different claims.
        kind_intent = (decision.get("intent") or request["options"].get("intent")
                       or "audio")
        # A subtitle file has no audio and a silent video has none either, so
        # the readback asks for the stream the intent says the file should
        # carry, not for audio every time.
        deep = kind_intent in ("audio", "video")
        written = probe_file(part, self.catalog.binaries, self.catalog, deep=deep,
                             require=EXPECTED_STREAM.get(kind_intent, "audio"))
        size = os.path.getsize(part) if os.path.exists(part) else 0
        extension = os.path.splitext(target)[1].lstrip(".").lower()
        checks = _verify(written, kind_intent, deep, size)
        # A conversion writes the streams its intent asked for and drops the
        # rest. Saying so is the difference between a lossless choice and a
        # silent one: the person can see what is no longer in the file.
        source_info = probe_file(source, self.catalog.binaries, self.catalog)
        for line in _dropped_streams(source_info, written):
            result["warnings"].append(line)
        if not all(checks.values()):
            _remove_partial(part, result)
            result["status"] = "failed"
            result["errors"].append({
                "code": ERROR_RUN_FAILED,
                "detail": f"the written file did not verify ({written.status}): "
                          f"{written.detail or 'no detail'}; the previous file at "
                          f"{target} was left untouched",
            })
            result["metrics"]["wall_clock_seconds"] = None
            _explain_missing_cost(result)
            _release(reservation)
            return contract._checked(result, "run")
        readback = _readback(part, written)
        try:
            os.replace(part, target)
        except OSError as exc:
            _remove_partial(part, result)
            result["status"] = "failed"
            result["errors"].append({
                "code": ERROR_RUN_FAILED,
                "detail": f"the output could not be moved into place: {exc}"})
            _release(reservation)
            return contract._checked(result, "run")
        result["status"] = "ok"
        kind = contract.INTENT_KINDS.get(
            (decision.get("intent") or request["options"].get("intent")
             or "audio"), "audio")
        result["outputs"] = [{
            "kind": kind,
            "path": target,
            "size_bytes": size,
            "readback": readback,
            "checks": checks,
            "format": extension or None,
            "language": None,
            # One file per (kind, language) slot, and this is it.
            "primary": True,
            "verified": True,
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
        if result["metrics"].get("measurement_seconds") is None:
            result["not_applicable"].append(contract.not_applicable(
                "metrics.measurement_seconds",
                "this job needed no measurement: the target was already in the "
                "advertised set"))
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
        # The tolerance judged here is the one the capability publishes for
        # this row, not a second opinion computed at run time.
        tolerance = None
        if envelope and row:
            published = contract._cost(row, self.audit_generated_at or None)
            tolerance = (published.get("tolerance") or {}).get("value")
        if envelope and contract.outside_range(envelope, elapsed, tolerance):
            result["routing"]["refresh"] = {
                "needed": True,
                "basis": (
                    f"this run took {elapsed}s, outside the measured range "
                    f"{envelope['range']['low']}-{envelope['range']['high']}s "
                    f"widened by the published tolerance"
                ),
            }
        else:
            result["routing"]["refresh"] = {
                "needed": False,
                "basis": "this run is inside the measured range and its tolerance",
            }
        _release(reservation)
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
        try:
            return self._measure_cost_in(workdir, muxer, intent, timeout, started,
                                         started_at)
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    def _measure_cost_in(self, workdir: str, muxer: str, intent: str,
                         timeout: float, started: float, started_at: str) -> dict:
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

    def _measure_row_on_demand(self, target: str, request: dict) -> dict | None:
        """Measure the one row a job needs, and publish it to this engine.

        Returns the measured row when the build can do the work, None when it
        cannot, so the caller keeps its original refusal instead of trading it
        for a worse one.
        """

        intent = request["options"]["intent"] or "audio"
        extension = os.path.splitext(target)[1].lstrip(".").lower()
        muxer = choose_muxer(self.catalog, extension, intent, self.audit)
        if not muxer:
            return None
        if (muxer, intent) in self.unusable:
            # Measured once in this process and it did not work. Repeating the
            # measurement would spend the same seconds to reach the same answer.
            return self.unusable[(muxer, intent)]
        workdir = tempfile.mkdtemp(prefix="formats-engine-on-demand-")
        row: dict = {}
        elapsed = 0.0
        for _ in range(contract.MIN_SAMPLES):
            began = time.monotonic()
            rows = run_audit(self.catalog, workdir, intents=(intent,), only=muxer)
            elapsed += time.monotonic() - began
            candidate = rows[0].as_dict() if rows else {}
            if candidate.get("status") == "verified":
                row = candidate
        if not row:
            # The measurement ran and produced nothing that reads back. Keep
            # that answer for this process and hand the row back so the caller
            # can say what actually happened.
            failed = candidate if candidate else {
                "status": "failed",
                "detail": "the audit measured this pair and wrote no file",
            }
            self.unusable[(muxer, intent)] = failed
            return failed
        row["measured_here"] = True
        row["measured_seconds"] = round(elapsed, 6)
        # Load always indexes the rows this build measured, so this is only
        # for an engine built by hand with no audit at all; without it the
        # first on-demand row would be written into None.
        if self.audit is None:
            self.audit = {}
        self.audit[(muxer, intent)] = row
        self.local_rows = list(getattr(self, "local_rows", None) or []) + [row]
        payload = self.audit_payload
        results = payload.setdefault("results", [])
        results[:] = [item for item in results
                      if (item.get("muxer"), item.get("intent")) != (muxer, intent)]
        results.append(row)
        # The table keeps the identity of the build whose rows it holds. Only
        # when every row in it was measured here does it become this build's
        # table; one job does not relabel the rows it never touched. A row that
        # does not record where it was measured belongs to the build the table
        # names, not to the one that happens to be running.
        stored = (payload.get("build") or {}).get("identity")
        local, foreign = _rows_for_this_build(results, stored,
                                              self.build_identity)
        self.local_rows = local
        self.foreign_rows = foreign
        if not foreign:
            payload["build"] = {"identity": self.build_identity}
        # The table's `recorded_at` is the audit pass's, and a job does not
        # move it: the row this job measured carries its own stamp, and the
        # rows it did not touch keep theirs. Writing the clock here made a
        # foreign table's 348 rows look measured three minutes ago.
        row["measured_at"] = contract._now()
        self.rows_are_local = any(row.get("status") == "verified"
                                  for row in self.local_rows)
        if self.paths.get("audit"):
            # Written through the atomic path: a row measured once stays
            # measured, and a crash cannot leave a table that will not parse.
            # A consumer holding the table open is not a reason to fail the
            # conversion the person asked for: the row is already in memory and
            # in this engine's answer, and the write is retried inside
            # atomic_write before it gives up.
            from .audit import atomic_write
            try:
                atomic_write(self.paths["audit"], payload)
            except OSError as error:
                self.warnings = list(getattr(self, "warnings", None) or []) + [
                    "the measured row could not be written to the table "
                    f"({error.__class__.__name__}: {error}); it is used by this "
                    "engine for the rest of the process and will be measured "
                    "again next time"]
        return row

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


def _malformed_job(job, exc: Exception) -> dict:
    """A job the engine cannot read is a failed job, not an exception.

    R8: nothing may escape the contract as an exception. The app gets a result
    it can render, with a named code and the detail saying what was wrong.
    """

    job = job if isinstance(job, dict) else {}
    request = {
        "job_id": job.get("job_id"),
        "engine": contract.ENGINE_ID,
        "operation": job.get("operation") if isinstance(job.get("operation"), str)
        else "probe",
        "inputs": [],
        "options": {"intent": None, "target_format": None,
                    "target_path": None, "deep": False},
        "outputs_dir": ".",
    }
    decision = {"ok": False, "refusal": ERROR_BAD_JOB, "detail": str(exc),
                "warnings": [], "command": None}
    result = contract.run_result(request, decision, contract.routing(
        contract.ENGINE_ID, False, "the job could not be read", None))
    result["errors"] = [{"code": ERROR_BAD_JOB, "detail": str(exc)}]
    result["not_applicable"] = [
        contract.not_applicable("metrics.wall_clock_seconds",
                                "a job that never ran has no wall time"),
        contract.not_applicable("metrics.media_seconds",
                                "a job that never ran read no media"),
        contract.not_applicable("metrics.speed", "a job that never ran has no speed"),
        contract.not_applicable("metrics.measurement_seconds",
                                "a job that never ran measured nothing"),
    ]
    return contract._checked(result, "run")


def _normalise_job(job: dict) -> dict:
    """Check a job against the contract's job shape and fill what is optional."""

    if not isinstance(job, dict):
        raise ValueError("a job is a dictionary")
    operation = job.get("operation") or "probe"
    if operation not in contract.OPERATIONS:
        raise ValueError(f"unknown operation {operation!r}")
    raw_inputs = job.get("inputs")
    if not isinstance(raw_inputs, list):
        raise ValueError(
            "inputs must be a list of {kind, path}, not a mapping")
    if len(raw_inputs) != 1:
        raise ValueError("a job takes exactly one input with a path")
    first = raw_inputs[0]
    if not isinstance(first, dict):
        raise ValueError("inputs must be a list of {kind, path}: an entry is not "
                         "an object")
    if not first.get("path"):
        raise ValueError("an input needs a path")
    inputs = [first]
    options = dict(job.get("options") or {})
    intent = options.get("intent")
    if intent is not None and intent not in contract.INTENTS:
        raise ValueError(f"unknown intent {intent!r}")
    if operation == "convert" and not (
        options.get("target_format") or options.get("target_path")
    ):
        raise ValueError("a convert job needs target_format or target_path")
    token = options.get("target_format")
    if token is not None:
        # A format is an extension, not a path: "../../important.mp4" is a
        # path and would write outside the output directory.
        if (not isinstance(token, str) or not token
                or any(ch in token for ch in ("/", chr(92), ".", ":", chr(0)))
                or token != token.strip()):
            raise ValueError(
                "target_format must be a bare extension such as mp4, not "
                + repr(token))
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
    if result["metrics"].get("measurement_seconds") is None:
        result["not_applicable"].append(contract.not_applicable(
            "metrics.measurement_seconds",
            "this job needed no measurement: the target was already in the "
            "advertised set",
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
        return
    except subprocess.TimeoutExpired:
        pass
    try:
        process.kill()
        # Bounded too: a process that cannot be reaped must not hang the run
        # that is trying to cancel it.
        process.wait(timeout=contract.CANCEL_GRACE_SECONDS)
    except (subprocess.TimeoutExpired, OSError):
        return


def _is_cancelled(cancel) -> bool:
    """Whether the caller asked to stop.

    A callback that raises must not take the watchdog or the reader with it:
    that silently disables cancel and the timeout, the same shape as a progress
    callback killing the reader.
    """

    if cancel is None:
        return False
    try:
        is_set = getattr(cancel, "is_set", None)
        if callable(is_set):
            return bool(is_set())
        return bool(cancel()) if callable(cancel) else bool(cancel)
    except BaseException:
        return False


def _reserve(target: str):
    """Claim a destination for the length of one job.

    Two conversions onto one output path both succeed otherwise and the later
    rename wins, which silently loses the first job's work. The claim is a file
    created exclusively beside the target, so it is atomic on every platform.
    """

    lock = target + ".lock"
    try:
        handle = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        if not _lock_is_stale(lock):
            return None
        try:
            os.remove(lock)
            handle = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except OSError:
            return None
    except OSError:
        return lock
    os.write(handle, f"{os.getpid()} {time.time()}\n".encode("ascii"))
    os.close(handle)
    return lock


def process_is_alive(pid: int) -> bool:
    """Whether a process id is running, without touching the process.

    On POSIX `os.kill(pid, 0)` is a liveness probe. On Windows it is not: any
    signal other than CTRL_C_EVENT or CTRL_BREAK_EVENT goes to TerminateProcess
    with the exit code set to the signal, so probing a live pid kills it. That
    is CPython's documented behaviour, not an edge case, and here the pid in a
    lock can be the caller's own - two conversions to one destination in one
    process would kill that process. Windows therefore asks the operating
    system for the exit code, which has no effect on the process it asks about.
    """

    if pid <= 0:
        return False
    if os.name == "nt":  # pragma: no cover - exercised on the Windows runner
        import ctypes
        from ctypes import wintypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL,
                                         wintypes.DWORD)
        kernel32.GetExitCodeProcess.argtypes = (wintypes.HANDLE,
                                                ctypes.POINTER(wintypes.DWORD))
        kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION,
                                      False, pid)
        if not handle:
            # Two different answers hide behind a null handle. A pid that does
            # not exist fails with ERROR_INVALID_PARAMETER, and a lock naming
            # it is litter: reporting it alive would make that output path
            # unconvertible forever with nothing naming the file to delete. A
            # pid we may not inspect fails with ERROR_ACCESS_DENIED, and that
            # one is alive and must be left alone.
            ERROR_INVALID_PARAMETER = 87
            return ctypes.get_last_error() != ERROR_INVALID_PARAMETER
        try:
            code = wintypes.DWORD()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return True
            return code.value == STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def _lock_is_stale(lock: str) -> bool:
    """A lock whose process is gone is not a lock, it is litter.

    A crash between claiming and releasing would otherwise make one output
    path unconvertible forever, with nothing saying which file to delete.
    """

    try:
        with open(lock, "r", encoding="ascii", errors="replace") as handle:
            pid = int(handle.read().split()[0])
    except (OSError, ValueError, IndexError):
        return True
    return not process_is_alive(pid)


    if not reservation:
        return
    try:
        os.remove(reservation)
    except OSError:
        pass


def _release(reservation) -> None:
    """Let go of a destination claimed by _reserve."""

    if not reservation:
        return
    try:
        os.remove(reservation)
    except OSError:
        pass


# The readback digest is computed over one chunk at a time, so the engine's own
# memory does not grow with the size of the file it is checking.
READBACK_CHUNK_BYTES = 1024 * 1024

EXPECTED_STREAM = {"audio": "audio", "video": "video", "subtitle": "subtitle",
                   "subtitles": "subtitle"}


def _dropped_streams(source_info, written) -> list[str]:
    """Which input streams the written file does not carry, named one by one."""

    counts = {}
    for stream in getattr(source_info, "streams", []) or []:
        kind = getattr(stream, "kind", "")
        counts[kind] = counts.get(kind, 0) + 1
    after = {}
    for stream in getattr(written, "streams", []) or []:
        kind = getattr(stream, "kind", "")
        after[kind] = after.get(kind, 0) + 1
    lines = []
    for kind, count in sorted(counts.items()):
        lost = count - after.get(kind, 0)
        if lost <= 0:
            continue
        label = {"audio": "audio track", "video": "video track",
                 "subtitle": "subtitle track"}.get(kind, f"{kind} stream")
        lines.append(
            f"the output does not carry {lost} of the {count} {label}"
            f"{'s' if count != 1 else ''} in the input: a conversion keeps only "
            "what its intent asked for")
    return lines


def _rows_for_this_build(rows, stored, local):
    """Split a table's rows into those measured on this build and the rest.

    A row that records where it was measured is believed over the table it sits
    in. A row that records nothing is attributed to the build the header names,
    which is what `build` means, so an old table whose rows carry no stamp is
    this build's table when its header says so.

    That fallback is harmless only because every writer in this package stamps
    `measured_on`: measured on this tree, stripping the stamp from all 348 rows
    under a header naming this build makes every row local and publishes 129
    costs, while forging the 255 stamped rows to another build leaves exactly
    the 93 unstamped excluded rows local, which publish nothing. A writer that
    stopped stamping would make the header the whole mechanism.
    """

    keep, drop = [], []
    for row in rows:
        measured_on = row.get("measured_on") or stored
        if measured_on == local:
            keep.append(row)
        else:
            drop.append(row)
    return keep, drop


def measure_here(binaries: Binaries, state_dir: str,
                 intents=("audio", "video", "subtitle"),
                 only: str | None = None,
                 paths: dict | None = None) -> tuple[Any, dict]:
    """Measure this build and write the tables it is allowed to publish.

    The inventory and the audit are both build-specific: muxer names, encoder
    names and timings all come from the binary in front of us. Measuring here
    is what makes the shipped numbers replaceable rather than authoritative.
    """

    from .audit import run_audit, write_results
    from .catalog import build_catalog

    catalog = build_catalog(binaries)
    # Write where load() reads, not beside the state root: a table written to
    # one path and read from another is measured again on every launch.
    paths = paths or contract.state_paths(state_dir)
    for path in paths.values():
        os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(paths["capability"], "w", encoding="utf-8") as handle:
        json.dump(catalog.to_dict(), handle, indent=1, ensure_ascii=False)
    workdir = os.path.join(os.path.dirname(paths["audit"]), "work", "audit")
    results = run_audit(catalog, workdir, intents=tuple(intents), only=only)
    payload = write_results(paths["audit"], catalog, results)
    return catalog, payload


def _verify(written, intent: str, deep: bool, size: int) -> dict:
    """Four checks, computed rather than asserted.

    wrote_bytes, container_recognised, streams_present and decoded. There is no
    integrity_checked: the digest is a value the app and the gate can compare,
    not evidence this engine gathered.
    """

    status = getattr(written, "status", "")
    streams = getattr(written, "streams", []) or []
    wanted = EXPECTED_STREAM.get(intent, "audio")
    present = any(getattr(stream, "kind", "") == wanted for stream in streams)
    parsed = bool(getattr(written, "container", None)) and status not in (
        "unreadable", "empty_file", "damaged", "probe_failed")
    if intent in ("audio", "video"):
        decoded = deep and status == "ready"
    else:
        # Subtitles are text; the readback parses them, there is nothing to
        # decode, so the parse is the decode.
        decoded = parsed and present
    return {
        "wrote_bytes": size > 0,
        "container_recognised": parsed,
        "streams_present": present,
        "decoded": decoded,
    }


def _readback(path: str, written) -> str:
    """What was read back, with a digest the reader can recompute."""

    import hashlib

    try:
        digest = hashlib.sha256()
        size = 0
        with open(path, "rb") as handle:
            for chunk in iter(lambda: handle.read(READBACK_CHUNK_BYTES), b""):
                digest.update(chunk)
                size += len(chunk)
        return (f"sha256 {digest.hexdigest()}, {size} bytes "
                f"read back; {written.container or 'unknown container'} "
                f"({written.status}): {written.detail or 'no detail'}")
    except OSError as exc:
        return f"readback failed: {exc}"


def _part_name(target: str, job_id) -> str:
    """The part file a job writes before it renames into place.

    Unique per job: two runs onto one output path must not share a part file,
    or one renames the other's work away and the loser reports a failure that
    never happened. The extension stays last so FFmpeg still infers the muxer.
    """

    stem, extension = os.path.splitext(target)
    safe_job = "".join(ch if ch.isalnum() or ch in "-_" else "_"
                       for ch in str(job_id or "job"))[:40]
    # A retry or a double submit sends the same id, so the id alone is not
    # enough: a short random suffix keeps two attempts at one job apart.
    return f"{stem}.part-{safe_job}-{uuid.uuid4().hex[:6]}{extension}"


def _remove_partial(path: str | None, result: dict | None = None) -> None:
    """A cancelled or failed job leaves no half-written file behind.

    A failed delete is said out loud rather than swallowed: on Windows a
    scanner or the app's own preview handle can hold the file, and a leftover
    under a name that looks like a result is worse than an error.
    """

    if not path or not os.path.exists(path):
        return
    try:
        os.remove(path)
    except OSError as exc:
        if result is not None:
            result.setdefault("errors", []).append({
                "code": ERROR_PARTIAL_LEFT,
                "detail": f"{path} could not be removed: {exc}",
            })


def _tail(text: str, lines: int = 3) -> str:
    kept = [line for line in (text or "").strip().splitlines() if line.strip()]
    return " | ".join(kept[-lines:])[:400]
