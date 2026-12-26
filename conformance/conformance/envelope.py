"""Walking documents for bare numbers, with a registered-schema exemption.

A number is any int/float that is not a bool and not inside a string. Every
number the contract owns must sit inside an envelope. The only escape is a
nested document that declares a schema registered in spec.REGISTERED_SCHEMAS,
and that document is then validated against the registry entry instead of
being trusted: an unregistered schema string exempts nothing.
"""
from __future__ import annotations

from typing import Dict, Iterator, List, Tuple

from . import spec


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_envelope(node) -> bool:
    return isinstance(node, dict) and "value" in node and "basis" in node


def envelope_problems(node, path: str,
                      allowed_basis=spec.BASIS_ALLOWED) -> List[Tuple[str, str, str]]:
    """What is wrong with this envelope, as (path, expected, found)."""
    problems = []
    for key in spec.ENVELOPE_REQUIRED:
        if key not in node:
            problems.append((f"{path}.{key}", "present", "missing"))
    basis = node.get("basis")
    if basis is not None and basis not in allowed_basis:
        problems.append((f"{path}.basis", " or ".join(allowed_basis), repr(basis)))
    if basis == "measured":
        for key in spec.MEASURED_REQUIRES:
            if not node.get(key):
                problems.append((f"{path}.{key}", "a non-empty measured sample/source",
                                 repr(node.get(key))))
    if basis in ("derived", "policy"):
        for key in spec.DERIVED_REQUIRES:
            value = node.get(key)
            empty = value in (None, "", [], {})
            problems.append((f"{path}.{key}", "names the measured inputs",
                             repr(value))) if empty else None
    if node.get("value") is not None and not _is_number(node["value"]):
        problems.append((f"{path}.value", "a number", repr(node["value"])))
    return problems


def walk_numbers(doc, path: str = "$") -> Iterator[Tuple[str, object]]:
    """Every bare number in the document, by path, envelopes excluded."""
    if _is_envelope(doc):
        return
    if isinstance(doc, dict):
        for key, value in doc.items():
            if key in spec.IDENTIFIER_KEYS:
                continue
            yield from walk_numbers(value, f"{path}.{key}")
    elif isinstance(doc, list):
        for index, value in enumerate(doc):
            yield from walk_numbers(value, f"{path}[{index}]")
    elif _is_number(doc):
        yield path, doc


def validate_registry() -> List[str]:
    """The registry is data too: a malformed entry is a gate error."""
    problems = []
    for name, entry in spec.REGISTERED_SCHEMAS.items():
        if not entry.get("required"):
            problems.append(f"registry entry {name!r} declares no required keys, "
                            f"so it would exempt anything")
        if not entry.get("owner"):
            problems.append(f"registry entry {name!r} names no owner")
        if not entry.get("version"):
            problems.append(f"registry entry {name!r} carries no version")
        if entry.get("at") and not isinstance(entry.get("at"), str):
            problems.append(f"registry entry {name!r} names a document with a "
                            f"non-string path")
        for key, kind in (entry.get("types") or {}).items():
            if key not in (entry.get("required") or []):
                problems.append(f"registry entry {name!r} types a key it does not "
                                f"require: {key}")
    return problems


