"""One run call, and the result treated as the only truth — checked by the layer.

An engine returning a convincing dictionary is not evidence. The layer makes the
checks it can make itself and says plainly which ones it could not:

- every output file is inside this job's workspace, is a regular file, is the
  size the engine claimed, and its kind is a file kind the manifest declares;
- the file is opened through one descriptor, and the bytes that descriptor
  returned are the bytes the verdict is about: they are hashed, and the name is
  re-checked against the same file afterwards, so a file swapped under the
  layer is caught rather than believed. The digest goes into the record as
  `layer_digest` so the app can confirm the file it opens later is the one the
  layer checked;
- the engine's readback sentence is present;
- what the file is can be checked for text and JSON, so those bytes are decoded
  and parsed;
- a media file cannot be parsed here, so it is marked `engine_only`: the engine
  read it back, the layer did not, and the record says so.

Two verdicts, not one. `RunOutcome.verified` is true only when the engine said
ok, every output passed the layer's own checks, and the result document the
manifest promises is present, inside the workspace and written by this job.
`RunOutcome.conforming` is the contract 1.2 answer — output slots and file kinds
— and is false whenever there is a finding, and false when there is no result to
judge. The engine's own claim is kept beside them as `engine_verified`, never
merged into either.

The call itself runs in a child process (`worker.py`) so a deadline and a
cancellation are the layer's to enforce: an engine that ignores both is stopped
and reported, not waited for. A deadline of zero seconds is refused by name
rather than read as "no deadline".
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
import time
from typing import Any, Mapping

from . import contract, errors, jobs, worker
from .contract import DOCUMENT_KINDS, FILE_KINDS
from .errors import EngineLinkError
from .loader import EngineHandle
from .model import (EngineErrorRow, Output, Plan, ReportDoc, RunOutcome,
                    envelope_dict)

STATUSES = ("ok", "failed", "cancelled")
# The layer's own reading of a file, for the kinds it can parse. These are not
# contract rules: a format that names itself is parsed as that format.
TEXT_FORMATS = {"txt", "srt", "vtt", "webvtt", "ass", "ssa", "ttml", "dfxp", "md"}
JSON_KINDS = {"structured", "report"}


def execute(handle: EngineHandle, plan: Plan, state_root: str, progress=None,
            cancel=None, timeout: float | None = None,
            slot_rule: str = "report") -> RunOutcome:
    """Run one plan on one engine and return the outcome the app can show.

    There is one path: the job is built and run in a child process the layer
    owns, so the deadline and the cancellation are the layer's to enforce. There
    is no in-process branch to disagree with it.
    """

    started = time.time()
    refusal = _timeout_problem(timeout)
    if refusal:
        # Nothing is created for a deadline that is not a deadline.
        return _failed(plan, "", 0.0, errors.RUN_TIMEOUT_INVALID, refusal, started)

    workspace = jobs.job_workspace(plan.output_base, state_root, plan.job_id)
    job = jobs.build_job(plan, workspace)

    def relay(event):
        if progress is None:
            return
        normalized = jobs.normalize_progress(event, plan.job_id)
        if normalized is not None:
            progress(normalized)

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
                         started=started, cancel=cancel, slot_rule=slot_rule)
    if kind == "timeout":
        return _failed(plan, workspace, elapsed, errors.RUN_TIMED_OUT,
                       f"the engine passed its {outcome.get('limit')}s limit and was "
                       f"stopped after {outcome.get('elapsed')}s", started)
    if kind == "timeout_invalid":
        return _failed(plan, workspace, elapsed, errors.RUN_TIMEOUT_INVALID,
                       str(outcome.get("detail") or "the deadline was not a deadline"),
                       started)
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


def _timeout_problem(timeout) -> str:
    """Why this deadline cannot be run, or an empty string when it can.

    `timeout=0` used to mean "no deadline" by accident of a truthiness test. A
    caller who passes zero means "do not wait", and running for ever instead is
    the opposite of what they asked for, so it is a refusal with a name.
    """

    if timeout is None:
        return ""
    try:
        seconds = float(timeout)
    except (TypeError, ValueError):
        return (f"a deadline of {timeout!r} is not a number of seconds: pass a "
                f"positive number, or None for no deadline")
    if seconds != seconds or seconds <= 0:
        return (f"a deadline of {timeout!r} seconds is not a deadline: pass a "
                f"positive number, or None for no deadline")
    return ""


def _failed(plan: Plan, workspace: str, elapsed: float, code: str, detail: str,
            started: float, status: str = "failed") -> RunOutcome:
    return RunOutcome(
        job_id=plan.job_id, engine_id=plan.engine_id, operation=plan.operation,
        status=status, outputs=[], metrics={}, warnings=[],
        errors=[EngineErrorRow(code, detail,
                               source=("engine" if code == errors.RUN_RAISED
                                       else "layer"))],
        report=ReportDoc(present=False, kind="none", detail=detail),
        routing={}, not_applicable=[], workspace=workspace, duration_ms=elapsed,
        engine_result={}, notes=["the engine did not return a result the layer could "
                                 "use"], started_at=started,
        # No result, so the contract rules were never assessed. `None` says that;
        # an empty list would say "assessed and clean".
        conformance=None, workspace_created=bool(workspace))


def interpret(raw: Any, handle: EngineHandle, plan: Plan, workspace: str,
              elapsed: float, started: float | None = None,
              cancel=None, notes: list[str] | None = None,
              slot_rule: str = "report") -> RunOutcome:
    """Turn one engine result into the app's outcome, checking every claim."""

    notes = list(notes or [])
    started = started if started is not None else time.time()
    try:
        return _interpret(raw, handle, plan, workspace, elapsed, started, cancel, notes,
                          slot_rule)
    except Exception as exc:                    # a malformed result is a failure
        return _failed(plan, workspace, elapsed, errors.RESULT_INVALID,
                       f"the result could not be read: {type(exc).__name__}: {exc}",
                       started)


