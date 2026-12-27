"""Building the job one engine is called with.

The job is the contract's: `{job_id, engine, operation, inputs, options,
outputs_dir}`. Two things need care.

**`inputs`.** A list of `{"kind", "path"}`, which is the shape the contract
settled and the shape all three engines now require: each of them refuses
anything else by name, including a mapping. This used to be a dict subclass that
answered both readings because the field was unsettled; that tolerance became the
defect the engines reject, so it is gone.

**`outputs_dir`.** Every job gets a directory that has never been used, created
by `state.workspace`, so two jobs cannot write over each other's files even when
they share an engine, a job id or a moment in time.
"""

from __future__ import annotations

import os
from typing import Iterable, Mapping

from .model import Plan, Progress, envelope_value


def build_job(plan: Plan, outputs_dir: str) -> dict:
    """The job document for one plan."""

    return {
        "job_id": plan.job_id,
        "engine": plan.engine_id,
        "operation": plan.operation,
        # A plain list of {kind, path}. This used to be a dict subclass that
        # answered both the mapping and the list reading, because the contract
        # did not settle the field; the engines settled it, all three now refuse
        # anything that is not a list, and the tolerant object became the thing
        # they refuse. One shape, the contract's.
        "inputs": [{"kind": str(kind), "path": str(path)}
                   for kind, path in plan.inputs.items()],
        "options": dict(plan.options),
        "outputs_dir": outputs_dir,
    }


def normalize_progress(event: Mapping | None, job_id: str | None = None) -> Progress | None:
    """One progress event from any engine, in one shape.

    One engine reports counts, one reports envelopes in microseconds, one
    reports envelopes with a derived fraction. A number the engine did not state
    stays None.
    """

    if not isinstance(event, Mapping):
        return None
    done = _number(envelope_value(event.get("done")))
    total = _number(envelope_value(event.get("total")))
    fraction = _number(envelope_value(event.get("fraction")))
    if fraction is None and done is not None and total:
        fraction = round(min(1.0, done / total), 4)
    return Progress(
        job_id=(str(event.get("job_id")) if event.get("job_id") else job_id),
        stage=str(event.get("stage") or ""),
        done=done,
        total=total,
        fraction=fraction,
        detail=str(event.get("detail") or ""),
    )


def _number(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def job_workspace(base: str | None, root: str, job_id: str) -> str:
    from . import state

    return state.workspace(base, root, job_id)


def file_size(path: str | None) -> int | None:
    if not path:
        return None
    try:
        return os.path.getsize(path)
    except OSError:
        return None
