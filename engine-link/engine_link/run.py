"""One run call, and the result treated as the only truth — checked by the layer.

An engine returning a convincing dictionary is not evidence. The layer makes the
checks it can make itself and says plainly which ones it could not:

- every output file exists, is a regular file, is inside this job's workspace,
  is the size the engine claimed, and its kind is one the manifest declares;
- the engine's readback sentence is present;
- what the file is can be checked for text and JSON, so it is decoded and parsed;
- a media file cannot be parsed here, so it is marked `engine_only`: the engine
  read it back, the layer did not, and the record says so.

`Output.verification` is `layer`, `engine_only` or `failed`. `RunOutcome.verified`
is true only when the engine said ok, every output passed the layer's own checks,
and the result document the manifest promises is present, inside the workspace
and written by this job. The engine's own claim is kept beside it as
`engine_verified`, never merged into the layer's verdict.

The call itself runs in a child process (`worker.py`) so a deadline and a
cancellation are the layer's to enforce: an engine that ignores both is stopped
and reported, not waited for.
"""

from __future__ import annotations

import json
import os
import time
from typing import Any, Mapping

from . import errors, jobs, worker
from .errors import EngineLinkError
from .loader import EngineHandle
from .model import (EngineErrorRow, Output, Plan, ReportDoc, RunOutcome,
                    envelope_dict)

STATUSES = ("ok", "failed", "cancelled")
DOCUMENT_KINDS = ("report", "decision")
TEXT_FORMATS = {"txt", "srt", "vtt", "webvtt", "ass", "ssa", "ttml", "dfxp", "md"}
JSON_KINDS = {"structured", "report"}
MEDIA_KINDS = {"media", "audio", "video", "subtitles", "image"}


def execute(handle: EngineHandle, plan: Plan, state_root: str, progress=None,
            cancel=None, timeout: float | None = None, in_process: bool = False) -> RunOutcome:
    """Run one plan on one engine and return the outcome the app can show."""

    workspace = jobs.job_workspace(plan.output_base, state_root, plan.job_id)
    job = jobs.build_job(plan, workspace)
    started = time.time()

    def relay(event):
        if progress is None:
            return
        normalized = jobs.normalize_progress(event, plan.job_id)
        if normalized is not None:
            progress(normalized)

    if in_process:
        began = time.monotonic()
        try:
            raw = handle.run(job, progress=relay, cancel=cancel, timeout=timeout)
        except Exception as exc:
            elapsed = round((time.monotonic() - began) * 1000, 1)
            return _failed(plan, workspace, elapsed, errors.RUN_RAISED,
                           f"{type(exc).__name__}: {exc}", started)
        elapsed = round((time.monotonic() - began) * 1000, 1)
        return interpret(raw, handle, plan, workspace, elapsed, started=started,
                         cancel=cancel)

    outcome = worker.run_in_worker(
        {"engine_dir": handle.directory, "module": handle.info.entry.get("module"),
         "factory": handle.info.entry.get("factory"),
         "state_param": getattr(handle, "state_parameter", None),
         "state_dir": handle.state_dir},
        job, timeout=timeout, cancel=cancel, progress=relay)
    elapsed = round(float(outcome.get("elapsed") or 0.0) * 1000, 1)
    kind = outcome.get("kind")
    if kind == "result":
        return interpret(outcome.get("result"), handle, plan, workspace, elapsed,
                         started=started, cancel=cancel)
    if kind == "timeout":
        return _failed(plan, workspace, elapsed, errors.RUN_TIMED_OUT,
                       f"the engine passed its {outcome.get('limit')}s limit and was "
                       f"stopped after {outcome.get('elapsed')}s", started)
    if kind == "cancelled":
        return _failed(plan, workspace, elapsed, errors.RUN_CANCELLED,
                       str(outcome.get("detail") or "cancelled"), started,
                       status="cancelled")
    if kind == "error":
        return _failed(plan, workspace, elapsed, errors.RUN_RAISED,
                       str(outcome.get("detail") or "the engine raised"), started)
    return _failed(plan, workspace, elapsed, errors.RUN_DIED,
                   f"the engine process ended without a result ({outcome.get('detail')})",
                   started)