def _interpret(raw: Any, handle: EngineHandle, plan: Plan, workspace: str,
               elapsed: float, started: float, cancel, notes: list[str],
               slot_rule: str = "report") -> RunOutcome:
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

    # The job's identity is the plan's. An engine that writes another job's id
    # into its document does not get to rename the job the app is holding.
    for field_name, ours in (("job_id", plan.job_id), ("engine", plan.engine_id),
                             ("operation", plan.operation)):
        claimed = result.get(field_name)
        if claimed is not None and str(claimed) != str(ours):
            notes.append(f"the engine's document calls this {field_name} "
                         f"{claimed!r}; the layer ran {ours!r} and the record uses "
                         f"the layer's")

    outputs, output_problems = _outputs(result.get("outputs") or [], workspace,
                                        handle)
    problems.extend(output_problems)
    report = _report(result.get("report"), workspace, started)
    problems.extend(EngineErrorRow(str(row.get("code") or "engine_error"),
                                   str(row.get("detail") or ""), source="engine")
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

    own_failure = False
    if any(row.verification == "failed" for row in outputs) and status == "ok":
        notes.append("an output failed the layer's own checks, so the job is failed")
        status = "failed"
        own_failure = True

    # The document finding is not conditional on the job still being ok: a file
    # the layer failed and a result document the engine never wrote are two
    # separate things wrong with one job, and reporting only the first made the
    # second an absence. When the engine itself reported the failure, the
    # document is not a second finding - the engine's own failure is the finding.
    if _expects_document(handle) and not report.present and (status == "ok"
                                                             or own_failure):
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

    conformance = _conformance_problems(outputs)
    if getattr(handle, "contract_unknown", False):
        # The rules this function checks are contract 1.3 and 1.4's rules. An
        # engine that declares a contract this layer does not read has not said
        # these are its rules, so the verdict is not "clean" and not "failed": it
        # is not assessed, and `None` is how the record says that.
        notes.append(
            f"the contract rules were not assessed: this engine declares contract "
            f"{handle.info.contract_version}, which the layer does not read")
        conformance = None
    if conformance and slot_rule == "enforce" and status == "ok":
        problems.extend(conformance)
        status = "failed"
        notes.append("the outputs break the contract's output rules and the layer is "
                     "set to enforce them, so the job is failed")
    elif conformance:
        notes.append("the outputs break the contract's output rules; the record says "
                     "which, and the engine needs to meet them")

    metrics = {key: envelope_dict(value) or value
               for key, value in (result.get("metrics") or {}).items()}
    return RunOutcome(
        job_id=plan.job_id,
        engine_id=plan.engine_id,
        operation=plan.operation,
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
        conformance=conformance,
        workspace_created=True,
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
        if isinstance(path, str) and path and not os.path.isabs(path):
            # An engine may name an output relative to the outputs_dir it was
            # given; join it there before anything looks at it, so the check is
            # about the file the engine meant and not about the app's cwd.
            path = os.path.join(workspace, path)
        claimed = _int_or_none(row.get("size_bytes"))
        readback = row.get("readback")
        claim = row.get("verified")
        kind = row.get("kind")
        fmt = str(row.get("format") or "").lower()
        primary, primary_problem = _primary(row)
        inside = _inside(path, workspace)
        info = _stat(str(path)) if path else None
        exists = info is not None
        actual = info.st_size if info is not None else None
        verification = "layer"
        problem = None
        digest = None
        name_check = None
        read_attempts = 1

        def fail(code: str, detail: str) -> None:
            nonlocal verification, problem
            verification = "failed"
            problem = detail
            problems.append(EngineErrorRow(code, detail))

        # After `fail` exists: a claim that is not a boolean is a finding, and the
        # finding is recorded the same way every other output problem is.
        engine_verified = _declared_verified(claim, fail)

        if not path:
            fail(errors.OUTPUT_MISSING, "an output with no path")
        elif not inside:
            fail(errors.OUTPUT_OUTSIDE_WORKSPACE,
                 f"{errors.shown_path(path)} is outside this job's working directory")
        elif info is None:
            fail(errors.OUTPUT_MISSING,
                 f"the engine listed {errors.shown_path(path)} and no such "
                 f"file exists")
        elif not stat.S_ISREG(info.st_mode):
            fail(errors.OUTPUT_NOT_REGULAR,
                 f"{errors.shown_path(path)} is not a regular file")
        elif claimed is not None and actual is not None and claimed != actual:
            fail(errors.OUTPUT_SIZE_MISMATCH,
                 f"{errors.shown_path(path)}: engine said {claimed} bytes, file "
                 f"is {actual} bytes")
        elif not _kind_is_declared(kind, declared):
            fail(errors.OUTPUT_KIND_UNKNOWN,
                 f"the engine returned a {kind!r} output and its manifest declares "
                 f"{sorted(declared)}")
        elif not isinstance(readback, str) or not readback.strip():
            fail(errors.OUTPUT_NO_READBACK,
                 f"the engine gave no readback for {os.path.basename(str(path))}")
        else:
            # One descriptor, and the bytes it returned are what is judged.
            wants_parse = _wants_parse(str(kind or ""), fmt)
            read, data = _read_descriptor(str(path), parse=wants_parse)
            digest = read.get("digest")
            name_check = read.get("name_check")
            read_attempts = read.get("attempts", 1)
            if read["state"] != "ok":
                fail(_read_code(read["state"]),
                     f"{os.path.basename(str(path))}: {read['why']}")
            elif read["size"] != actual:
                # Two observations of the size: the one taken when the layer first
                # looked at the name, and the bytes it then read. They disagree, so
                # the file moved between them - its own condition, not a replacement
                # detected during the read.
                fail(errors.OUTPUT_SIZE_CHANGED,
                     f"{os.path.basename(str(path))}: the file was {actual} bytes when "
                     f"the layer looked and {read['size']} bytes when it read it")
            else:
                checked, why = _check_bytes(os.path.basename(str(path)),
                                            str(kind or ""), fmt, data)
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
            primary=primary,
            slot=((kind, row.get("language")) if kind else None),
            language=row.get("language"), voice=row.get("voice"),
            size_bytes=claimed, verified=(verification == "layer"),
            readback=(readback if isinstance(readback, str) else None),
            engine_verified=engine_verified, problem=problem,
            exists=exists, actual_size=actual, verification=verification,
            inside_workspace=inside, primary_problem=primary_problem,
            layer_digest=digest, name_check=name_check,
            read_attempts=read_attempts,
        ))
    return outputs, problems


