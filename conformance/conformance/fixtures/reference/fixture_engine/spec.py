"""Everything the documents are built from. Change one of these and the
manifest must change: that is what the gate proves."""
from __future__ import annotations

import datetime
import json
import os

import fixture_engine as package  # read at call time

ENVELOPE_DAYS = 90
# The day this fixture's own evidence was taken. A fixture that reads the wall
# clock is a coin flip: the same tree would produce a different document every
# day, and the gate's regeneration comparison would be about the runner's date
# rather than about this code.
BUILD_DAY = "2026-12-26"
MEASUREMENTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "measurements.json")
MIN_SAMPLES = 3
# the sample set the cost envelope is computed from: median 20, spread 50
COST_SAMPLES = (10.0, 20.0, 60.0)


def today() -> str:
    return datetime.date.today().isoformat()


def recorded_at(ref) -> str | None:
    """The day the record a `file:` sample_ref names was actually measured.

    A document that stamps a measurement with the day it was built claims work
    it did not do. That is the defect the gate's c22 exists to catch, and the
    fixture the gate is proved on must not carry it.
    """
    if not isinstance(ref, str) or not ref.startswith("file:"):
        return None
    path, _, record = ref[len("file:"):].partition("#")
    candidate = os.path.join(os.path.dirname(MEASUREMENTS), path)
    if not os.path.exists(candidate):
        return None
    try:
        with open(candidate, "r", encoding="utf-8") as handle:
            doc = json.load(handle)
    except (OSError, ValueError):
        return None
    for row in doc.get("records") or []:
        if str(row.get("id")) == record:
            value = row.get("recorded_at")
            return str(value)[:10] if value else None
    return None


def expiry(at: str | None = None, days: int = ENVELOPE_DAYS) -> str:
    base = datetime.date.fromisoformat(at or today())
    return (base + datetime.timedelta(days=days)).isoformat()


def measured(value, unit, sample, ref, source="fixture", at=None,
             days=ENVELOPE_DAYS):
    at = at or recorded_at(ref) or today()
    return {"value": value, "unit": unit, "basis": "measured", "measured_at": at,
            "expires_at": expiry(at, days), "sample": sample, "source": source,
            "derived_from": None, "sample_ref": ref}


def policy(value, unit, derived_from, at=None, days=ENVELOPE_DAYS):
    """A number that comes from a stated rule, not a measurement (R1)."""
    at = at or BUILD_DAY
    return {"value": value, "unit": unit, "basis": "policy", "measured_at": None,
            "expires_at": expiry(at, days), "sample": None, "source": None,
            "derived_from": list(derived_from)}


def derived(value, unit, derived_from, at=None, days=ENVELOPE_DAYS):
    at = at or BUILD_DAY
    return {"value": value, "unit": unit, "basis": "derived", "measured_at": None,
            "expires_at": expiry(at, days), "sample": None, "source": None,
            "derived_from": list(derived_from)}


def version() -> str:
    """Read at call time, so a change to the package's VERSION is visible."""
    return package.VERSION


def cost_envelope(values=None):
    values = sorted(values or COST_SAMPLES)
    middle = len(values) // 2
    median = (values[middle] if len(values) % 2 else
              (values[middle - 1] + values[middle]) / 2)
    envelope = measured(median, "ms per job",
                        f"median of {len(values)} ok runs",
                        "state:costs.transform.txt", source="gate fixture")
    envelope["range"] = {"low": values[0], "high": values[-1]}
    return envelope


def cost_entry(values=None):
    values = list(values or COST_SAMPLES)
    envelope = cost_envelope(values)
    spread = envelope["range"]["high"] - envelope["range"]["low"]
    tolerance = derived(round(spread * 0.5, 1), "ms per job",
                        [f"50% of the {spread} ms spread"])
    samples = measured(len(values), "ok runs", "the sample set behind this envelope",
                       "state:costs.transform.txt")
    samples["values"] = list(values)
    enough = len(values) >= MIN_SAMPLES
    return {
        "operation": "transform",
        "format": "txt",
        "intent": "text",
        "codecs": None,
        "cost": envelope,
        "expired": False,
        "usable": enough,
        "cost_state": "current" if enough else "unknown",
        "note": (f"median of {len(values)} ok runs, range "
                 f"{envelope['range']['low']} to {envelope['range']['high']} ms per job"),
        "tolerance": tolerance,
        "samples": samples,
        # R5: other dimensions of the same measurement, each its own envelope
        "secondary_costs": [
            {"value": 0.02, "unit": "MB per job", "basis": "measured",
             "measured_at": recorded_at("file:measurements.json#disk-per-minute")
                             or BUILD_DAY,
             "expires_at": expiry(recorded_at("file:measurements.json#disk-per-minute")
                                  or BUILD_DAY),
             "sample": "output size of one 2 kB job", "source": "gate fixture",
             "derived_from": None,
             "sample_ref": "file:measurements.json#disk-per-minute",
             "range": {"low": 0.01, "high": 0.03}},
        ],
    }
