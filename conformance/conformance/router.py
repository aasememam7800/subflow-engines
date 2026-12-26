"""The dispatcher the gate tests with.

Given a request and the capability answers of the engines in the run, choose
one and record why, for every candidate. The rules it must not break:

- a cost that is expired, or unknown because too few runs measured it, is never
  used as a number;
- expiry is decided from `expires_at` and the engine's own flags, whichever is
  stricter, so a document that forgets to set `expired` cannot smuggle a stale
  number past the dispatcher;
- a cost measured for another operation or format does not price this request;
- the reason list is a sentence a person can read and a number they can check.
"""
from __future__ import annotations

import datetime


def _now():
    return datetime.datetime.now(datetime.timezone.utc)


def _parse(moment):
    if not moment:
        return None
    try:
        parsed = datetime.datetime.fromisoformat(str(moment).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.timezone.utc)
    return parsed


def cost_state(row: dict, now=None) -> dict:
    """What this cost row may be used for: a number, or nothing."""
    now = now or _now()
    cost = row.get("cost") or {}
    envelope = cost if "value" in cost else None
    if envelope is None:
        for key in ("wall_clock_seconds", "wall_ms_per_unit", "seconds_per_megabyte"):
            if isinstance(cost.get(key), dict) and "value" in cost[key]:
                envelope = cost[key]
                break
    if envelope is None:
        return {"usable": False, "value": None, "why": "no cost envelope"}
    value = envelope.get("value")
    expires = _parse(envelope.get("expires_at"))
    expired_flag = row.get("expired")
    state = row.get("cost_state")
    usable_flag = row.get("usable")
    reasons = []
    if value is None:
        reasons.append("the envelope carries no measured value")
    if expired_flag is True:
        reasons.append("the engine marks the envelope expired")
    if expires is not None and expires < now:
        reasons.append(f"expires_at {envelope.get('expires_at')} is in the past")
    if expires is None:
        reasons.append("the envelope carries no expires_at, so freshness cannot be shown")
    if state not in (None, "current"):
        reasons.append(f"cost_state is {state!r}")
    if usable_flag is False:
        reasons.append("the engine marks the cost unusable")
    if reasons:
        return {"usable": False, "value": None, "why": "; ".join(reasons),
                "expired": expired_flag is True or (expires is not None and expires < now)}
    return {"usable": True, "value": value,
            "why": f"measured {value} {envelope.get('unit')}",
            "expired": False}


def _covers(caps: dict, request: dict) -> tuple:
    """Can this engine serve the request at all, and why not."""
    reasons = []
    operations = [row.get("id") for row in (caps.get("operations") or [])
                  if isinstance(row, dict)]
    if request.get("operation") and operations and request["operation"] not in operations:
        reasons.append(f"does not offer operation {request['operation']!r}")
    languages = caps.get("languages")
    wanted = request.get("language")
    if wanted:
        tags = {row.get("tag") for row in (languages or []) if isinstance(row, dict)}
        if languages is None:
            reasons.append("declares no text languages, so it cannot serve a language request")
        elif tags and wanted not in tags:
            reasons.append(f"does not cover {wanted}")
    return (not reasons), reasons


def route(request: dict, engines: list, mode: str = "correct", now=None) -> dict:
    """Choose an engine for one request, with the reason for every candidate.

    `engines` is a list of {id, capabilities}. `mode="naive"` is the fault
    injection the gate uses to prove this check can fail: it trusts the
    engine's `usable` flag and prices on the first cost row it finds.
    """
    now = now or _now()
    candidates = []
    for engine in engines:
        caps = engine.get("capabilities") or {}
        eligible, why = _covers(caps, request)
        rows = [row for row in (caps.get("costs") or []) if isinstance(row, dict)]
        matching = [row for row in rows
                    if (request.get("operation") in (None, row.get("operation")))
                    and (request.get("format") in (None, row.get("format")))]
        pricing_row = None
        state = {"usable": False, "value": None, "why": "no cost measured for this request"}
        if mode == "naive":
            pricing_row = (matching or rows or [None])[0]
            if pricing_row:
                cost = pricing_row.get("cost") or {}
                envelope = cost if "value" in cost else next(
                    (v for v in cost.values() if isinstance(v, dict) and "value" in v), {})
                state = {"usable": envelope.get("value") is not None,
                         "value": envelope.get("value"),
                         "why": "used the first number it found"}
        else:
            for row in matching:
                state = cost_state(row, now)
                if state["usable"]:
                    pricing_row = row
                    break
            if not matching and rows:
                state = {"usable": False, "value": None,
                         "why": "the engine reports costs, but none measured for this "
                                "operation and format"}
        reasons = list(why)
        if eligible:
            if state["usable"]:
                reasons.append(f"cheapest usable measured cost {state['why']}")
            else:
                reasons.append(f"cost not usable: {state['why']}")
        candidates.append({
            "engine": engine.get("id"),
            "eligible": eligible,
            "estimated_cost": state["value"] if state["usable"] else None,
            "cost_state": "usable" if state["usable"] else "unknown",
            "reasons": reasons,
        })
    usable = [c for c in candidates if c["eligible"] and c["estimated_cost"] is not None]
    capable = [c for c in candidates if c["eligible"]]
    if usable:
        usable.sort(key=lambda c: (c["estimated_cost"], c["engine"] or ""))
        chosen = usable[0]["engine"]
        basis = "declared capability and a usable measured cost"
    elif capable:
        capable.sort(key=lambda c: (c["engine"] or ""))
        chosen = capable[0]["engine"]
        basis = ("declared capability only: no candidate has a usable measured cost, "
                 "so no number is used")
    else:
        chosen = None
        basis = "no candidate declares the capability this request needs"
    for candidate in candidates:
        candidate["chosen"] = candidate["engine"] == chosen
    return {"request": request, "chosen": chosen, "basis": basis,
            "candidates": candidates}