def _primary(row: Mapping) -> tuple[bool | None, str | None]:
    """The `primary` marker: a JSON boolean, or a finding that says what came.

    An absent field means "not marked" and the slot rule reports it as a slot
    with no primary. Anything present that is not a boolean — `null`, `1`,
    `"true"`, `"yes"` — is a value the layer cannot read as a yes or a no, and
    it is a type finding rather than a missing one: the engine did write
    something, and what it wrote is not what the contract asks for. Guessing
    which one it meant is exactly what the slot rule exists to stop, and the
    gate names the same defect the same way.
    """

    if "primary" not in row:
        return None, None
    value = row.get("primary")
    if isinstance(value, bool):
        return value, None
    return None, (f"primary is {value!r}, a {type(value).__name__}, not a JSON "
                  f"boolean; contract 1.2 requires true or false")


def _kind_is_declared(kind, declared: set) -> bool:
    """Check two of two: the operation's manifest declares this kind."""

    return not (declared and kind and str(kind) not in declared)


def _kind_is_a_file_kind(kind) -> bool:
    """Check one of two: the kind is one of contract 1.2's six file kinds.

    Separate from the manifest check on purpose. "The manifest declares it" and
    "it is a file kind at all" are different assertions, and an engine can pass
    either one alone: formats-engine declares `media`, and TTS declares `report`.
    """

    return contract.is_file_kind(kind)