def _failed(plan: Plan, workspace: str, elapsed: float, code: str, detail: str,
            started: float, status: str = "failed") -> RunOutcome:
    return RunOutcome(
        job_id=plan.job_id, engine_id=plan.engine_id, operation=plan.operation,
        status=status, outputs=[], metrics={}, warnings=[],
        errors=[EngineErrorRow(code, detail)],
        report=ReportDoc(present=False, kind="none", detail=detail),
        routing={}, not_applicable=[], workspace=workspace, duration_ms=elapsed,
        engine_result={}, notes=["the engine did not return a result the layer could "
                                 "use"], started_at=started)


def interpret(raw: Any, handle: EngineHandle, plan: Plan, workspace: str,
              elapsed: float, started: float | None = None,
              cancel=None, notes: list[str] | None = None) -> RunOutcome:
    """Turn one engine result into the app's outcome, checking every claim."""

    notes = list(notes or [])
    started = started if started is not None else time.time()
    try:
        return _interpret(raw, handle, plan, workspace, elapsed, started, cancel, notes)
    except Exception as exc:                    # a malformed result is a failure
        return _failed(plan, workspace, elapsed, errors.RESULT_INVALID,
                       f"the result could not be read: {type(exc).__name__}: {exc}",
                       started)


def _interpret(raw: Any, handle: EngineHandle, plan: Plan, workspace: str,
               elapsed: float, started: float, cancel, notes: list[str]) -> RunOutcome:
    problems: list[EngineErrorRow] = []
    if not isinstance(raw, Mapping):
        return _failed(plan, workspace, elapsed, errors.RESULT_INVALID,
                       f"a {type(raw).__name__}, not a result document", started)
    result = dict(raw)
    status = str(result.get("status") or "").lower()
    if status not in STATUSES:
        return _failed(plan, workspace, elapsed, errors.RESULT_INVALID,
                       f"status {result.get('status')!r} is not one of "
                       f"{', '.join(STATUSES)}", started)
    shape = _shape_problems(result)
    if shape:
        return _failed(plan, workspace, elapsed, errors.RESULT_INVALID,
                       "; ".join(shape), started)

    outputs, output_problems = _outputs(result.get("outputs") or [], workspace,
                                        handle)
    problems.extend(output_problems)
    report = _report(result.get("report"), workspace, started)
    problems.extend(EngineErrorRow(str(row.get("code") or "engine_error"),
                                   str(row.get("detail") or ""))
                    for row in _error_rows(result.get("errors")))

    if status != "ok":
        # A job that did not finish leaves files, not results.
        if outputs:
            notes.append(f"{len(outputs)} partial output(s) came back from a job that "
                         f"did not finish; none of them is a result")
        for row in outputs:
            row.verified = False
            if row.verification == "layer":
                row.verification = "partial"
                row.problem = ("the job did not finish, so this file is not a result")

    if any(row.verification == "failed" for row in outputs) and status == "ok":
        notes.append("an output failed the layer's own checks, so the job is failed")
        status = "failed"

    if _expects_document(handle) and not report.present and status == "ok":
        problems.append(EngineErrorRow(
            errors.RESULT_DOCUMENT_MISSING,
            report.detail or "the engine promised a result document and returned none"))
        notes.append("the engine said ok and its result document is missing, so the "
                     "job counts as failed")
        status = "failed"

    if status == "ok" and not outputs and not report.present:
        problems.append(EngineErrorRow(errors.EMPTY_RESULT,
                                       "no output and no result document came back"))
        status = "failed"

    if status == "ok" and cancel is not None and _is_set(cancel):
        # The person asked it to stop and the engine answered anyway.
        notes.append("cancellation was requested and the engine returned a result; "
                     "the job is reported as cancelled")
        status = "cancelled"
        problems.append(EngineErrorRow(errors.RUN_CANCELLED,
                                       "cancellation was requested before the result "
                                       "arrived"))

    engine_only = [row for row in outputs if row.verification == "engine_only"]
    if engine_only and status == "ok":
        notes.append(f"{len(engine_only)} output(s) are media the layer cannot parse: "
                     f"the engine read them back and the layer did not")

    metrics = {key: envelope_dict(value) or value
               for key, value in (result.get("metrics") or {}).items()}
    return RunOutcome(
        job_id=str(result.get("job_id") or plan.job_id),
        engine_id=str(result.get("engine") or plan.engine_id),
        operation=str(result.get("operation") or plan.operation),
        status=status,
        outputs=outputs,
        metrics=metrics,
        warnings=[str(w) for w in result.get("warnings") or []],
        errors=problems,
        report=report,
        routing=dict(result.get("routing") or {}),
        not_applicable=_pairs(result.get("not_applicable")),
        workspace=workspace,
        duration_ms=elapsed,
        engine_result=result,
        notes=notes,
        started_at=started,
    )


