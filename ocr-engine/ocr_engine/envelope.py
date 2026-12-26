"""Contract-shaped numbers.

Every number the documents carry is one of these. `basis` is `measured`,
`derived` or `policy`: a measured number names a record that resolves, a derived
one names what it came from, and a policy number names the rule it follows.
"""
from __future__ import annotations

import datetime

from .const import ENVELOPE_DAYS


def _date(value: str | None = None) -> str:
    return (value or datetime.date.today().isoformat())[:10]


def expiry(at: str | None = None, days: int = ENVELOPE_DAYS) -> str:
    base = datetime.date.fromisoformat(_date(at))
    return (base + datetime.timedelta(days=days)).isoformat()


def measured(value, unit: str, *, sample: str, source: str, sample_ref: str,
             measured_at: str | None = None, days: int = ENVELOPE_DAYS) -> dict:
    at = measured_at or datetime.date.today().isoformat()
    return {"value": value, "unit": unit, "basis": "measured", "measured_at": at,
            "expires_at": expiry(at, days), "sample": sample, "source": source,
            "derived_from": None, "sample_ref": sample_ref}


def derived(value, unit: str, *, derived_from, at: str | None = None,
            days: int = ENVELOPE_DAYS) -> dict:
    sources = list(derived_from) if isinstance(derived_from, (list, tuple)) else [derived_from]
    return {"value": value, "unit": unit, "basis": "derived", "measured_at": None,
            "expires_at": expiry(at, days), "sample": None, "source": None,
            "derived_from": sources, "sample_ref": None}


def policy(value, unit: str, *, rule: str, days: int = ENVELOPE_DAYS) -> dict:
    """A number that comes from a stated rule rather than a measurement."""
    return {"value": value, "unit": unit, "basis": "policy", "measured_at": None,
            "expires_at": expiry(None, days), "sample": None, "source": None,
            "derived_from": [rule], "sample_ref": None}