def _conformance_problems(outputs: list[Output]) -> list[EngineErrorRow]:
    """Contract 1.2's output rules, as findings a person can read.

    Three assertions, kept apart so a reader can tell which one failed:

    1. every file output has a kind, and that kind is one of the six file kinds
       (`report` and `media` are not among them);
    2. `primary` is a JSON boolean, not `1` or `"true"`;
    3. a slot — one `(kind, language)` — has exactly one primary, and every
       other file in it is a different format of that primary. Two primaries,
       none, or two alternates of one format all leave the app guessing.
    """

    problems: list[EngineErrorRow] = []
    typed: set[tuple] = set()
    for output in outputs:
        name = output.file_name or "an output"
        if not output.kind:
            problems.append(EngineErrorRow(
                errors.OUTPUT_KIND_MISSING,
                f"{name} has no kind; contract 1.2 requires one of "
                f"{', '.join(FILE_KINDS)}"))
        elif not _kind_is_a_file_kind(output.kind):
            problems.append(EngineErrorRow(
                errors.OUTPUT_KIND_NOT_A_FILE_KIND,
                f"{name} is a file output of kind {output.kind!r}; a file output's "
                f"kind is one of {', '.join(FILE_KINDS)}"))
        if output.primary_problem:
            problems.append(EngineErrorRow(errors.SLOT_PRIMARY_TYPE,
                                           f"{name}: {output.primary_problem}"))
            typed.add((output.kind, output.language))

    # An output the layer has just failed is not one the app can be told to
    # show, so it is not part of a slot question: reporting "no primary file"
    # for a slot whose only file failed to read turned one read failure into a
    # conformance finding as well, and pointed a reader at the wrong defect.
    showable = [row for row in outputs if row.verification != "failed"]
    slots: dict[tuple, list[Output]] = {}
    for output in showable:
        if not output.kind:
            continue
        slots.setdefault((output.kind, output.language), []).append(output)
    for slot, rows in slots.items():
        if slot in typed:
            # The type finding above is this slot's finding; saying "no primary"
            # as well would report one defect twice and point at the wrong one.
            continue
        primaries = [row for row in rows if row.primary is True]
        if not primaries:
            problems.append(EngineErrorRow(
                errors.SLOT_NO_PRIMARY,
                f"slot {slot[0]}/{slot[1] or '-'} has no primary file, so the app "
                f"cannot tell which one to show"))
        elif len(primaries) > 1:
            problems.append(EngineErrorRow(
                errors.SLOT_TWO_PRIMARIES,
                f"slot {slot[0]}/{slot[1] or '-'} has {len(primaries)} primary files"))
        else:
            primary = primaries[0]
            formats = [row.format for row in rows if row is not primary]
            if primary.format in formats:
                problems.append(EngineErrorRow(
                    errors.SLOT_DUPLICATE_FORMAT,
                    f"slot {slot[0]}/{slot[1] or '-'} has an alternate with the "
                    f"primary's own format {primary.format!r}"))
            seen = set()
            for fmt in formats:
                if fmt in seen:
                    problems.append(EngineErrorRow(
                        errors.SLOT_DUPLICATE_FORMAT,
                        f"slot {slot[0]}/{slot[1] or '-'} has two alternates in "
                        f"format {fmt!r}"))
                    break
                seen.add(fmt)
    return problems


