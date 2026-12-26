"""Does a measured number's provenance resolve to something that exists?

`sample` is a sentence; a sentence can be invented. `sample_ref` names an
artefact the gate can open:

    file:measurements.json#ram-mb-2026-12-26
        a record in a measurements file that ships beside the manifest, with
        recorded_at, evidence and how_to_reproduce
    state:costs.transform.txt
        a row in the engine's state store, with a date

A ref that does not resolve is worse than a wrong number: it tells the reader
the work was done when it was not.
"""
from __future__ import annotations

import json
import os

DATE_FIELDS = ("recorded_at", "measured_at", "at", "date", "generated_at")
RECORD_REQUIRED = ("recorded_at", "evidence", "how_to_reproduce")
PREFIXES = ("file:", "state:")


def _load(path: str):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def _walk_records(doc):
    """Every dict under a document, with its dotted path."""
    if isinstance(doc, dict):
        yield "", doc
        for key, value in doc.items():
            for path, node in _walk_records(value):
                yield (f"{key}.{path}".rstrip(".") if path else key), node
    elif isinstance(doc, list):
        for index, value in enumerate(doc):
            for path, node in _walk_records(value):
                yield f"[{index}].{path}".rstrip("."), node


def _has_date(node: dict) -> bool:
    return any(node.get(field) for field in DATE_FIELDS)


def _find_row(doc, name: str):
    wanted = name.strip().strip("/").replace("/", ".")
    for path, node in _walk_records(doc):
        if path == wanted:
            return path, node
    for path, node in _walk_records(doc):
        # a record may carry its id in an `id` field; a leaf name alone is not a
        # match, because a leaf called the right thing is not a row
        if isinstance(node, dict) and str(node.get("id")) == name:
            return path, node
    return None, None


def _norm(path: str) -> str:
    return str(path).replace("\\", "/")


def resolve_file(ref_path: str, record: str | None, roots: list) -> dict:
    parts = [part for part in _norm(ref_path).split("/") if part and part != "."]
    for root in roots:
        candidate = os.path.join(root, *parts)
        if not os.path.exists(candidate):
            continue
        try:
            doc = _load(candidate)
        except (OSError, ValueError) as exc:
            return {"ok": False, "why": f"{candidate} does not parse as JSON: {exc}",
                    "where": candidate}
        if not record:
            return {"ok": False,
                    "why": f"{candidate} exists, but the reference names no record in "
                           f"it: a file reference must name one", "where": candidate}
        path, node = _find_row(doc, record)
        if node is None:
            return {"ok": False,
                    "why": f"{candidate} has no record named {record!r}",
                    "where": candidate}
        if not isinstance(node, dict):
            return {"ok": False, "why": f"record {record!r} in {candidate} is not an "
                                        f"object", "where": candidate}
        missing = [field for field in RECORD_REQUIRED
                   if not (node.get(field) and str(node.get(field)).strip())]
        if missing:
            return {"ok": False,
                    "why": f"record {record!r} in {candidate} is missing "
                           f"{', '.join(missing)}", "where": candidate}
        return {"ok": True, "why": f"{candidate} record {record!r} at {path}",
                "where": candidate, "record": node, "path": path}
    return {"ok": False, "why": f"no measurements file {ref_path!r} beside the manifest "
                                f"(looked in {', '.join(roots)})", "where": ""}


def resolve_state(row: str, state_dir: str | None, declared: dict | None) -> dict:
    candidates = []
    if state_dir and os.path.isdir(state_dir):
        for base, _, files in os.walk(state_dir):
            for name in files:
                if name.endswith(".json"):
                    candidates.append(os.path.join(base, name))
    for value in ((declared or {}).get("files") or {}).values() if isinstance(
            (declared or {}).get("files"), dict) else []:
        if isinstance(value, str) and os.path.isabs(value) and os.path.exists(value):
            candidates.append(value)
    if not candidates:
        return {"ok": False,
                "why": f"the state store the engine declares holds no JSON file, so "
                       f"{row!r} cannot be a row in it", "where": ""}
    for path in candidates:
        try:
            doc = _load(path)
        except (OSError, ValueError):
            continue
        found, node = _find_row(doc, row)
        if node is None:
            continue
        if not isinstance(node, dict):
            return {"ok": False, "why": f"{row!r} in {path} is not a row object",
                    "where": path}
        if not _has_date(node):
            return {"ok": False,
                    "why": f"{row!r} in {path} carries no date "
                           f"({', '.join(DATE_FIELDS)})", "where": path}
        return {"ok": True, "why": f"{path} row {row!r} at {found}", "where": path,
                "record": node, "path": found}
    return {"ok": False,
            "why": f"no row named {row!r} in the state store "
                   f"({', '.join(os.path.basename(p) for p in candidates)})",
            "where": ""}


def resolve(ref: str, roots: list, state_dir: str | None, declared: dict | None) -> dict:
    if not isinstance(ref, str) or not ref.strip():
        return {"ok": False, "why": "empty sample_ref", "where": ""}
    for prefix in PREFIXES:
        if ref.startswith(prefix):
            body = ref[len(prefix):]
            if prefix == "file:":
                path, _, record = body.partition("#")
                return resolve_file(path, record or None, roots)
            return resolve_state(body, state_dir, declared)
    return {"ok": False,
            "why": f"{ref!r} is not a provenance form the gate knows "
                   f"({' or '.join(PREFIXES)})", "where": ""}
