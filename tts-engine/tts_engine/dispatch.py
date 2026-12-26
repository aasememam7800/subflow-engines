"""Reference dispatcher: choose an engine by declared capability and measured cost.

It reads manifests and capability answers only; it never imports an engine, so
the pieces stay separate and share the contract, not code.
"""
from __future__ import annotations

from typing import Dict, Iterable, List, Optional


def _covers(capability: dict, language: str) -> bool:
    want = (language or "").lower().replace("_", "-")
    for entry in capability.get("languages", []):
        tag = str(entry.get("tag", "")).lower()
        if tag == want or want.startswith(tag + "-") or tag.startswith(want + "-"):
            return True
    return False


def _cost(capability: dict, operation: str, fmt: Optional[str]) -> Optional[dict]:
    candidates = [c for c in capability.get("costs", []) if c.get("operation") == operation]
    if fmt:
        exact = [c for c in candidates if c.get("format") == fmt]
        if exact:
            return exact[0]
    return candidates[0] if candidates else None


def dispatch(job: dict, manifests: Iterable[dict],
             capabilities: Dict[str, dict],
             available_keys: Iterable[str] = ()) -> dict:
    """Pick an engine for a job and say why, in words a person can check."""
    operation = job.get("operation")
    languages = job.get("languages") or []
    keys = set(available_keys)
    candidates: List[dict] = []
    for manifest in manifests:
        engine_id = manifest.get("id")
        capability = capabilities.get(engine_id) or {}
        reasons: List[str] = []
        eligible = True

        ops = {o.get("id") for o in manifest.get("operations", [])}
        if operation not in ops:
            eligible = False
            reasons.append(f"does not offer {operation}")
        for language in languages:
            if not _covers(capability, language):
                eligible = False
                reasons.append(f"does not cover {language}")
        needs_key = any(p.get("needs_key") and p.get("id") not in keys
                        for p in manifest.get("providers", []))
        if needs_key:
            eligible = False
            reasons.append("needs a key the user has not supplied")

        cost = _cost(capability, operation, job.get("format"))
        units = float(job.get("units") or 1.0)
        estimate = None
        if cost:
            raw = cost.get("cost") or {}
            per_unit = raw.get("value") if isinstance(raw, dict) else raw
            basis = raw.get("basis") if isinstance(raw, dict) else "unmarked"
            estimate = round(float(per_unit or 0) * units, 1)
            reasons.append(f"{basis} {per_unit} {raw.get('unit') or 'ms per unit'}")
        else:
            reasons.append("no measured cost yet")
        if eligible and not languages:
            reasons.append("no language requested")
        candidates.append({"engine": engine_id, "eligible": eligible,
                           "estimated_cost_ms": estimate, "reasons": reasons})

    eligible = [c for c in candidates if c["eligible"]]
    eligible.sort(key=lambda c: (c["estimated_cost_ms"] is None,
                                 c["estimated_cost_ms"] or 0.0, c["engine"]))
    chosen = eligible[0]["engine"] if eligible else None
    if chosen:
        for candidate in candidates:
            if candidate["engine"] == chosen:
                candidate["reasons"].append("chosen: eligible and lowest measured cost")
    return {"chosen": chosen, "candidates": candidates}