def _wants_parse(kind: str, fmt: str) -> bool:
    return _parse_kind(kind, fmt) is not None


def _parse_kind(kind: str, fmt: str) -> str | None:
    """`json`, `text`, or None when the layer cannot say what is inside."""

    # The format decides when it names one: a report can be json or markdown.
    if fmt == "json" or (kind in JSON_KINDS and not fmt):
        return "json"
    if kind == "text" or fmt in TEXT_FORMATS:
        return "text"
    return None


def _check_bytes(name: str, kind: str, fmt: str, data: bytes | None) -> tuple[bool | None, str]:
    """What the bytes are, where the layer can tell. None means it cannot tell."""

    wanted = _parse_kind(kind, fmt)
    if wanted is None:
        return None, ""
    if data is None:
        return False, f"{name}: the layer read no bytes to check"
    if wanted == "json":
        try:
            json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            return False, f"{name} is not JSON the layer could parse: {exc}"
        return True, ""
    try:
        data.decode("utf-8")
    except UnicodeDecodeError as exc:
        return False, f"{name} is not UTF-8 text the layer could decode: {exc}"
    return True, ""


def _declared_verified(value, fail) -> bool:
    """The engine's own `verified` claim, read as a boolean or refused as a defect.

    `bool("true")` and `bool("false")` are both True, so a coercion here would
    take an engine's "no" for a "yes" and put it in the record as its claim. A
    value that is not a JSON boolean is a finding, and the claim is not taken.
    """

    if value is None:
        return False
    if isinstance(value, bool):
        return value
    fail(errors.OUTPUT_VERIFIED_NOT_BOOLEAN,
         f"verified is {value!r}, a {type(value).__name__}, not a JSON boolean; the "
         f"engine's claim is not taken")
    return False


def _read_code(state: str) -> str:
    return {
        "missing": errors.OUTPUT_MISSING,
        "not_regular": errors.OUTPUT_NOT_REGULAR,
        "size_changed": errors.OUTPUT_SIZE_CHANGED,
        "identity_changed": errors.OUTPUT_IDENTITY_CHANGED,
        "digest_changed": errors.OUTPUT_DIGEST_CHANGED,
        "name_unchecked": errors.OUTPUT_NAME_UNCHECKED,
        "name_unreadable": errors.OUTPUT_NAME_UNREADABLE,
        "never_settled": errors.OUTPUT_NEVER_SETTLED,
        "unreadable": errors.OUTPUT_CONTENT,
    }.get(state, errors.OUTPUT_CONTENT)