def _shape_problems(result: Mapping) -> list[str]:
    """The result's shape, before anything reads it. A bad one is a failure."""

    problems = []
    outputs = result.get("outputs", [])
    if not isinstance(outputs, (list, tuple)):
        problems.append(f"outputs is a {type(outputs).__name__}, not a list")
    else:
        for position, row in enumerate(outputs):
            if not isinstance(row, Mapping):
                problems.append(f"outputs[{position}] is a {type(row).__name__}")
    metrics = result.get("metrics", {})
    if metrics is not None and not isinstance(metrics, Mapping):
        problems.append(f"metrics is a {type(metrics).__name__}, not a mapping")
    errors = result.get("errors", [])
    if errors is not None and not isinstance(errors, (list, tuple)):
        problems.append(f"errors is a {type(errors).__name__}, not a list")
    report = result.get("report")
    if report is not None and not isinstance(report, (str, Mapping)):
        problems.append(f"report is a {type(report).__name__}")
    warnings = result.get("warnings", [])
    if warnings is not None and not isinstance(warnings, (list, tuple)):
        problems.append(f"warnings is a {type(warnings).__name__}, not a list")
    return problems


def _outputs(rows, workspace: str, handle: EngineHandle) -> tuple[list[Output],
                                                                 list[EngineErrorRow]]:
    outputs: list[Output] = []
    problems: list[EngineErrorRow] = []
    declared = set(handle.info.produced_kinds())
    for row in rows:
        row = dict(row or {})
        path = row.get("path")
        claimed = _int_or_none(row.get("size_bytes"))
        readback = row.get("readback")
        engine_verified = bool(row.get("verified"))
        kind = row.get("kind")
        fmt = str(row.get("format") or "").lower()
        inside = _inside(path, workspace)
        exists = bool(path) and os.path.isfile(str(path))
        actual = os.path.getsize(str(path)) if exists else None
        verification = "layer"
        problem = None

        def fail(code: str, detail: str) -> None:
            nonlocal verification, problem
            verification = "failed"
            problem = detail
            problems.append(EngineErrorRow(code, detail))

        if not path:
            fail(errors.OUTPUT_MISSING, "an output with no path")
        elif not inside:
            fail(errors.OUTPUT_OUTSIDE_WORKSPACE,
                 f"{path!r} is outside this job's working directory")
        elif not exists:
            fail(errors.OUTPUT_MISSING, f"the engine listed {path!r} and no such file "
                                        f"exists")
        elif claimed is not None and actual is not None and claimed != actual:
            fail(errors.OUTPUT_SIZE_MISMATCH,
                 f"{path!r}: engine said {claimed} bytes, file is {actual} bytes")
        elif declared and kind and str(kind) not in declared:
            fail(errors.OUTPUT_KIND_UNKNOWN,
                 f"the engine returned a {kind!r} output and its manifest declares "
                 f"{sorted(declared)}")
        elif not isinstance(readback, str) or not readback.strip():
            fail(errors.OUTPUT_NO_READBACK,
                 f"the engine gave no readback for {os.path.basename(str(path))}")
        else:
            checked, why = _check_content(str(path), str(kind or ""), fmt)
            if checked is False:
                fail(errors.OUTPUT_CONTENT, why)
            elif checked is None:
                verification = "engine_only"
                problem = ("the layer cannot parse this kind of file, so only the "
                           "engine read it back")
        if verification != "failed" and not engine_verified:
            # The engine did not read it back; the layer's checks still stand, but
            # the record must not pretend the engine verified it.
            problem = problem or "the engine did not read this file back"
        outputs.append(Output(
            kind=kind, path=(str(path) if path else None), format=(fmt or None),
            language=row.get("language"), voice=row.get("voice"),
            size_bytes=claimed, verified=(verification == "layer"),
            readback=(readback if isinstance(readback, str) else None),
            engine_verified=engine_verified, problem=problem,
            exists=exists, actual_size=actual, verification=verification,
            inside_workspace=inside,
        ))
    return outputs, problems


