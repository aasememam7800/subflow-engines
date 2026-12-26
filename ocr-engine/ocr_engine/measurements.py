"""The measurements shipped beside the manifest, and the envelopes built from them."""
from __future__ import annotations

import json
import os
from functools import lru_cache

from . import envelope
from .const import MIN_SAMPLES

MEASUREMENTS_FILE = "measurements.json"


@lru_cache(maxsize=1)
def _document() -> dict:
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), MEASUREMENTS_FILE)
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def record(record_id: str) -> dict:
    try:
        return _document()["records"][record_id]
    except KeyError as exc:
        raise KeyError(f"no measurement record {record_id!r} in {MEASUREMENTS_FILE}") from exc


def values(record_id: str) -> list:
    return [float(v) for v in record(record_id)["values"]]


def median(record_id: str) -> float:
    ordered = sorted(values(record_id))
    middle = len(ordered) // 2
    return (ordered[middle] if len(ordered) % 2 else
            (ordered[middle - 1] + ordered[middle]) / 2)


def sample_ref(record_id: str) -> str:
    return f"file:{MEASUREMENTS_FILE}#{record_id}"


def measured_envelope(record_id: str, unit: str | None = None, *,
                      with_range: bool = False) -> dict:
    rec = record(record_id)
    ordered = sorted(float(v) for v in rec["values"])
    env = envelope.measured(
        median(record_id), unit or rec["unit"],
        sample=f"median of {rec['n']} ok runs: {rec['evidence']}",
        source=MEASUREMENTS_FILE, sample_ref=sample_ref(record_id),
        measured_at=rec["recorded_at"])
    if with_range:
        env["range"] = {"low": ordered[0], "high": ordered[-1]}
    return env


def cost_row(record_id: str, *, operation: str, format: str | None, intent: str,
             codecs, note: str, unit: str | None = None) -> dict:
    """One costs[] entry: one envelope, its tolerance, and its sample set."""
    rec = record(record_id)
    ordered = sorted(float(v) for v in rec["values"])
    spread = ordered[-1] - ordered[0]
    cost = measured_envelope(record_id, unit, with_range=True)
    tolerance = envelope.derived(round(spread * 0.5, 1), cost["unit"],
                                 derived_from=[f"half the {spread:g} spread of {record_id}"])
    samples = envelope.measured(
        rec["n"], "ok runs", sample=f"the sample set behind {record_id}",
        source=MEASUREMENTS_FILE, sample_ref=sample_ref(record_id),
        measured_at=rec["recorded_at"])
    samples["values"] = ordered
    enough = rec["n"] >= MIN_SAMPLES
    return {
        "operation": operation,
        "format": format,
        "intent": intent,
        "codecs": codecs,
        "cost": cost,
        "expired": False,
        "usable": enough,
        "cost_state": "current" if enough else "unknown",
        "note": note,
        "tolerance": tolerance,
        "samples": samples,
    }