# A file an engine wrote by renaming a finished one into place is written the
# right way. On Windows that rename gives the name a new file identity, so a read
# that straddles it sees the file change, and failing the job for that would make
# the correct way to write look like a defect. So a read that sees a change is
# taken again, bounded, and the record says how many reads it took.
# Windows opens a descriptor in text mode unless it is told otherwise, and a
# text-mode descriptor translates CRLF to LF on input and treats 0x1A as end of
# file. A read through one would return fewer bytes than the file holds, so the
# size check would fire on every attempt and no output written with Windows line
# endings - every subtitle, every text or JSON file - could ever be read. Python
# says the same of `os.open`: "on Windows adding O_BINARY is needed to open files
# in binary mode". POSIX has no such mode and defines no such flag, so this is 0
# there and the descriptor was already binary.
BINARY_DESCRIPTOR = getattr(os, "O_BINARY", 0)

READ_ATTEMPTS = 3
SETTLE_PAUSE = 0.05
# The states that mean "the name moved under the read" rather than "the file is
# not there" or "it is not a file": only these are worth taking again.
CHANGED_STATES = ("size_changed", "identity_changed", "digest_changed",
                  "name_unchecked", "name_unreadable")


def _read_descriptor(path: str, parse: bool,
                     attempts: int = READ_ATTEMPTS) -> tuple[dict, bytes | None]:
    """Read a file that may still be settling, and say what happened.

    The retry cannot hide a replacement: it stops after `attempts`, a file that
    changes on every read is `never_settled` and fails the job, and the attempt
    count travels in the record so a read that had to be taken twice is visible
    rather than silent.
    """

    last = None
    for attempt in range(1, attempts + 1):
        out, body = _read_once(path, parse)
        out["attempts"] = attempt
        if out["state"] not in CHANGED_STATES:
            return out, body
        last = (out, body)
        if attempt < attempts:
            time.sleep(SETTLE_PAUSE)
    out, body = last
    out.update(state="never_settled",
               why=(f"the file could not be read consistently on any of {attempts} "
                    f"reads; the last one was {out['state']}: {out['why']}"))
    return out, body


def _read_once(path: str, parse: bool) -> tuple[dict, bytes | None]:
    """One read through one descriptor, and what the name looked like afterwards.

    Checking a name and then opening it leaves a window: between the two, the
    name can point somewhere else. So the layer opens first, asks the descriptor
    what it is (`fstat`), reads the bytes from it, hashes them, and only then
    re-checks the name. What comes back is the size, the digest and - when the
    caller will parse them - the bytes, all from the same open file.
    """

    out: dict = {"state": "missing", "why": "", "size": None, "digest": None}
    target = os.path.realpath(path)
    try:
        descriptor = os.open(target, os.O_RDONLY | BINARY_DESCRIPTOR)
    except OSError as exc:
        out["why"] = str(exc.strerror or exc)
        return out, None
    digest = hashlib.sha256()
    chunks: list[bytes] = []
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode):
            out.update(state="not_regular", why="it is not a regular file")
            return out, None
        size = 0
        while True:
            block = os.read(descriptor, 1 << 20)
            if not block:
                break
            size += len(block)
            digest.update(block)
            if parse:
                chunks.append(block)
    except OSError as exc:
        out.update(state="unreadable", why=str(exc.strerror or exc))
        return out, None
    finally:
        os.close(descriptor)
    out.update(state="ok", size=size, digest=digest.hexdigest())
    body = b"".join(chunks) if parse else None
    # Two different findings, kept apart. "The name now points at another file"
    # and "the platform would not tell me where the name points" are not the
    # same answer and must not share a message. On POSIX `fstat` and `stat` both
    # carry the file index and comparing it settles the question. On Windows
    # `os.stat` on a path can come back from `_wstat` with `st_ino` left at 0 -
    # what happens past the 260-character path limit - while `fstat` on the
    # descriptor has the real value, so comparing the two fired on files nobody
    # had touched and reported the layer's own read as a replacement. Where the
    # index is unavailable the layer pays for a second read of the name and
    # compares digests: the verdict stays about the bytes, and `name_check` says
    # which question was answered. CONTRACT states what the second read covers.
    try:
        after = os.stat(target)
    except OSError as exc:
        after = None
        out["name_checked"] = str(exc.strerror or exc)
    if after is None:
        # Not "replaced": the layer could not look. A sharing violation from a
        # scanner holding the file for a moment lands here, and so does a file
        # deleted under the read; only the errno says which, so the detail
        # carries it rather than inventing a verdict.
        out.update(state="name_unchecked",
                   why=("the name could not be checked again: "
                        f"{out.get('name_checked') or 'no reason given'}"))
        return out, body
    here, there = _identity(info), _identity(after)
    indexed = here is not None and there is not None
    # Identity first, then size, then digest. A file renamed into place has a new
    # identity and very often a new size as well, so both conditions hold; naming
    # the size would send the next reader looking for a write that ran long
    # instead of a name that moved. The conditions that also held are named in
    # the detail rather than dropped, so the order costs nothing but the verdict.
    if indexed:
        out["name_check"] = "identity"
        if here != there:
            why = (f"the name now points at file {there} and the descriptor was "
                   f"file {here}")
            if after.st_size != size:
                why += (f"; it also holds {after.st_size} bytes and {size} were "
                        f"read")
            out.update(state="identity_changed", why=why)
            return out, body
    if after.st_size != size:
        why = f"the name now holds {after.st_size} bytes and {size} were read"
        if not indexed:
            why += ("; the name was not hashed again, because its size already "
                    "disagrees")
        out.update(state="size_changed", why=why)
        return out, body
    if indexed:
        return out, body
    out["name_check"] = "digest"
    again = _hash_name(target)
    if again is None:
        # The name would not open again. That is not evidence the file changed:
        # it is the layer saying it could not finish the check, which on Windows
        # is what a scanner holding the file for a moment looks like. The two
        # answers get their own states so a person can tell them apart.
        out.update(state="name_unreadable",
                   why="the file could not be read again through its name, so the "
                       "layer cannot say whether it is the file it read")
    elif again != out["digest"]:
        out.update(state="digest_changed",
                   why=(f"the name hashes to {again[:12]} and the bytes read hash to "
                        f"{out['digest'][:12]}"))
    return out, body