def validate_document(doc, engine: str, check, path: str = "$",
                     schema_only: bool = False,
                     allowed_basis=spec.BASIS_ALLOWED, root: bool = True,
                     exempt: bool = False, report_at: bool = False) -> List[str]:
    """Walk one document: envelope every number, validate registered schemas.

    Returns notes for the parts that were exempted, so the report says what was
    not walked and why.
    """
    notes: List[str] = []
    if schema_only and not isinstance(doc, (dict, list)):
        return notes
    if _is_envelope(doc) and not schema_only:
        for where, expected, found in envelope_problems(doc, f"{path}",
                                                        allowed_basis):
            check.fail(engine, _leaf(where), expected, found, where)
        return notes
    if isinstance(doc, dict):
        schema = doc.get("schema")
        entry = None
        if isinstance(schema, str):
            entry = spec.REGISTERED_SCHEMAS.get(schema)
            if entry is None:
                check.fail(engine, "schema", "a schema registered with the gate",
                           f"{schema!r} is not registered, so the document gets no "
                           f"exemption and is walked", f"{path}.schema")
            else:
                # an exemption is for the report travelling in the run result, and for
                # nothing else: the manifest and the capability answer are walked in
                # full, always, and a schema there is a finding
                node = None
                if not exempt:
                    if schema_only:
                        check.fail(engine, "schema",
                                   "no schema: an exemption belongs to the report of the "
                                   "run result, and this document is walked in full",
                                   f"{schema!r} in {path}", f"{path}.schema")
                elif not root:
                    at = entry.get("at")
                    if at and isinstance(doc.get(at), dict):
                        node = doc[at]
                    else:
                        node = doc
                elif schema_only:
                    check.fail(engine, "schema",
                               "no schema at the root of the run result: the exemption "
                               "is for the report it carries",
                               f"{schema!r} at {path}", f"{path}.schema")
                if node is not None:
                    missing = [k for k in entry["required"] if k not in node]
                    wrong = []
                    for key, kind in (entry.get("types") or {}).items():
                        if key in node and not isinstance(node[key], kind):
                            wrong.append(f"{key} is {type(node[key]).__name__}, "
                                         f"expected {kind.__name__}")
                    if missing:
                        check.fail(engine, "schema", f"a document satisfying {schema!r} "
                                   f"(required: {', '.join(entry['required'])})",
                                   f"missing {', '.join(missing)}", f"{path}")
                    if wrong:
                        check.fail(engine, "schema",
                                   f"a document satisfying {schema!r}", "; ".join(wrong),
                                   f"{path}")
                    if not missing and not wrong:
                        where = f" at {entry['at']}" if entry.get("at") else ""
                        notes.append(f"{path}: exempt from the envelope walk as "
                                     f"registered schema {schema!r} and validated "
                                     f"against it ({len(entry['required'])} required "
                                     f"keys{where})")
                    if node is doc:
                        return notes
        for key, value in doc.items():
            if key in spec.IDENTIFIER_KEYS:
                continue
            if entry and node is not None and key == entry.get("at"):
                continue
            notes.extend(validate_document(
                value, engine, check, f"{path}.{key}", schema_only, allowed_basis,
                root=False, exempt=exempt or (report_at and key == "report")))
        return notes
    if isinstance(doc, list):
        for index, value in enumerate(doc):
            notes.extend(validate_document(value, engine, check, f"{path}[{index}]",
                                           schema_only, allowed_basis, root=False,
                                           exempt=exempt))
        return notes
    if _is_number(doc) and not schema_only:
        check.fail(engine, _leaf(path), "an envelope {value, unit, basis, ...}",
                   f"a bare number {doc!r}", path)
    return notes


def _leaf(path: str) -> str:
    tail = path.rsplit(".", 1)[-1]
    return tail.split("[")[0] if "[" in tail else tail


def find_paths(doc, predicate, path: str = "$") -> List[str]:
    """Every path whose value satisfies the predicate."""
    out: List[str] = []
    if predicate(doc):
        out.append(path)
    if isinstance(doc, dict):
        for key, value in doc.items():
            out.extend(find_paths(value, predicate, f"{path}.{key}"))
    elif isinstance(doc, list):
        for index, value in enumerate(doc):
            out.extend(find_paths(value, predicate, f"{path}[{index}]"))
    return out


def get_path(doc, path: str):
    node = doc
    for part in _split(path):
        node = node[part] if not isinstance(part, int) else node[part]
    return node


def _split(path: str):
    parts = []
    for chunk in path.replace("$", "").strip(".").split("."):
        if not chunk:
            continue
        name, _, rest = chunk.partition("[")
        parts.append(name)
        for index in [r for r in rest.split("]") if r]:
            if index.strip().isdigit():
                parts.append(int(index))
    return [p for p in parts if p != ""]


def normalise(field: str) -> str:
    """`costs[3].encodings.video` and `costs[].encodings` share a shape."""
    out, buffer = [], ""
    for char in field:
        if char == "[":
            out.append(buffer)
            buffer = ""
        elif char == "]":
            out.append("[*]")
            buffer = ""
        else:
            buffer += char
    out.append(buffer)
    return "".join(out).replace("[*][*]", "[*]")
