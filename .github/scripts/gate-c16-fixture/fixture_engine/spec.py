"""Everything the documents are built from. Change one of these and the
manifest must change: that is what the gate proves."""
from __future__ import annotations

import datetime

import fixture_engine as package  # read at call time

ENVELOPE_DAYS = 90
MIN_SAMPLES = 3
# the sample set the cost envelope is computed from: median 20, spread 50
COST_SAMPLES = (10.0, 20.0, 60.0)


def today() -> str:
    return datetime.date.today().isoformat()


def expiry(at: str | None = None, days: int = ENVELOPE_DAYS) -> str:
    base = datetime.date.fromisoformat(at or today())
    return (base + datetime.timedelta(days=days)).isoformat()


def measured(value, unit, sample, ref, source="fixture", at=None,
             days=ENVELOPE_DAYS):
    at = at or today()
    return {"value": value, "unit": unit, "basis": "measured", "measured_at": at,
            "expires_at": expiry(at, days), "sample": sample, "source": source,
            "derived_from": None, "sample_ref": ref}


def policy(value, unit, derived_from, at=None, days=ENVELOPE_DAYS):
    """A number that comes from a stated rule, not a measurement (R1)."""
    return {"value": value, "unit": unit, "basis": "policy", "measured_at": None,
            "expires_at": expiry(at, days), "sample": None, "source": None,
            "derived_from": list(derived_from)}


def derived(value, unit, derived_from, at=None, days=ENVELOPE_DAYS):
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
             "measured_at": today(), "expires_at": expiry(),
             "sample": "output size of one 2 kB job", "source": "gate fixture",
             "derived_from": None,
             "sample_ref": "file:measurements.json#disk-per-minute",
             "range": {"low": 0.01, "high": 0.03}},
        ],
    }