def _identity(info) -> tuple | None:
    """The file index a stat result carries, where the platform reports one."""

    device = getattr(info, "st_dev", 0) or 0
    inode = getattr(info, "st_ino", 0) or 0
    return (device, inode) if device and inode else None


def _hash_name(path: str) -> str | None:
    """The sha256 of the bytes the name holds now, or None if it will not open."""

    digest = hashlib.sha256()
    try:
        with open(path, "rb") as handle:
            while True:
                block = handle.read(1 << 20)
                if not block:
                    break
                digest.update(block)
    except OSError:
        return None
    return digest.hexdigest()


def _stat(path: str):
    try:
        return os.stat(path)
    except OSError:
        return None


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
                             detail=f"the result document at "
                                    f"{errors.shown_path(path)} is outside "
                                    f"this job's working directory")
        info = _stat(path)
        if info is None:
            return ReportDoc(present=False, kind="path", path=path,
                             detail=f"the result document at "
                                    f"{errors.shown_path(path)} does not exist")
        if not stat.S_ISREG(info.st_mode):
            return ReportDoc(present=False, kind="path", path=path,
                             detail=f"the result document at "
                                    f"{errors.shown_path(path)} is not a "
                                    f"regular file")
        if info.st_mtime < started - 2.0:
            return ReportDoc(present=False, kind="path", path=path,
                             detail=f"the result document at "
                                    f"{errors.shown_path(path)} was written "
                                    f"before this job started")
        read, data = _read_descriptor(path, parse=True)
        if read["state"] != "ok":
            return ReportDoc(present=False, kind="path", path=path,
                             detail=f"the result document at "
                                    f"{errors.shown_path(path)}: "
                                    f"{read['why']}")
        try:
            document = json.loads((data or b"").decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            return ReportDoc(present=False, kind="path", path=path,
                             detail=f"{type(exc).__name__}: {exc}")
        return ReportDoc(present=True, kind="path", path=path, value=document,
                         inside_workspace=True, fresh=True, digest=read["digest"])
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
