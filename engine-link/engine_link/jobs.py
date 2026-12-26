"""Building the job one engine is called with.

The job is the contract's: `{job_id, engine, operation, inputs, options,
outputs_dir}`. Two things need care.

**`inputs`.** The contract does not settle this field's shape. One engine reads
`inputs` as a mapping keyed by input kind (`{"subtitles": path}`), another as a
list of `{"kind", "path"}`, and the third reads either. Rather than branch on the
engine, the layer passes one object that answers both: a mapping keyed by kind
(plus `path` when there is a single input) that iterates as the contract's list
of pairs. Each engine then reads the shape it expects, and a test asserts it.

**`outputs_dir`.** Every job gets a directory that has never been used, created
by `state.workspace`, so two jobs cannot write over each other's files even when
they share an engine, a job id or a moment in time.
"""

from __future__ import annotations

import os
from typing import Iterable, Mapping

from .model import Plan, Progress, envelope_value


class EngineInputs(dict):
    """The job's `inputs`: a mapping keyed by kind that also iterates as pairs.

    `dict` gives `{"kind": path}` and `.get("subtitles")`; `__iter__` gives
    `[{"kind": kind, "path": path}]`, which is what `list(inputs)` in the
    formats engine and `isinstance(inputs, list)` in no engine needs. `path` is
    present only when there is one input, because a single `path` key for two
    inputs would be a lie.
    """

    def __init__(self, pairs: Iterable[tuple[str, str]]):
        rows = [(str(kind), str(path)) for kind, path in pairs]
        super().__init__(rows)
        self._pairs = rows
        if len(rows) == 1:
            super().__setitem__("path", rows[0][1])

    def __iter__(self):
        return iter([{"kind": kind, "path": path} for kind, path in self._pairs])

    def __len__(self) -> int:
        return len(self._pairs)

    def pairs(self) -> list[tuple[str, str]]:
        return list(self._pairs)


def build_job(plan: Plan, outputs_dir: str) -> dict:
    """The job document for one plan."""

    return {
        "job_id": plan.job_id,
        "engine": plan.engine_id,
        "operation": plan.operation,
        "inputs": EngineInputs(list(plan.inputs.items())),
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