def _check_content(path: str, kind: str, fmt: str) -> tuple[bool | None, str]:
    """What the file is, where the layer can tell. None means it cannot tell."""

    name = os.path.basename(path)
    # The format decides when it names one: a report can be json or markdown.
    wants_json = fmt == "json" or (kind in JSON_KINDS and not fmt)
    wants_text = kind == "text" or fmt in TEXT_FORMATS
    if wants_json:
        try:
            with open(path, "r", encoding="utf-8") as handle:
                json.load(handle)
        except (OSError, ValueError, UnicodeDecodeError) as exc:
            return False, f"{name} is not JSON the layer could parse: {exc}"
        return True, ""
    if wants_text:
        try:
            with open(path, "rb") as handle:
                raw = handle.read()
            raw.decode("utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            return False, f"{name} is not UTF-8 text the layer could decode: {exc}"
        return True, ""
    return None, ""


def _report(value, workspace: str, started: float) -> ReportDoc:
    """The engine's own result document: inside this job, and written by it."""

    if value is None:
        return ReportDoc(present=False, kind="none")
    if isinstance(value, Mapping):
        return ReportDoc(present=bool(value), kind="document", value=dict(value),
                         inside_workspace=True, fresh=True)
    if isinstance(value, str):
        path = value if os.path.isabs(value) else os.path.join(workspace, value)
        if not _inside(path, workspace):
            return ReportDoc(present=False, kind="path", path=path,
                             detail=f"the result document at {path!r} is outside this "
                                    f"job's working directory")
        if not os.path.isfile(path):
            return ReportDoc(present=False, kind="path", path=path,
                             detail=f"the result document at {path!r} does not exist")
        try:
            mtime = os.path.getmtime(path)
        except OSError as exc:
            return ReportDoc(present=False, kind="path", path=path, detail=str(exc))
        if mtime < started - 2.0:
            return ReportDoc(present=False, kind="path", path=path,
                             detail=f"the result document at {path!r} was written "
                                    f"before this job started")
        try:
            with open(path, "r", encoding="utf-8") as handle:
                document = json.load(handle)
        except (OSError, ValueError) as exc:
            return ReportDoc(present=False, kind="path", path=path,
                             detail=f"{type(exc).__name__}: {exc}")
        return ReportDoc(present=True, kind="path", path=path, value=document,
                         inside_workspace=True, fresh=True)
    return ReportDoc(present=False, kind="none",
                     detail=f"a report of type {type(value).__name__}")


def _inside(path: str | None, workspace: str) -> bool:
    if not path:
        return False
    root = os.path.normcase(os.path.realpath(workspace))
    target = os.path.normcase(os.path.realpath(str(path)))
    return target == root or target.startswith(root + os.sep)


def _expects_document(handle: EngineHandle) -> bool:
    produced = set(handle.info.produced_kinds())
    return any(kind in produced for kind in DOCUMENT_KINDS)


def _error_rows(node) -> list[Mapping]:
    rows = []
    for row in node or []:
        if isinstance(row, Mapping):
            rows.append(row)
        else:
            rows.append({"code": "engine_error", "detail": str(row)})
    return rows


def _pairs(node) -> list[tuple[str, str]]:
    from .contract import normalize_not_applicable

    return normalize_not_applicable(node)


def _int_or_none(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _is_set(cancel) -> bool:
    if cancel is None:
        return False
    is_set = getattr(cancel, "is_set", None)
    if callable(is_set):
        return bool(is_set())
    return bool(cancel()) if callable(cancel) else bool(cancel)
