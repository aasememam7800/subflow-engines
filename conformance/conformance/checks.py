"""The checks.

Each one reads the evidence the probe gathered for one engine, plus the fleet
it ran in, and reports what it expected against what it found: engine, field,
path. A check that cannot be exercised says so; it never passes by default.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import re

from . import envelope, probe, provenance, router, spec
from .model import FAIL, PASS, SKIP, Check


# -- helpers ---------------------------------------------------------------
def manifest(ev):
    return (ev.get("calls", {}).get("manifest") or {}).get("value") or {}


def capabilities(ev):
    return (ev.get("calls", {}).get("capabilities_live_false") or {}).get("value") or {}


def capabilities_for_costs(ev):
    """The answer after one real run, when the probe has it: that is the answer
    whose cost entries the run just measured."""
    after = (ev.get("calls", {}).get("capabilities_after_run") or {}).get("value")
    return after or capabilities(ev)


def _contract_pair(value):
    """R2: a contract version is two integers, compared as numbers."""
    if not isinstance(value, str):
        return None
    parts = value.strip().split(".")
    if len(parts) != 2 or not all(part.isdigit() for part in parts):
        return None
    return int(parts[0]), int(parts[1])


def _names(field, name) -> bool:
    """Does this entry name this operation as a whole name, not as a substring?"""
    return bool(re.search(r"(^|[^0-9A-Za-z_])" + re.escape(str(name)) +
                          r"([^0-9A-Za-z_]|$)", str(field or "")))


def _present(node, keys):
    return [key for key in keys if key not in (node or {})]


def _is_envelope(node):
    return isinstance(node, dict) and "value" in node and "basis" in node


def _null_paths(doc, path="$"):
    out = []
    if _is_envelope(doc):
        return out
    if isinstance(doc, dict) and "schema" in doc and path != "$":
        # a registered schema exempts the document it names, never the root
        return out
    if isinstance(doc, dict):
        for key, value in doc.items():
            child = f"{path}.{key}"
            if value is None:
                out.append(child)
            else:
                out.extend(_null_paths(value, child))
    elif isinstance(doc, list):
        for index, value in enumerate(doc):
            child = f"{path}[{index}]"
            if value is None:
                out.append(child)
            else:
                out.extend(_null_paths(value, child))
    return out


def _norm(path) -> str:
    """One form for comparing paths, whatever separator the engine wrote."""
    return str(path).replace("\\", "/").strip()


def _tail_match(declared: str, written: list) -> str:
    """The written file this declared path names, compared by its components.

    A Windows path cannot be resolved on Linux, and a Linux path cannot be
    resolved on Windows, but both name a file by its trailing components. That
    is what is compared, so a correct engine is not failed for its platform.
    """
    parts = [part for part in _norm(declared).split("/") if part and part != "."]
    for entry in written:
        tail = [part for part in _norm(entry).split("/") if part]
        if parts and tail and parts[-len(tail):] == tail and len(tail) <= len(parts):
            return entry
    return ""


def _path_exists(doc, shape: str) -> bool:
    """Does a path of this shape exist in the document, null or not?"""
    for path in envelope.find_paths(doc, lambda node: True):
        flat = envelope.normalise(path).lstrip("$.")
        if flat == shape or flat.startswith(shape + "."):
            return True
    return False


def _judged(check: Check, count: int, what: str, detail: str = "") -> None:
    """Say what this check judged, and say it whether or not the count is zero.

    A check that judges twenty entries and prints nothing is indistinguishable, from the
    outside, from a check that judged none - and a pass that says nothing is how a check
    that stopped reaching its subject keeps its green. c26 is the model rather than the
    minimum: the count and what was judged, in one line, with the zero case stated as a
    fact rather than left to be inferred.
    """
    if count:
        check.note(f"judged {count} {what}" + (f"; {detail}" if detail else ""))
    else:
        check.note(f"judged nothing: there were no {what} to judge"
                   + (f" ({detail})" if detail else ""))


def _entries(caps, man):
    """Every not_applicable entry, with the shape the document used to declare it.

    The shape is returned rather than flattened away because it is part of what the entry
    has to be: a mapping of field to a code and a list of {field, reason} rows are not two
    spellings of one thing, they are two different claims, and a check that accepts both
    cannot say what it requires. The gate asks for the list, because it is the only shape
    that can carry a sentence and an optional declared code beside it.
    """
    found = []
    for doc, where in ((man, "manifest"), (caps, "capabilities")):
        value = doc.get("not_applicable")
        if isinstance(value, dict):
            found.extend((where, field, reason, "mapping")
                         for field, reason in value.items())
        elif isinstance(value, list):
            for row in value:
                if isinstance(row, dict):
                    found.append((where, row.get("field"), row.get("reason"), "list"))
    return found


# -- 1 ---------------------------------------------------------------------
def missing_module(ev) -> str:
    """The module a package could not import, when that is why it did not load.

    A missing dependency is a fact about the machine, not about the bytes: the package was
    not judged, which is not the same as judging it and finding it wanting.
    """
    load = ev.get("load") or {}
    if load.get("ok"):
        return ""
    match = re.search(r"No module named '([^']+)'", str(load.get("error") or ""))
    return match.group(1) if match else ""


def calls_exist(ev, ctx, check: Check) -> Check:
    engine = ev["engine_id"]
    if not ev.get("load", {}).get("ok"):
        absent_module = missing_module(ev)
        if absent_module:
            check.fail(engine, absent_module,
                       "the package's dependencies installed on the machine judging it",
                       f"the package could not be imported: No module named "
                       f"'{absent_module}'. Nothing about it was judged, which is not the "
                       f"same as judging it and finding it wanting")
        else:
            check.fail(engine, "entry", "an importable package answering manifest()",
                       ev["load"].get("error") or "not loadable")
        _judged(check, 0, "call(s)", "the package could not be loaded, so none was asked")
        return check
    calls = ev.get("calls", {})
    for name, label in (("manifest", "manifest()"),
                        ("capabilities_live_false", "capabilities(live=False)")):
        outcome = calls.get(name) or {}
        if not outcome.get("ok"):
            check.fail(engine, label, "answers with a document",
                       outcome.get("error") or "did not answer")
    no_net = calls.get("capabilities_no_network") or {}
    if not no_net.get("ok"):
        check.fail(engine, "capabilities(live=False) with no network",
                   "answers from the stored snapshot without a network",
                   no_net.get("error") or "did not answer")
    answered = [label for name, label in (("manifest", "manifest()"),
                                          ("capabilities_live_false",
                                           "capabilities(live=False)"),
                                          ("capabilities_no_network",
                                           "capabilities(live=False) with no network"))
                if (calls.get(name) or {}).get("ok")]
    run = ev.get("run", {})
    if run.get("ok"):
        answered.append("run(job, progress, cancel)")
    _judged(check, len(answered), "call(s) this engine has to answer",
            ", ".join(answered) if answered else "none answered")
    if not run.get("ok"):
        check.fail(engine, "run(job, progress, cancel)",
                   "returns a result document", run.get("error") or "did not answer")
    for adaptation in ev.get("adaptations") or []:
        if "does not accept live=False" in adaptation:
            check.fail(engine, "capabilities(live)", "the keyword live=False",
                       adaptation)
        elif "progress" in adaptation:
            check.fail(engine, "run(job, progress=...)", "the keyword progress",
                       adaptation)
        elif "cancel" in adaptation:
            check.fail(engine, "run(job, cancel=...)", "the keyword cancel",
                       adaptation)
    declared = ev.get("load", {}).get("declared_entry") or {}
    if declared and not ev["load"].get("entry_matches_declared"):
        check.fail(engine, "manifest.entry",
                   f"the factory that answered ({ev['load'].get('factory')})",
                   f"declares {declared.get('module')}:{declared.get('factory')}")
    return check


# -- 2 ---------------------------------------------------------------------
def required_fields(ev, ctx, check: Check) -> Check:
    engine = ev["engine_id"]
    man, caps = manifest(ev), capabilities(ev)
    if not man:
        check.fail(engine, "manifest", "a manifest document", "absent")
        _judged(check, 0, "required field(s)",
                "there is no manifest document to read them from")
        return check
    if not caps:
        check.fail(engine, "capabilities", "a capability document", "absent")
        _judged(check, 0, "required field(s)",
                "there is no capability document to read them from")
        return check
    required = spec.MANIFEST_REQUIRED
    if not _declares_14(man):
        # the two fields contract 1.4 adds are not required of a 1.3 package
        required = tuple(f for f in required
                         if f not in ("build", "shipped_paths", "live_volatile"))
    for field in _present(man, required):
        check.fail(engine, field, "a required manifest field", "missing", f"manifest.{field}")
    capability_required = spec.CAPABILITY_REQUIRED
    if _declares_14(man):
        # contract 1.4 takes the call-time timestamp out of the answer: when the
        # catalogue was probed belongs in the engine's measurements, where it cannot
        # make two capability answers differ
        capability_required = tuple(f for f in capability_required
                                    if f != "generated_at")
    for field in _present(caps, capability_required):
        check.fail(engine, field, "a required capability field",
                   "missing", f"capabilities.{field}")
    present = (len(required) - len(_present(man, required))
               + len(capability_required) - len(_present(caps, capability_required)))
    _judged(check, present, "required field(s) present",
            f"{len(required)} in the manifest, {len(capability_required)} in the "
            f"capabilities")

    def rows(rows_value, required, label):
        """One finding per missing field shape, with how many rows repeat it."""
        counts, total = {}, 0
        if rows_value is not None and not isinstance(rows_value, list):
            check.fail(engine, f"{label}[]", "a list of objects",
                       type(rows_value).__name__)
            return
        for row in rows_value or []:
            total += 1
            if not isinstance(row, dict):
                check.fail(engine, f"{label}[]", "an object", type(row).__name__)
                continue
            for field in _present(row, required):
                counts[field] = counts.get(field, 0) + 1
        for field, count in sorted(counts.items()):
            check.fail(engine, f"{label}[].{field}", "present",
                       f"missing in {count} of {total} rows")

    rows(man.get("operations"), spec.OPERATION_REQUIRED, "operations")
    rows(man.get("accepts"), spec.ACCEPT_REQUIRED, "accepts")
    rows(man.get("produces"), spec.PRODUCE_REQUIRED, "produces")
    # the contract types these two fields and they are not interchangeable:
    # encodings is the character encodings a text input arrives in (a list of
    # strings); codecs is the stream kinds accepted (an object of video, audio,
    # subtitle to a codec name or null). Neither is inferred from the other.
    for index, row in enumerate(man.get("accepts") or []):
        if not isinstance(row, dict):
            continue
        encodings = row.get("encodings")
        if encodings is not None:
            if not isinstance(encodings, list) or not all(
                    isinstance(item, str) for item in encodings):
                check.fail(engine, f"accepts[{index}].encodings",
                           "a list of character-encoding names",
                           repr(encodings)[:160])
        codecs = row.get("codecs")
        if codecs is not None:
            if not isinstance(codecs, dict):
                check.fail(engine, f"accepts[{index}].codecs",
                           "an object of {video, audio, subtitle}", repr(codecs)[:160])
            else:
                unknown = [key for key in codecs
                           if key not in ("video", "audio", "subtitle")]
                if unknown:
                    check.fail(engine, f"accepts[{index}].codecs",
                               "only video, audio and subtitle",
                               f"also {', '.join(map(str, unknown))}")
                for key, value in codecs.items():
                    if value is not None and not isinstance(value, str):
                        check.fail(engine, f"accepts[{index}].codecs.{key}",
                                   "a codec name or null", repr(value)[:120])
    rule = man.get("verification_rule")
    if not (isinstance(rule, str) and rule.strip()):
        check.fail(engine, "verification_rule",
                   "a sentence saying what the verified flag establishes", repr(rule))
    not_establish = man.get("does_not_establish")
    if not isinstance(not_establish, list) or not not_establish:
        check.fail(engine, "does_not_establish",
                   "a non-empty list of sentences naming what verified does not prove",
                   repr(not_establish))
    elif not all(isinstance(row, str) and row.strip() for row in not_establish):
        check.fail(engine, "does_not_establish", "a list of non-empty sentences",
                   repr(not_establish)[:160])
    resources = man.get("resources")
    resources = resources if isinstance(resources, dict) else {}
    for field in _present(resources, spec.RESOURCE_REQUIRED):
        check.fail(engine, f"resources.{field}", "present", "missing")
    licence_block = man.get("licence")
    licence_block = licence_block if isinstance(licence_block, dict) else {}
    for field in _present(licence_block, spec.LICENCE_REQUIRED):
        check.fail(engine, f"licence.{field}", "present", "missing")
    entry_block = man.get("entry")
    entry_block = entry_block if isinstance(entry_block, dict) else {}
    for field in _present(entry_block, spec.ENTRY_REQUIRED):
        check.fail(engine, f"entry.{field}", "present", "missing")
    state_block = caps.get("state")
    state_block = state_block if isinstance(state_block, dict) else {}
    for field in _present(state_block, spec.STATE_REQUIRED):
        check.fail(engine, f"state.{field}", "present", "missing")
    cancel_block = caps.get("cancellation")
    cancel_block = cancel_block if isinstance(cancel_block, dict) else {}
    for field in _present(cancel_block, spec.CANCELLATION_REQUIRED):
        check.fail(engine, f"cancellation.{field}", "present", "missing")
    for index, row in enumerate(caps.get("costs") or []):
        if isinstance(row, dict) and "codecs" in row and row.get("codecs") is not None:
            codecs = row.get("codecs")
            if not isinstance(codecs, dict):
                check.fail(engine, f"costs[{index}].codecs",
                           "an object of {video, audio, subtitle}", repr(codecs)[:160])
            else:
                unknown = [key for key in codecs
                           if key not in ("video", "audio", "subtitle")]
                if unknown:
                    check.fail(engine, f"costs[{index}].codecs",
                               "only video, audio and subtitle",
                               f"also {', '.join(map(str, unknown))}")
                for key, value in codecs.items():
                    if value is not None and not isinstance(value, str):
                        check.fail(engine, f"costs[{index}].codecs.{key}",
                                   "a codec name or null", repr(value)[:120])
        if isinstance(row, dict) and "encodings" in row:
            check.fail(engine, f"costs[{index}].encodings",
                       "codecs: the field was renamed, because encodings means "
                       "character encodings on accepts[] and a codec object here",
                       "still named encodings")
    cost_counts, cost_total, envelope_counts = {}, 0, {}
    for row in caps.get("costs") or []:
        cost_total += 1
        for field in _present(row, spec.COST_ROW_REQUIRED):
            cost_counts[field] = cost_counts.get(field, 0) + 1
        cost = row.get("cost") if isinstance(row, dict) else None
        if isinstance(cost, dict):
            for field in _present(cost, spec.COST_ENVELOPE_REQUIRED):
                envelope_counts[field] = envelope_counts.get(field, 0) + 1
    for field, count in sorted(cost_counts.items()):
        check.fail(engine, f"costs[].{field}", "a required cost field",
                   f"missing in {count} of {cost_total} rows")
    for field, count in sorted(envelope_counts.items()):
        check.fail(engine, f"costs[].cost.{field}", "a cost envelope field",
                   f"missing in {count} of {cost_total} rows")
    # R2: the contract's version, the string "1.3", compared as two integers
    # R2: membership in the set the layer reads, asked rather than assumed
    contract = ctx.get("contract") or {}
    supported = contract.get("versions") or []
    declared = ", ".join(contract.get("declared") or [])
    mine = man.get("contract_version")
    mine_pair = _contract_pair(mine)
    if not isinstance(mine, str):
        check.fail(engine, "contract_version", f"one of {declared}", repr(mine))
    elif mine_pair is None:
        check.fail(engine, "contract_version", f"one of {declared}", repr(mine))
    elif mine_pair not in supported:
        check.fail(engine, "contract_version",
                   f"a version {contract.get('source') or 'the gate'} reads "
                   f"({declared})", repr(mine))
    elif contract.get("implemented") and mine_pair < tuple(contract["implemented"]):
        # wired per engine: a version the runtime still serves but the gate's checks
        # no longer describe is the silent pass this rule exists to close
        check.fail(engine, "contract_version",
                   f"the contract the runtime implements "
                   f"({contract.get('implemented_text')}), not one below it",
                   repr(mine))
    # R2b: the run result's own contract_version must be the manifest's
    run_versions = ctx.get("run_versions") or {}
    if engine in run_versions:
        said = run_versions[engine]
        if _contract_pair(said) != mine_pair:
            check.fail(engine, "run.contract_version",
                       f"the manifest's contract_version {mine!r}",
                       repr(said))
    for other, value in (ctx.get("fleet_versions") or {}).items():
        if other == engine:
            continue
        other_pair = _contract_pair(value)
        if other_pair is None or mine_pair is None or other_pair != mine_pair:
            check.fail(engine, "contract_version",
                       f"the same version as {other} ({value!r}), compared as two "
                       f"integers", repr(mine))

    # R3: licence.id and licence.path are required, and path names the file
    licence = man.get("licence") if isinstance(man.get("licence"), dict) else {}
    path = licence.get("path")
    if path is None:
        check.fail(engine, "licence.path", "a path naming the LICENSE file",
                   "null (required by contract v1.3)")
    elif isinstance(path, str):
        root = (ev.get("load") or {}).get("root") or ""
        candidate = (path if os.path.isabs(path)
                     else os.path.join(root, *[p for p in _norm(path).split("/") if p]))
        if not os.path.isfile(candidate):
            check.fail(engine, "licence.path", "a file that exists in the package",
                       f"{path!r} is not a file")
    return check


# -- 3 ---------------------------------------------------------------------
def numbers_enveloped(ev, ctx, check: Check) -> Check:
    engine = ev["engine_id"]
    allowed = ctx.get("allowed_basis") or spec.BASIS_ALLOWED
    for label, doc in (("manifest", manifest(ev)), ("capabilities", capabilities(ev))):
        if not doc:
            continue
        for note in envelope.validate_document(doc, engine, check, label,
                                               allowed_basis=allowed):
            check.note(note)
    counted = sum(len(list(envelope.find_paths(doc, _is_envelope)))
                  for _label, doc in (("manifest", manifest(ev)),
                                      ("capabilities", capabilities(ev))) if doc)
    _judged(check, counted, "number(s) checked for an envelope",
            "every number the two documents carry")
    for problem in envelope.validate_registry():
        check.fail("gate", "registry", "a registry entry the gate can validate",
                   problem)
    return check


# -- 4 ---------------------------------------------------------------------
UNIT_MEASURES = ("ms", "s", "us", "kb", "mb", "gb")
# the words the clip form uses. They live here rather than inside unit_parses so that the
# self-test's containment assertion reads the grammar's own tuple: hardcoding them there let
# two words drift out of a check whose whole job is that nothing drifts.
UNIT_CLIP_TOKENS = ("clip", "clips")
UNIT_DENOMINATORS = ("s", "sec", "secs", "second", "seconds", "min", "mins", "minute",
                     "minutes", "hour", "hours", "job", "jobs", "image", "images", "page",
                     "pages", "frame", "frames", "file", "files", "unit", "units", "run",
                     "runs", "item", "items", "cue", "cues", "megabyte", "megabytes",
                     "kilobyte", "kilobytes")


def unit_parses(unit):
    """Does a published unit parse into a rate under the shared grammar?

    A unit is a TOKEN, not a sentence: `<measure>` alone, or `<measure>/<denominator>`, or
    `<measure> per <denominator>`, where the denominator is one of the words a build prices
    against - seconds, minutes, pages, images, jobs, cues, megabytes - or the clip form
    `N s clip`. Slash and word forms are the same token written two ways, because two engines
    had already chosen one each before the contract said anything, and a grammar that picks a
    winner retroactively fails correct packages for their spelling.

    What it does not accept is a value glued to its denominator without a separator (`ms/10s`)
    or a word that is not a measure (`furlongs`): the first is a number where a token belongs,
    and the second names no quantity at all.
    """
    text = str(unit or "").strip()
    if not text:
        return False, "no unit at all"
    lowered = text.lower()
    if lowered in UNIT_MEASURES:
        return True, "a bare measure"
    for measure in UNIT_MEASURES:
        for joiner in ("/", " per "):
            prefix = measure + joiner
            if not lowered.startswith(prefix):
                continue
            denominator = lowered[len(prefix):].strip()
            if denominator in UNIT_DENOMINATORS:
                return True, f"{measure} per {denominator}"
            # the clip form: "10 s clip", "30 s clips"
            parts = denominator.split()
            if (len(parts) == 3 and parts[0].replace(".", "", 1).isdigit()
                    and parts[1] in ("s", "sec", "secs", "second", "seconds")
                    and parts[2] in UNIT_CLIP_TOKENS):
                return True, f"{measure} per {denominator}"
    return False, (f"{text!r} is not a unit token: <measure> alone, <measure>/<denominator>, "
                   f"<measure> per <denominator>, or <measure> per N s clip, with the "
                   f"denominator one of seconds, minutes, hours, pages, images, frames, "
                   f"files, units, runs, items, cues, jobs or megabytes")


def unit_grammar(ev, ctx, check: Check) -> Check:
    """A published unit parses into a rate, or the row may not be usable or current."""
    engine = ev["engine_id"]
    caps = capabilities(ev)
    rows = [row for row in (caps.get("costs") or []) if isinstance(row, dict)]
    if not rows:
        check.not_applicable("the capability answer publishes no cost row, so there is no "
                             "unit to parse")
        return check
    judged = 0
    unparsed_current = []
    for index, row in enumerate(rows):
        cost = row.get("cost") if isinstance(row.get("cost"), dict) else {}
        unit = cost.get("unit") or row.get("unit")
        if not unit:
            continue
        judged += 1
        ok, why = unit_parses(unit)
        if ok:
            continue
        usable = row.get("usable")
        state = row.get("cost_state")
        if usable is True or state == "current":
            unparsed_current.append((index, row, unit, why))
            check.fail(engine, f"costs[{index}].cost.unit",
                       f"a unit that parses into a rate, because this row is "
                       f"{'usable' if usable is True else 'published as current'}",
                       why)
        else:
            check.note(f"costs[{index}] carries unit {unit!r} and does not parse: {why}; it "
                       f"is neither usable nor current, so it publishes no number")
    if not judged:
        check.not_applicable("no cost row carries a unit, so the grammar was not exercised")
        return check
    check.note(f"{judged} unit(s) judged against the grammar; {len(unparsed_current)} of them "
               f"belong to a row that is usable or current and do not parse")
    return check


def not_applicable(ev, ctx, check: Check) -> Check:
    engine = ev["engine_id"]
    man, caps = manifest(ev), capabilities(ev)
    entries = _entries(caps, man)
    normalised = [(where, envelope.normalise(field or ""), reason, field, shape)
                  for where, field, reason, shape in entries]
    for where, field, reason, raw, shape in normalised:
        if shape != "list":
            # The pin. A mapping of field to code is not an explanation, and accepting it
            # let a document pass this check with "cli-step" where a reason belongs - the
            # sixth instance of a check reporting on a set it never judged.
            check.fail(engine, f"{where}.not_applicable",
                       "a list of {field, reason} rows, so an explanation can be written "
                       "beside the field it explains",
                       f"not_applicable is a mapping of field to "
                       f"{'code' if isinstance(reason, str) and ' ' not in reason else 'value'}; "
                       f"the first entry is {raw!r}: {reason!r}")
            continue
        text = str(reason or "").strip()
        if not text:
            check.fail(engine, f"{where}.not_applicable[{raw}]",
                       "a non-empty reason", repr(reason))
        elif len(text.split()) < spec.FREE_TEXT_MIN_WORDS:
            # A word count alone is a proxy, but it is the same proxy the contract already
            # uses for free text (spec.FREE_TEXT_MIN_WORDS, the number c20 reads), and a
            # single token is exactly what a code looks like. A sentence is not provable
            # here; a token is.
            check.fail(engine, f"{where}.not_applicable[{raw}]",
                       f"a sentence saying why the field does not apply, at least "
                       f"{spec.FREE_TEXT_MIN_WORDS} words",
                       f"{text!r} is {len(text.split())} word(s)")
    nulls = ([("manifest", p) for p in _null_paths(man, "$")] +
             [("capabilities", p) for p in _null_paths(caps, "$")])
    for label, path in nulls:
        shape = envelope.normalise(path)
        if shape.startswith("$."):
            shape = shape[2:]
        matched = any(where == label and (shape == entry_shape
                                          or shape.startswith(entry_shape + "."))
                      for where, entry_shape, reason, raw, _s in normalised)
        if not matched:
            check.fail(engine, path.rsplit(".", 1)[-1],
                       "an entry in not_applicable {field, reason} in the same document",
                       "null with no entry", f"{label}{path[1:]}")
    for where, entry_shape, reason, raw, _shape in normalised:
        document = man if where == "manifest" else caps
        own = _null_paths(document, "$")
        if any(envelope.normalise(p).lstrip("$.") == entry_shape
               or envelope.normalise(p).lstrip("$.").startswith(entry_shape + ".")
               for p in own):
            continue
        if _path_exists(document, entry_shape):
            check.fail(engine, f"{where}.not_applicable[{raw}]",
                       "an entry only for a field that is null",
                       f"{raw!r} is present and applies")
        else:
            check.fail(engine, f"{where}.not_applicable[{raw}]",
                       "a scope declaration in scope_excluded, not not_applicable",
                       f"{raw!r} is not a field of this document, so it declares "
                       f"scope rather than a field that does not apply")
    _judged(check, len(normalised), "not_applicable entr(ies)",
            f"each asked for the list shape and a reason of at least "
            f"{spec.FREE_TEXT_MIN_WORDS} words" if normalised
            else "no document declares one")
    for where, document in (("manifest", man), ("capabilities", caps)):
        excluded = document.get("scope_excluded")
        if excluded is None:
            continue
        if isinstance(excluded, dict):
            rows = [{"field": field, "reason": reason}
                    for field, reason in excluded.items()]
        elif isinstance(excluded, list):
            rows = excluded
        else:
            check.fail(engine, f"{where}.scope_excluded",
                       "a list of {field, reason}, or a mapping of field to reason",
                       repr(type(excluded).__name__))
            continue
        for position, row in enumerate(rows):
            if not isinstance(row, dict) or not row.get("field"):
                check.fail(engine, f"{where}.scope_excluded[{position}]",
                           "a {field, reason} object", repr(row))
                continue
            if not (row.get("reason") and str(row["reason"]).strip()):
                check.fail(engine, f"{where}.scope_excluded[{row.get('field')}]",
                           "a non-empty reason", repr(row.get("reason")))
    return check


# -- 5 ---------------------------------------------------------------------
def manifest_from_code(ev, ctx, check: Check) -> Check:
    engine = ev["engine_id"]
    man = manifest(ev)
    perturbation = ev.get("perturbation") or {}
    regenerated = (perturbation.get("regenerated") or {})
    if not regenerated.get("ok"):
        check.fail(engine, "manifest",
                   "a manifest the code can regenerate",
                   regenerated.get("error") or "regeneration was not possible")
    elif perturbation.get("equal_to_served") is False:
        leaves = perturbation.get("difference_leaves") or []
        dated = [leaf for leaf in leaves if leaf.get("both_days")]
        real = [leaf for leaf in leaves if not leaf.get("both_days")]
        if dated:
            check.note(f"{len(dated)} measured_at leaf/leaves differ only as two "
                       f"days differ ({', '.join(leaf['path'] for leaf in dated[:4])}"
                       + (f", and {len(dated) - 4} more" if len(dated) > 4 else "")
                       + "); a build day cannot be re-derived from the code, and "
                       "c22_measurement_dates asserts that same leaf against the "
                       "artefact it cites. A date on any other field is a failure "
                       "here, because no check derives it")
        if real:
            detail = "; ".join(f"{leaf['path']}: served {leaf['served']!r}, generated "
                               f"{leaf['generated']!r}" for leaf in real[:4])
            check.fail(engine, "manifest",
                       "the document generated from code, apart from dates",
                       f"the served manifest differs in "
                       f"{sorted({leaf['path'].split('.')[0] for leaf in real})}: "
                       f"{detail}"
                       + (f" (and {len(real) - 4} more leaves)" if len(real) > 4 else ""))
    excluded_blocks = perturbation.get("scope_excluded_blocks") or []
    if excluded_blocks:
        excluded_leaves = perturbation.get("scope_excluded_leaves") or []
        detail = "; ".join(f"{leaf['path']}: served {leaf['served']!r}, generated "
                           f"{leaf['generated']!r}" for leaf in excluded_leaves[:4])
        check.note(f"{', '.join(excluded_blocks)} excluded from the regeneration "
                   f"comparison: those values record the machine that produced the "
                   f"document, not the code, so comparing them across machines reports a "
                   f"machine difference as a code difference"
                   + (f"; {len(excluded_leaves)} leaf/leaves differ ({detail})"
                      if excluded_leaves else "; nothing in them differed here"))
    clock = perturbation.get("clock_at")
    if clock:
        check.note(clock + "; whether the dates the document claims are true is "
                   "c22_measurement_dates' question, not this one")
    experiment = perturbation.get("experiment") or {}
    if not experiment.get("changed"):
        tried = [a.get("attribute") for a in experiment.get("attempts") or []]
        check.fail(engine, "manifest.version",
                   "a manifest that changes when a code-owned value changes",
                   f"no code-owned value drove it (tried {tried or 'none'})")
    facts = ev.get("code_facts") or {}
    if facts.get("module_version") and man.get("version") != facts["module_version"]:
        check.fail(engine, "version", f"the module's version {facts['module_version']!r}",
                   repr(man.get("version")))
    code_id = facts.get("module_id") or facts.get("class_id")
    if code_id and man.get("id") != code_id:
        check.fail(engine, "id", f"the id the code declares {code_id!r}",
                   repr(man.get("id")))
    declared_ops = facts.get("declared_operations")
    if declared_ops:
        doc_ops = [row.get("id") for row in man.get("operations") or []]
        if list(declared_ops) != doc_ops:
            check.fail(engine, "operations", f"the operations the code declares "
                       f"{list(declared_ops)}", f"{doc_ops}")
    else:
        check.note("the module declares no operation list, so operation ids were "
                   "proved only through the regeneration experiment")
    return check


# -- 6 ---------------------------------------------------------------------
COST_MEMBER_TYPES = {
    # the contract names encodings but not its type: TTS writes a list of
    # encodings, formats a dict per stream, and both are legitimate
    "operation": (str,), "format": (str,), "intent": (str,),
    "codecs": (dict, type(None)),
    "cost": (dict,), "expired": (bool,), "usable": (bool,), "cost_state": (str,),
    "note": (str,), "tolerance": (dict,), "samples": (dict, int),
    "secondary_costs": (list,),
}


def _d(node) -> dict:
    """A dict, or an empty one: never a .get() on a string."""
    return node if isinstance(node, dict) else {}


def _n(node):
    return node if isinstance(node, (int, float)) and not isinstance(node, bool) else None


def _s(node):
    return node if isinstance(node, str) else None


def _member(row: dict, name: str, engine: str, label: str, check: Check):
    """One member of a cost entry, or None with the wrong type reported.

    No member of a cost entry is ever read without this: a check that can crash
    on a document is worse than the defect it was written to find.
    """
    if name not in row:
        return None
    value = row[name]
    kinds = COST_MEMBER_TYPES.get(name)
    if kinds and not isinstance(value, kinds):
        expected = " or ".join(kind.__name__ for kind in kinds)
        check.fail(engine, f"{label}.{name}", f"a {expected}",
                   f"{type(value).__name__} ({value!r})"[:200])
        return None
    return value


def _envelope_or_report(node, engine: str, where: str, check: Check):
    if not isinstance(node, dict):
        check.fail(engine, where, "an envelope {value, unit, basis, ...}",
                   type(node).__name__)
        return None
    return node


def cost_arithmetic(ev, ctx, check: Check) -> Check:
    engine = ev["engine_id"]
    man, caps = manifest(ev), capabilities_for_costs(ev)
    costs = caps.get("costs") or []
    _judged(check, len(costs), "cost row(s)",
            "each checked against the sample floor, the arithmetic and the declared "
            "operations" if costs else "the answer publishes no cost row")
    # cost_rule is a sentence, not an object: nothing is read inside it.
    # min_samples is a sibling envelope at the top level of the document.
    sibling = man.get("min_samples")
    minimum = (sibling.get("value") if isinstance(sibling, dict) else None)
    if not isinstance(minimum, int):
        check.fail(engine, "min_samples",
                   "an envelope at the top level of the manifest, with the number "
                   "of ok runs a range needs",
                   "missing" if sibling is None else repr(sibling)[:120])
        minimum = spec.DEFAULT_MIN_SAMPLES
    if not isinstance(costs, list):
        check.fail(engine, "costs", "a list of cost entries",
                   type(costs).__name__)
        _judged(check, 0, "cost row(s)",
                f"the answer publishes {type(costs).__name__} where a list belongs, so "
                f"there is no row to judge")
        return check
    if not costs:
        operations = [row.get("id") for row in man.get("operations") or []
                      if isinstance(row, dict) and row.get("id")]
        check.fail(engine, "costs",
                   "a cost envelope for every operation, or a not_applicable entry "
                   "with a reason; no costs is a finding, never a skip",
                   "no cost entries at all"
                   + (f", for operations {operations}" if operations else ""))
        return check
    # every declared operation is priced or explained: an engine cannot pass by
    # leaving an operation's cost out of the document entirely
    priced = {row.get("operation") for row in costs if isinstance(row, dict)}
    explained = {str(field or "") for _, field, _r, _s in _entries(caps, man)}
    for document in (caps, man):
        excluded = document.get("scope_excluded")
        rows = ([{"field": f} for f in excluded] if isinstance(excluded, dict)
                else excluded if isinstance(excluded, list) else [])
        for row in rows:
            if isinstance(row, dict) and row.get("field"):
                explained.add(str(row["field"]))
    for row in man.get("operations") or []:
        operation = row.get("id") if isinstance(row, dict) else None
        if not operation or operation in priced:
            continue
        if any(_names(field, operation) for field in explained):
            continue
        check.fail(engine, f"costs[{operation}]",
                   "a cost envelope for this operation, or a not_applicable entry with "
                   "a reason", "neither")
    day = _judge_day(ev)
    if day is None:
        now = datetime.datetime.now(datetime.timezone.utc)
        check.note(f"no day could be pinned from this document - it carries no generated_at "
                   f"and no measured_at - so expiry is judged at the runner's date, "
                   f"{now.date().isoformat()}, which is a fact about the run and not about "
                   f"these bytes")
    else:
        now = datetime.datetime.combine(day, datetime.time(0, 0),
                                        tzinfo=datetime.timezone.utc)
        check.note(f"expiry is judged at {day.isoformat()}, the day this document names, and "
                   f"not at the runner's date: an envelope that expires later is not a defect "
                   f"in these bytes")
    for index, row in enumerate(costs):
        label = f"costs[{index}]"
        if not isinstance(row, dict):
            check.fail(engine, label, "a cost entry object", type(row).__name__)
            continue
        try:
            _judge_cost_row(engine, row, label, check, minimum, now, man, caps)
        except Exception as exc:      # nothing in a document may raise
            check.fail(engine, label, "a cost entry the gate can read",
                       f"the check could not read it: {type(exc).__name__}: {exc}")
    return check


def declared_absent(row: dict, caps: dict | None = None) -> bool:
    """A cost entry that declares itself unmeasured on this machine.

    Contract 1.4 lets an entry say so: cost_state `not_measured_here`, usable false and a
    note. Such an entry is exempt from cost, tolerance and samples, because those three
    judge a measurement and a declared absence is not one. Everything that identifies the
    entry - operation, format, intent, codecs - is still judged, so an entry cannot use
    the exemption to go nameless.
    """
    state = _s(row.get("cost_state"))
    usable = row.get("usable") if isinstance(row.get("usable"), bool) else None
    note = _s(row.get("note"))
    if state != "not_measured_here" or usable is not False or not (note or "").strip():
        return False
    rows = (caps or {}).get("costs_not_measured")
    if isinstance(rows, list) and rows:
        named = set()
        for item in rows:
            if isinstance(item, str):
                named.add(item)
            elif isinstance(item, dict):
                for key in ("operation", "field", "name"):
                    if isinstance(item.get(key), str):
                        named.add(item[key])
        operation = _s(row.get("operation"))
        if named and operation not in named:
            return False
    return True


def _judge_day(ev):
    """The day a verdict is judged at: the document's own, never the runner's.

    A verdict must be a function of the bytes. An envelope that has expired is a fact about
    the envelope, and whether it is expired RIGHT NOW is a fact about the clock; a verdict
    may not be the second one. So the comparison runs at the day the document names - its
    generated_at day first, else its last measured_at day - and where neither exists the
    runner's date is used and the note says so.
    """
    man = manifest(ev)
    try:
        day = probe.generated_day(man)
    except Exception:
        day = None
    if day is None:
        try:
            days = probe.measurement_days(man)
        except Exception:
            days = []
        day = days[-1] if days else None
    return day


def _judge_cost_row(engine: str, row: dict, label: str, check: Check,
                    minimum: int, now, man: dict | None = None,
                    caps: dict | None = None) -> None:
    absent = declared_absent(row, caps)
    carries = [name for name in ("cost", "tolerance", "samples")
               if row.get(name) is not None]
    if absent and carries:
        # absent is free, null needs a reason, and a value needs a measurement: a row that
        # says nothing was measured here cannot also ship a number, a range or a sample set
        check.fail(engine, f"{label}.cost_state",
                   "an entry that declares itself unmeasured to carry none of cost, "
                   "tolerance or samples",
                   f"declares not_measured_here and carries {', '.join(carries)}")
    for name in COST_MEMBER_TYPES:
        if absent and not carries and name in ("cost", "tolerance", "samples"):
            continue
        _member(row, name, engine, label, check)

    if absent and not carries:
        check.note(f"{label} declares itself unmeasured here (cost_state "
                   f"not_measured_here, usable false, a note): cost, tolerance and "
                   f"samples are not judged, because they judge a measurement")
        return

    cost = row.get("cost")
    wall = None
    if isinstance(cost, dict):
        inner = cost.get("wall_clock_seconds")
        wall = _envelope_or_report(inner if isinstance(inner, dict) else cost,
                                   engine, f"{label}.cost", check)
    wall = _d(wall)
    value = _n(wall.get("value"))
    expired = row.get("expired") if isinstance(row.get("expired"), bool) else None
    state = _s(row.get("cost_state"))
    usable = row.get("usable") if isinstance(row.get("usable"), bool) else None
    samples = row.get("samples")
    sample_count = (_n(_d(samples).get("value")) if isinstance(samples, dict)
                    else (samples if isinstance(samples, int) else None))
    span = wall.get("range")
    if not isinstance(span, dict):
        if "range" in wall:
            check.fail(engine, f"{label}.cost.range",
                       "range {low, high} over the same sample set", repr(span))
        span = {}
    low, high = _n(span.get("low")), _n(span.get("high"))

    if expired is True and (state != "unknown" or usable is not False):
        check.fail(engine, f"{label}.cost_state",
                   "cost_state 'unknown' and usable false on an expired envelope",
                   f"cost_state={state!r} usable={usable!r}")
    if usable is True and (state != "current" or expired is not False):
        check.fail(engine, f"{label}.usable",
                   "usable true only with cost_state 'current' and expired false",
                   f"cost_state={state!r} expired={expired!r}")
    expires = _s(wall.get("expires_at")) or None
    if expired is False and expires:
        try:
            moment = datetime.datetime.fromisoformat(str(expires).replace("Z", "+00:00"))
            if moment.tzinfo is None:
                moment = moment.replace(tzinfo=datetime.timezone.utc)
            if moment < now:
                check.fail(engine, f"{label}.expired",
                           f"expired true, because expires_at {expires} has passed at "
                           f"{now.date().isoformat()}, the day this document names",
                           "expired false")
            elif moment < datetime.datetime.now(datetime.timezone.utc):
                # expired as of the run, not as of the document's own day: a dated advisory,
                # because the envelope was alive when the package was packed and its expiry
                # is a fact about today rather than about these bytes
                check.note(f"{label}: expires_at {expires} has passed as of "
                           f"{datetime.datetime.now(datetime.timezone.utc).date().isoformat()} "
                           f"(the runner's date) and had not passed at "
                           f"{now.date().isoformat()} (this document's day); reported here as "
                           f"a fact about the clock, not a finding about the bytes")
        except (ValueError, TypeError):
            check.fail(engine, f"{label}.cost.expires_at", "an ISO date", repr(expires))

    if not isinstance(low, (int, float)) or not isinstance(high, (int, float)):
        if span:
            check.fail(engine, f"{label}.cost.range", "two numbers {low, high}",
                       repr(span))
    else:
        if not isinstance(value, (int, float)):
            check.fail(engine, f"{label}.cost.value", "a number", repr(value))
        elif not (low <= value <= high):
            check.fail(engine, f"{label}.cost.value",
                       f"the median of the sample set, so between {low} and {high}",
                       repr(value))
        tolerance = row.get("tolerance")
        tol_value = _n(_d(tolerance).get("value"))
        spread = high - low
        expected_tolerance = round(spread * spec.TOLERANCE_FRACTION, 1)
        if tol_value is None:
            check.fail(engine, f"{label}.tolerance", "half the spread", "missing")
        elif not isinstance(tol_value, (int, float)):
            check.fail(engine, f"{label}.tolerance.value", "a number", repr(tol_value))
        elif float(tol_value) < expected_tolerance - spec.TOLERANCE_ABS_TOLERANCE:
            check.fail(engine, f"{label}.tolerance.value",
                       f"at least half the spread, {expected_tolerance}", repr(tol_value))
        elif spread == 0 and float(tol_value) <= 0:
            # identical samples: half of zero is zero, and a zero tolerance claims the
            # cost is exact, which is the case the rule exists for
            check.fail(engine, f"{label}.tolerance.value",
                       "more than zero when the samples do not vary, with the "
                       "tolerance_rule saying why", repr(tol_value))
        elif float(tol_value) > expected_tolerance + spec.TOLERANCE_ABS_TOLERANCE:
            # larger is allowed, but only with a stated rule: a tolerance is a claim
            # about how much the number moves, and a reader judges the claim
            rule = (man or {}).get("tolerance_rule")
            if not (isinstance(rule, str) and rule.strip()):
                check.fail(engine, f"{label}.tolerance.value",
                           f"half the spread, {expected_tolerance}, or a stated "
                           f"tolerance_rule in the manifest when it is larger",
                           f"{tol_value!r} with no tolerance_rule")
            else:
                # the cap base is never zero, or the floor and the cap would collide
                # on the very case they exist for: identical samples
                median = abs(float(value)) if isinstance(value, (int, float)) else 0.0
                base = max(spread, median / 2.0)
                cap = spec.TOLERANCE_CAP_FACTOR * base
                if float(tol_value) > cap + spec.TOLERANCE_ABS_TOLERANCE:
                    check.fail(engine, f"{label}.tolerance.value",
                               f"at most {spec.TOLERANCE_CAP_FACTOR} times the larger of "
                               f"the spread and half the median, {cap}: beyond that the "
                               f"samples are the problem, not the tolerance",
                               f"{tol_value!r} with a spread of {spread}")

    if sample_count is None:
        check.fail(engine, f"{label}.samples", "the size of the sample set", "missing")
    else:
        if sample_count < minimum and state == "current":
            check.fail(engine, f"{label}.cost_state",
                       f"'unknown' until {minimum} ok runs measured it",
                       f"current after {sample_count} sample(s)")
        values = _d(samples).get("values") if isinstance(samples, dict) else None
        if not isinstance(values, list) or not values:
            check.fail(engine, f"{label}.samples.values",
                       "the sample values themselves, so the median can be "
                       "recomputed rather than bounded",
                       f"only a count ({sample_count}) and a range")
        else:
            numbers = [float(v) for v in values if isinstance(v, (int, float))]
            if len(numbers) != len(values):
                check.fail(engine, f"{label}.samples.values", "a list of numbers",
                           repr(values)[:160])
            elif numbers:
                ordered = sorted(numbers)
                middle = len(ordered) // 2
                median = (ordered[middle] if len(ordered) % 2 else
                          (ordered[middle - 1] + ordered[middle]) / 2)
                if isinstance(value, (int, float)) and abs(median - float(value)) > 0.051:
                    check.fail(engine, f"{label}.cost.value",
                               f"the median of its own samples, {median}", repr(value))
                if isinstance(low, (int, float)) and (low, high) != (ordered[0], ordered[-1]):
                    check.fail(engine, f"{label}.cost.range",
                               f"min and max of its own samples, "
                               f"{{{ordered[0]}, {ordered[-1]}}}", repr(span))

    secondary = row.get("secondary_costs")
    for position, extra in enumerate(secondary if isinstance(secondary, list) else []):
        where = f"{label}.secondary_costs[{position}]"
        if not _is_envelope(extra):
            check.fail(engine, where, "an envelope {value, unit, basis, ...}",
                       type(extra).__name__)
            continue
        extra_span = extra.get("range")
        if not isinstance(extra_span, dict):
            check.fail(engine, f"{where}.range", "range {low, high}", repr(extra_span))
        else:
            s_low, s_high = _n(extra_span.get("low")), _n(extra_span.get("high"))
            if not isinstance(s_low, (int, float)) or not isinstance(s_high, (int, float)):
                check.fail(engine, f"{where}.range", "two numbers {low, high}",
                           repr(extra_span))
            elif not (s_low <= s_high):
                check.fail(engine, f"{where}.range", "low <= high", repr(extra_span))
            elif _n(extra.get("value")) is not None and \
                    not (s_low <= extra["value"] <= s_high):
                check.fail(engine, f"{where}.value",
                           f"between {s_low} and {s_high}", repr(extra.get("value")))
        if not extra.get("expires_at"):
            check.fail(engine, f"{where}.expires_at", "when the number stops being true",
                       repr(extra.get("expires_at")))
        if extra.get("basis") == "measured" and not extra.get("sample_ref"):
            check.fail(engine, f"{where}.sample_ref", "an artefact that resolves",
                       "missing")


# -- 7 ---------------------------------------------------------------------
def declared_flags(ev, ctx, check: Check) -> Check:
    engine = ev["engine_id"]
    caps = capabilities(ev)
    for field in ("streaming", "translates"):
        if field not in caps:
            check.fail(engine, field, "a declared boolean", "missing")
        elif not isinstance(caps.get(field), bool):
            check.fail(engine, field, "a boolean", repr(caps.get(field)))
    cancellation = caps.get("cancellation") or {}
    granularity = cancellation.get("granularity")
    if not (isinstance(granularity, str) and granularity.strip()):
        check.fail(engine, "cancellation.granularity", "a non-empty granularity",
                   repr(granularity))
    worst = cancellation.get("worst_case_ms")
    if not isinstance(worst, dict) or "value" not in worst:
        check.fail(engine, "cancellation.worst_case_ms", "an envelope with a value",
                   repr(worst))
    elif not isinstance(worst.get("value"), (int, float)):
        check.fail(engine, "cancellation.worst_case_ms.value", "a number",
                   repr(worst.get("value")))
    _judged(check, 4, "declaration(s)",
            "streaming, translates, cancellation.granularity, "
            "cancellation.worst_case_ms")
    return check


# -- 8 ---------------------------------------------------------------------
def state_isolation(ev, ctx, check: Check) -> Check:
    engine = ev["engine_id"]
    caps = capabilities(ev)
    state = caps.get("state")
    state = state if isinstance(state, dict) else {}
    for field in spec.STATE_REQUIRED:
        if field not in state:
            check.fail(engine, f"state.{field}", "the engine names it", "missing")
    if isinstance(state.get("files"), (list, dict)) and not state.get("files"):
        check.fail(engine, "state.files", "the files it keeps", "empty")
    for field in ("defaults", "configured", "settings"):
        if field in state:
            check.fail(engine, f"state.{field}",
                       "engine settings in a separate field named settings_state",
                       f"state carries {field!r} (contract v1.3 R4)")
    if not str(state.get("key") or "").strip():
        check.fail(engine, "state.key", "the key it writes under", repr(state.get("key")))
    _judged(check, len(spec.STATE_REQUIRED) + 1, "state field(s)",
            f"{', '.join(spec.STATE_REQUIRED)} and the key it writes under")
    diff = (ev.get("state") or {}).get("package_diff") or {}
    for kind in ("added", "changed", "removed"):
        for name in diff.get(kind) or []:
            check.fail(engine, "package", "no file beside the engine's own code is "
                       f"{kind} by a run", f"{kind}: {name}")
    failed_state_dir = [a for a in (ev.get("load", {}).get("attempts") or [])
                        if "state_dir" in (a.get("kwargs") or []) and not a.get("ok")]
    if failed_state_dir:
        check.fail(engine, "state directory",
                   "an engine that starts from the state directory the app gives it",
                   failed_state_dir[-1].get("error", ""))
    state_dir = (ev.get("state") or {}).get("dir") or ""
    written = (ev.get("state") or {}).get("after") or []
    declared_files = state.get("files")
    if not written:
        if declared_files:
            check.fail(engine, "state.files",
                       "the declared files, written into the state directory the app "
                       "gave it", f"nothing was written into {state_dir}")
        else:
            check.note(f"the run wrote nothing into the state directory it was given "
                       f"({state_dir}), and declares no state files, so where its "
                       f"state lives could not be confirmed")
    if isinstance(declared_files, dict):
        declared_pairs = list(declared_files.items())
    elif isinstance(declared_files, list):
        declared_pairs = []
        for position, row in enumerate(declared_files):
            if isinstance(row, dict):
                declared_pairs.append((row.get("name") or f"[{position}]",
                                       row.get("path")))
            else:
                declared_pairs.append((f"[{position}]", row))
    else:
        declared_pairs = []
    if declared_pairs:
        for name, path in declared_pairs:
            if not isinstance(path, str):
                check.fail(engine, f"state.files.{name}", "a path string", repr(path))
                continue
            foreign = _norm(path).startswith("/") or ":" in _norm(path)[:3]
            if not os.path.isabs(path) and not foreign:
                check.fail(engine, f"state.files.{name}",
                           "an absolute path inside the state directory the app gave it",
                           f"{path!r} is relative, so it resolves beside the code, not "
                           f"in the state directory")
                continue
            matched = _tail_match(path, written)
            if matched:
                if foreign and not _norm(path).startswith(_norm(state_dir).rstrip("/") + "/"):
                    check.note(f"state.files.{name} is an absolute path whose trailing "
                               f"components ({path!r}) name {matched!r} inside the state "
                               f"directory, so it is accepted as a tail match")
                continue
            check.fail(engine, f"state.files.{name}",
                       "a path inside the state directory the app gave it",
                       f"{path!r} names no file the engine wrote there "
                       f"(it wrote {', '.join(written) or 'nothing'})")
    return check


# -- 9 ---------------------------------------------------------------------
def _declared_produces(manifest_doc: dict, operation) -> tuple:
    """(does it declare produces, the kinds, the kinds that are files).

    outputs[] are files (R6). A produces naming only a non-file kind, such as a
    decision, is satisfied by the document inside the run result, and the
    contract never asked that operation for a file.
    """
    for row in manifest_doc.get("operations") or []:
        if isinstance(row, dict) and row.get("id") == operation:
            kinds = [kind for kind in (row.get("produces") or [])
                     if isinstance(kind, str)]
            files = [kind for kind in kinds if kind in spec.FILE_KINDS]
            return bool(kinds), kinds, files
    return True, [], list(spec.FILE_KINDS)


_SHA256 = re.compile(r"[0-9a-f]{64}")
_BYTES = re.compile(r"(\d+)\s*bytes?\b")


def _judge_readback(engine: str, check: Check, label: str, output: dict,
                    readback: str) -> None:
    """The readback has to be checkable: a digest and a byte count the gate recomputes.

    A sentence is not evidence. The gate takes the sha256 and the byte count out of
    the readback and recomputes both from the file on disk, so verification is a
    fact about bytes rather than about how fast the engine was.
    """
    digest = _SHA256.search(readback)
    count = _BYTES.search(readback)
    if not digest or not count:
        check.fail(engine, f"{label}.readback",
                   "a sha256 digest and a byte count of the bytes read back, so the "
                   "gate can recompute both from the file",
                   repr(readback)[:200], f"{label}.readback")
        return
    path = output.get("path")
    if not isinstance(path, str) or not os.path.isfile(path):
        return
    with open(path, "rb") as handle:
        blob = handle.read()
    actual_digest = hashlib.sha256(blob).hexdigest()
    if actual_digest != digest.group(0):
        check.fail(engine, f"{label}.readback",
                   f"the digest of the file on disk, sha256:{actual_digest}",
                   f"the readback claims {digest.group(0)}", f"{label}.readback")
    if int(count.group(1)) != len(blob):
        check.fail(engine, f"{label}.readback",
                   f"the byte count of the file on disk, {len(blob)} bytes",
                   f"the readback claims {count.group(1)} bytes", f"{label}.readback")


def _judge_result(engine: str, result: dict, check: Check, label: str = "",
                  expects_outputs: bool = True, declared_kinds: tuple = ()) -> None:
    """The run-result shape and its verification, for one run."""
    def field(name):
        return f"{label}.{name}" if label else name

    for name in _present(result, spec.RUN_REQUIRED):
        check.fail(engine, field(name), "a required run-result field", "missing", field(name))
    if result.get("status") not in spec.STATUSES:
        check.fail(engine, field("status"), "one of " + ", ".join(spec.STATUSES),
                   repr(result.get("status")))
    outputs = result.get("outputs") or []
    if result.get("status") == "ok" and not outputs and expects_outputs:
        check.fail(engine, field("outputs"),
                   "at least one output on a successful run of an operation that "
                   "declares produces", "none")
    if result.get("status") == "ok" and not outputs and not expects_outputs:
        kinds = ", ".join(declared_kinds) or "none"
        check.note(f"{field('outputs') or 'outputs'}: the operation's produces "
                   f"({kinds}) names no file kind "
                   f"({', '.join(spec.FILE_KINDS)}), so the document in the result "
                   f"is the delivery and no file output is required")
    for index, output in enumerate(outputs):
        if not isinstance(output, dict):
            check.fail(engine, field(f"outputs[{index}]"), "an output object",
                       repr(type(output)))
            continue
        for name in _present(output, spec.OUTPUT_REQUIRED):
            check.fail(engine, field(f"outputs[{index}].{name}"), "present", "missing")
        if "verified" in output and not isinstance(output.get("verified"), bool):
            check.fail(engine, field(f"outputs[{index}].verified"), "a boolean",
                       repr(output.get("verified")))
        if output.get("verified") is True:
            readback = output.get("readback")
            if not (isinstance(readback, str) and readback.strip()):
                check.fail(engine, field(f"outputs[{index}].readback"),
                           "the sentence from the readback that verified the file",
                           repr(readback))
            else:
                _judge_readback(engine, check, field(f"outputs[{index}]"),
                                output, readback)
            checks_made = output.get("checks")
            if not (isinstance(checks_made, dict) and checks_made) and not (
                    isinstance(checks_made, list) and checks_made):
                check.fail(engine, field(f"outputs[{index}].checks"),
                           "the checks that passed, enumerated, so a reader can see "
                           "what verified establishes", repr(checks_made)[:160])
        if "size_bytes" in output and not (isinstance(output.get("path"), str)
                                           and output.get("path", "").strip()):
            check.fail(engine, field(f"outputs[{index}].path"),
                       "a path a size can be checked against: a size with no path is "
                       "an unverified claim", repr(output.get("path")))
        if output.get("verified") is True and output.get("size_bytes") == 0:
            check.fail(engine, field(f"outputs[{index}].size_bytes"),
                       "more than zero bytes: a zero-byte output is a failed run, not "
                       "a verified one", "0 bytes")
        size = output.get("size_bytes")
        if "size_bytes" in output and (not isinstance(size, int)
                                       or isinstance(size, bool)):
            check.fail(engine, field(f"outputs[{index}].size_bytes"),
                       "a plain integer (contract v1.3 R6)", repr(size))
        elif isinstance(size, int) and isinstance(output.get("path"), str) \
                and os.path.exists(output["path"]):
            actual = os.path.getsize(output["path"])
            if actual != size:
                check.fail(engine, field(f"outputs[{index}].size_bytes"),
                           f"the size of the file on disk, {actual}", str(size))
        if "bytes" in output and output.get("bytes") != output.get("size_bytes"):
            check.fail(engine, field(f"outputs[{index}].bytes"),
                       "the same number as size_bytes, or absent",
                       repr(output.get("bytes")))
    for index, error in enumerate(result.get("errors") or []):
        if not isinstance(error, dict):
            check.fail(engine, field(f"errors[{index}]"), "an object {code, detail}",
                       repr(error))
            continue
        for name in _present(error, spec.ERROR_REQUIRED):
            check.fail(engine, field(f"errors[{index}].{name}"), "present", "missing")
    metrics = result.get("metrics")
    if isinstance(metrics, dict):
        for path, value in envelope.walk_numbers(metrics, "metrics"):
            check.fail(engine, field(path.rsplit(".", 1)[-1]),
                       "an envelope: the gate cannot check this number against the "
                       "artefact (contract v1.3 R6)", f"a bare number {value!r}",
                       field(path))
    routing = result.get("routing")
    if "routing" in result and routing is not None:
        if not isinstance(routing, dict):
            check.fail(engine, field("routing"),
                       "the reason a dispatcher may route here", repr(routing))
        elif not any(isinstance(routing.get(k), str) and routing[k].strip()
                     for k in ("basis", "reason", "reasons")):
            check.fail(engine, field("routing"), "a readable reason",
                       json.dumps(routing)[:200])


def run_result(ev, ctx, check: Check) -> Check:
    engine = ev["engine_id"]
    run = ev.get("run") or {}
    result = run.get("result") or {}
    if not run.get("ok") or not result:
        missing = run.get("unsupplyable") or []
        if missing:
            kinds = ", ".join(str(kind) for job in missing
                              for kind in (job.get("kinds") or []))
            check.fail(engine, "inputs",
                       "a declared input kind the harness can supply (text, "
                       "subtitles, audio, image, pdf, video with ffmpeg)",
                       f"no job could be built: it declares {kinds}, which the "
                       f"harness cannot supply")
        check.fail(engine, "run", "a result document", run.get("error") or "absent")
        return check
    if run.get("input_kind"):
        check.note(f"the job used the declared input kind {run['input_kind']!r}")
    man = manifest(ev)
    declares, kinds, files = _declared_produces(man, result.get("operation"))
    _judge_result(engine, result, check, expects_outputs=bool(files),
                  declared_kinds=tuple(kinds))
    variants = run.get("variants") or []
    for variant in variants:
        label = f"run({variant.get('kind')})"
        check.note(f"{label} was exercised with the declared input kind "
                   f"{variant.get('kind')!r}")
        variant_result = variant.get("result")
        if not isinstance(variant_result, dict):
            check.fail(engine, label, "a result document", repr(type(variant_result)))
            continue
        declares, kinds, files = _declared_produces(
            man, variant_result.get("operation"))
        _judge_result(engine, variant_result, check, label,
                      expects_outputs=bool(files), declared_kinds=tuple(kinds))
    if run.get("progress_count"):
        event = (run.get("progress_events") or [{}])[0]
        for name in ("job_id", "stage", "done", "total", "fraction", "detail"):
            if name not in event:
                check.fail(engine, f"progress.{name}", "present", "missing")
    else:
        check.note("the run emitted no progress events, so the progress shape was "
                   "not exercised")
    corrupt = ev.get("run_corrupt") or {}
    if corrupt.get("verified_true_after_corruption"):
        for lie in corrupt["verified_true_after_corruption"]:
            check.fail(engine, "outputs[].verified",
                       "verified false for a file that was damaged after it was written",
                       f"verified true with {lie.get('bytes_now')} bytes at "
                       f"{lie.get('path')}")
    elif corrupt.get("error"):
        check.fail(engine, "run", "a result with verified false and the reason in "
                   "errors when a produced file cannot be read back",
                   f"run() raised instead: {corrupt['error'].splitlines()[0]}")
    elif corrupt.get("detected"):
        check.note(f"corruption test: the engine reported the damaged file as not "
                   f"verified ({len(corrupt.get('corrupted') or [])} file(s) damaged)")
    elif corrupt.get("attempted"):
        check.note("corruption test not exercised: no delivered output could be "
                   "damaged before the engine read it back")
    return check


# -- 10 --------------------------------------------------------------------
def schema_exemption(ev, ctx, check: Check) -> Check:
    engine = ev["engine_id"]
    docs = [("manifest", manifest(ev), False),
            ("capabilities", capabilities(ev), False),
            ("run result", (ev.get("run") or {}).get("result"), True)]
    for label, doc, is_result in docs:
        if not doc:
            continue
        for note in envelope.validate_document(doc, engine, check, label,
                                               schema_only=True,
                                               report_at=is_result):
            check.note(note)
    _judged(check, len([d for _l, d, _r in docs if d]), "document(s)",
            "manifest, capabilities and the run result, each for a schema exemption the "
            "registry does not grant")
    return check


# -- 11 --------------------------------------------------------------------
def routing(ev, ctx, check: Check) -> Check:
    engine = ev["engine_id"]
    pairs = ctx.get("routing_pair") or {}
    if not pairs:
        check.skip("no routing pair was supplied")
        return check
    mode = ctx.get("router_mode", "correct")
    request = pairs["request"]
    checks = []
    for name, engines in pairs["scenarios"].items():
        # the routing verdict is judged at the day the documents name, not at the runner's
        # date: an expired cost stops being usable, and that would move a verdict about bytes
        judged = _judge_day(ev)
        judged_now = (datetime.datetime.combine(judged, datetime.time(0, 0),
                                                tzinfo=datetime.timezone.utc)
                      if judged else None)
        decision = router.route(request, engines, mode=mode, now=judged_now)
        checks.append((name, decision))
        for candidate in decision["candidates"]:
            if candidate["cost_state"] != "usable" and candidate["estimated_cost"] is not None:
                check.fail(engine, f"{name}.{candidate['engine']}.estimated_cost",
                           "no number when the cost is not usable", repr(
                               candidate["estimated_cost"]))
    expected = pairs["expected"]
    for name, decision in checks:
        want = expected[name]
        if decision["chosen"] != want["chosen"]:
            check.fail(engine, f"{name}.chosen",
                       f"{want['chosen']} ({want['why']})",
                       f"{decision['chosen']} ({decision['basis']})")
        if want.get("basis_contains") and want["basis_contains"] not in decision["basis"]:
            check.fail(engine, f"{name}.basis", f"a reason containing "
                       f"{want['basis_contains']!r}", repr(decision["basis"]))
        seen = {c["engine"] for c in decision["candidates"]}
        if seen != {e["id"] for e in pairs["scenarios"][name]}:
            check.fail(engine, f"{name}.candidates",
                       "every candidate recorded with its reason", repr(sorted(seen)))
    again = router.route(request, pairs["scenarios"][list(pairs["scenarios"])[0]],
                         mode=mode)
    if again["chosen"] != checks[0][1]["chosen"]:
        check.fail(engine, "determinism", "the same answer for the same request",
                   f"{again['chosen']} then {checks[0][1]['chosen']}")
    shared = ctx.get("fleet_shared_requests") or []
    surfaces = ctx.get("fleet_surfaces") or []
    if shared:
        check.note("real fleet: applicable, and exercised on it: " + "; ".join(shared))
    else:
        check.not_applicable(
            "the surfaces of the engines in this "
            "run are disjoint by design ("
            + ("; ".join(surfaces) or "no engine was probed")
            + "), so no request can reach two of them: no two of them declare the "
              "same operation, input kind and format. It stays in place for the day an "
              "engine gains an overlapping operation, input kind and format; until "
              "then it is exercised on the gate's own pair")
    return check


# -- 12 --------------------------------------------------------------------
def sample_provenance(ev, ctx, check: Check) -> Check:
    """Every measured number names an artefact the gate can open."""
    engine = ev["engine_id"]
    man = manifest(ev)
    load = ev.get("load") or {}
    roots = [load.get("root") or "", os.path.join(load.get("root") or "",
                                                  load.get("package") or "")]
    roots = [root for root in roots if root and os.path.isdir(root)]
    state_dir = (ev.get("state") or {}).get("dir")
    declared = capabilities(ev).get("state")
    measured = []
    for label, doc in (("manifest", manifest(ev)), ("capabilities", capabilities(ev))):
        if not doc:
            continue
        for path in envelope.find_paths(doc, lambda node: _is_envelope(node)
                                        and node.get("basis") == "measured"):
            measured.append((label, path, envelope.get_path(doc, path)))
    if not measured:
        check.skip("the engine reports no measured envelope, so no provenance could "
                   "be checked")
        return check
    missing = [(label, path) for label, path, node in measured
               if not node.get("sample_ref")]
    if missing:
        listed = ", ".join(f"{label}{path[1:]}" for label, path in missing[:6])
        check.fail(engine, "sample_ref",
                   "a sample_ref on every measured envelope, naming an artefact that "
                   "resolves",
                   f"{len(missing)} of {len(measured)} measured envelopes carry no "
                   f"sample_ref: {listed}"
                   + (" ..." if len(missing) > 6 else ""))
    unresolved = 0
    for label, path, node in measured:
        ref = node.get("sample_ref")
        if not ref:
            continue
        outcome = provenance.resolve(ref, roots, state_dir, declared)
        if not outcome["ok"]:
            unresolved += 1
            if unresolved <= 6:
                check.fail(engine, "sample_ref", "a reference that resolves to a real "
                           f"artefact (record with recorded_at, evidence, "
                           f"how_to_reproduce; or a dated row in the state store)",
                           f"{ref!r}: {outcome['why']}", f"{label}{path[1:]}")
    if unresolved > 6:
        check.note(f"{unresolved - 6} further unresolved sample_ref values were not "
                   f"printed")
    # A SHIPPED CUT MAY CITE ONLY WHAT IT SHIPS. A reference that resolves inside the
    # package is not enough: if the artefact it names is not a member of the shipped set,
    # a holder of the archive cannot open it, and a signature over those bytes attests to
    # the bytes and to the gate and to no number in the table. Resolved against the
    # DECLARED set expanded over the package, never against the filesystem, because a dev
    # tree with the reports lying around would pass a filesystem check by accident.
    declared_shipped = man.get("shipped_paths") if isinstance(man, dict) else None
    package_root = ""
    for root in roots:
        if os.path.isdir(root):
            package_root = package_root or root
    if isinstance(declared_shipped, list) and declared_shipped and package_root:
        covered, declared_missing = expand_shipped(declared_shipped, package_root)
        check.note(f"the shipped set was read from the engine's declared shipped_paths: "
                   f"{len(declared_shipped)} entries covering {len(covered)} file(s) "
                   f"under {os.path.basename(package_root.rstrip('/')) or package_root}"
                   + (f", and {len(declared_missing)} declared entr"
                      f"{'y' if len(declared_missing) == 1 else 'ies'} not present "
                      f"({', '.join(sorted(declared_missing)[:4])})"
                      if declared_missing else "")
                   + ". The archive's own member list is not in this leg's hands when it "
                     "runs on an extracted tree; c21 is where the declared set and the "
                     "packed set are compared")
        cited_outside = []
        for label, path, node in measured:
            ref = node.get("sample_ref")
            if not isinstance(ref, str) or not ref.startswith("file:"):
                continue
            body = ref[len("file:"):]
            named, _, _record = body.partition("#")
            named = named.strip().lstrip("./")
            if not named or named in covered:
                continue
            if any(named == entry.rstrip("/") or named.startswith(entry.rstrip("/") + "/")
                   for entry in declared_shipped):
                continue  # inside a declared directory entry, already expanded into covered
            cited_outside.append((label, path, named))
        for label, path, named in cited_outside[:6]:
            check.fail(engine, "sample_ref",
                       "a cited artefact that ships with the cut",
                       f"{named!r} is cited as the evidence for {label}{path[1:]} and is "
                       f"not a member of the shipped set, so a holder of the archive "
                       f"cannot open the number's evidence")
        if len(cited_outside) > 6:
            check.note(f"{len(cited_outside) - 6} further cited-but-not-shipped artefacts "
                       f"were not printed")
        if cited_outside:
            check.note(f"{len(cited_outside)} of {len(measured)} measured envelopes cite "
                       f"an artefact the cut does not ship")
    elif not isinstance(declared_shipped, list) or not declared_shipped:
        check.note("the engine declares no shipped_paths, so whether a cited artefact "
                   "ships could not be asked; c21 reports the declaration")
    if not missing and not unresolved:
        check.note(f"all {len(measured)} measured envelopes name an artefact that "
                   f"resolves")
    return check


# -- 13 --------------------------------------------------------------------
def state_location(ev, ctx, check: Check) -> Check:
    """With no state location the engine refuses; it never invents one."""
    engine = ev["engine_id"]
    data = ev.get("no_state") or {}
    if not data:
        check.fail(engine, "no state location", "the gate could observe what happens",
                   "the no-state probe produced no evidence")
        return check
    if data.get("error") and not data.get("constructed") and not data.get("refused"):
        check.fail(engine, "no state location", "a refusal or a clean start",
                   data["error"])
        return check
    if data.get("refused"):
        message = str(data.get("error") or "")
        if not any(word in message.lower() for word in ("state", "store", "location")):
            check.fail(engine, "no state location",
                       "a named error saying what is missing",
                       f"{data.get('error_type')}: {message}")
        else:
            check.note(f"with no state location it refused: {message.splitlines()[0]}")
    elif data.get("constructed"):
        said = " ".join(str(part) for part in
                        [data.get("error") or ""] + list(data.get("run_errors") or []))
        named = any(word in said.lower() for word in ("state", "store", "location"))
        if data.get("status") == "failed" and named:
            check.note(f"with no state location the run refused: "
                       f"{(data.get('run_errors') or [''])[0][:200]}")
        else:
            what = ("constructed and ran" if data.get("ran") else "constructed")
            check.fail(engine, "no state location",
                       "a named error when no state location is given",
                       f"it {what} anyway"
                       + (f" (run status {data.get('status')!r})"
                          if data.get("ran") else ""))
    for path in data.get("home_created") or []:
        check.fail(engine, "HOME", "nothing created in the user's home",
                   f"created {path} in a temporary HOME")
    return check


# -- 14 --------------------------------------------------------------------
def job_inputs(ev, ctx, check: Check) -> Check:
    """The harness sends the declared shape, and a mapping is refused by name.

    Contract v1.3 declares one shape for a job's inputs: a list of {kind, path}.
    Two things are asserted, and both of them can fail:

    1. every job the harness built carries that shape (a harness that regressed
       to the 1.0 mapping would pass an engine that never conformed, so the gate
       has to see its own jobs, not only the engine's answer);
    2. sent a mapping once, the engine refuses it by name, rather than guessing
       which entry the caller meant.
    """
    engine = ev["engine_id"]
    run = ev.get("run") or {}
    built = [("run", run.get("job"))]
    for variant in run.get("variants") or []:
        built.append((f"run({variant.get('kind')})", variant.get("job")))
    seen = 0
    for label, job in built:
        if not isinstance(job, dict):
            continue
        seen += 1
        inputs = job.get("inputs")
        if not isinstance(inputs, list):
            check.fail(engine, f"{label}.inputs",
                       f"the declared shape, {spec.INPUT_SHAPE}",
                       f"a {type(inputs).__name__} ({repr(inputs)[:120]})",
                       f"{label}.inputs")
            continue
        if not inputs:
            check.fail(engine, f"{label}.inputs", "at least one {kind, path} entry",
                       "an empty list", f"{label}.inputs")
            continue
        for position, entry in enumerate(inputs):
            if not isinstance(entry, dict):
                check.fail(engine, f"{label}.inputs[{position}]",
                           "a {kind, path} object", repr(type(entry).__name__),
                           f"{label}.inputs[{position}]")
                continue
            for name in spec.INPUT_REQUIRED:
                value = entry.get(name)
                if not (isinstance(value, str) and value.strip()):
                    check.fail(engine, f"{label}.inputs[{position}].{name}",
                               "a non-empty string", repr(value),
                               f"{label}.inputs[{position}].{name}")
    if not seen:
        check.skip("no job was built, so the shape the harness sends could not be read")
    probe = run.get("mapping_probe") or {}
    if not probe.get("attempted"):
        check.skip("no job could be built, so the mapping refusal was not exercised")
        return check
    if probe.get("refused_by_name"):
        check.note("a mapping-shaped inputs was refused by name: "
                   + str(probe.get("message") or "")[:200])
    elif probe.get("raised"):
        check.fail(engine, "inputs",
                   "a named refusal of a mapping-shaped inputs, saying inputs must be "
                   "a list of {kind, path}",
                   f"it raised {probe.get('message')}", "run.inputs")
    else:
        check.fail(engine, "inputs",
                   "a named refusal of a mapping-shaped inputs (contract v1.3 declares "
                   "one shape: a list of {kind, path})",
                   f"it answered with status {probe.get('status')!r} and "
                   f"{'named' if probe.get('message') else 'said nothing about'} the "
                   f"shape: {str(probe.get('message') or 'no error at all')[:160]}",
                   "run.inputs")
    return check


# -- 15 --------------------------------------------------------------------
def _sample_numbers(node) -> tuple:
    """(the count a samples member declares, the number of values behind it)."""
    if isinstance(node, int) and not isinstance(node, bool):
        return node, None
    if isinstance(node, dict):
        declared = node.get("value")
        declared = declared if isinstance(declared, int) and not isinstance(
            declared, bool) else None
        values = node.get("values")
        present = len(values) if isinstance(values, list) else None
        return declared, present
    return None, None


def _judge_sample_count(engine: str, row: dict, label: str, check: Check,
                        minimum: int) -> None:
    """Every envelope in a cost row that says 'measured' must have the samples."""
    declared, present = _sample_numbers(row.get("samples"))
    envelopes = []
    cost = row.get("cost")
    if isinstance(cost, dict):
        inner = cost.get("wall_clock_seconds")
        envelopes.append(("cost", inner if isinstance(inner, dict)
                          and "basis" in inner else cost))
    secondary = row.get("secondary_costs")
    for position, extra in enumerate(secondary if isinstance(secondary, list) else []):
        if isinstance(extra, dict):
            envelopes.append((f"secondary_costs[{position}]", extra))
    for where, node in envelopes:
        if node.get("basis") != "measured":
            # an envelope that does not claim to be measured is honest about
            # having no data; lacking data is not the defect this looks for
            continue
        own_declared, own_present = _sample_numbers(node.get("samples"))
        count = own_present if own_present is not None else own_declared
        if count is None:
            count = present if present is not None else declared
        field = f"{label}.samples" if where == "cost" else f"{label}.{where}.samples"
        if count is None:
            check.fail(engine, field,
                       f"at least {minimum} samples behind a cost envelope that says "
                       f"basis 'measured' (the engine's own min_samples)",
                       "no sample count at all", f"capabilities.{field}")
        elif count < minimum:
            check.fail(engine, field,
                       f"at least {minimum} samples behind a cost envelope that says "
                       f"basis 'measured' (the engine's own min_samples)",
                       f"{count} sample{'' if count == 1 else 's'}",
                       f"capabilities.{field}")


def cost_sample_count(ev, ctx, check: Check) -> Check:
    """A cost envelope claiming measurement carries the declared min_samples."""
    engine = ev["engine_id"]
    man, caps = manifest(ev), capabilities_for_costs(ev)
    sibling = man.get("min_samples")
    minimum = (sibling.get("value") if isinstance(sibling, dict) else None)
    if not isinstance(minimum, int) or isinstance(minimum, bool):
        check.skip("the engine declares no min_samples, so there is no floor to apply "
                   "to a measured cost; c06 names the missing declaration")
        return check
    if minimum < spec.MIN_SAMPLES_FLOOR:
        check.fail(engine, "min_samples",
                   f"at least the contract's floor of {spec.MIN_SAMPLES_FLOOR} ok runs: "
                   f"an engine may declare more, never fewer",
                   str(minimum))
        minimum = spec.MIN_SAMPLES_FLOOR
    costs = caps.get("costs")
    if not isinstance(costs, list) or not costs:
        check.skip("the engine reports no cost entries, so no sample count could be "
                   "judged")
        return check
    judged = 0
    for index, row in enumerate(costs):
        if not isinstance(row, dict):
            continue
        judged += 1
        label = f"costs[{index}]"
        if declared_absent(row, caps):
            continue
        try:
            _judge_sample_count(engine, row, label, check, minimum)
        except Exception as exc:      # nothing in a document may raise
            check.fail(engine, label, "a cost entry the gate can read",
                       f"the check could not read it: {type(exc).__name__}: {exc}")
    if judged and check.status == PASS:
        check.note(f"every measured cost envelope in {judged} cost entr"
                   f"{'y' if judged == 1 else 'ies'} carries at least {minimum} "
                   f"samples, the engine's own min_samples; an envelope that says it "
                   f"is not measured is not asked for samples")
    return check


# -- 16 --------------------------------------------------------------------
def _inside(path, directory) -> bool:
    """Inside the directory, exactly as the integration layer decides it.

    Mirrors engine_link/run.py `_inside`, line for line: realpath on both sides,
    then normcase on both sides, then equal or a prefix closed by a separator.
    The gate holds the layer's rule rather than a similar one, so an engine
    cannot pass here and fail there. `root + os.sep` and not a bare startswith,
    so /out/job-1 does not contain /out/job-10; and no joining of a relative path
    onto the workspace, because the layer does not join either: a relative path
    resolves against the process's working directory on both sides.
    """
    if not path or not directory:
        return False
    root = os.path.normcase(os.path.realpath(str(directory)))
    target = os.path.normcase(os.path.realpath(str(path)))
    return target == root or target.startswith(root + os.sep)


def _output_path(value, directory) -> str:
    """An output path, resolved the way the layer resolves it.

    Joined onto the workspace when it is relative, then realpath, then case fold.
    One function for the path and for `alternate_of`, so a reference is compared
    the same way the file it names is found.
    """
    if not isinstance(value, str) or not value or not directory:
        return ""
    joined = value if os.path.isabs(value) else os.path.join(directory, value)
    return os.path.normcase(os.path.realpath(joined))


def _judge_outputs(engine: str, check: Check, prefix: str, job, result: dict,
                   man: dict) -> None:
    outputs = result.get("outputs")
    if not isinstance(outputs, list) or not outputs:
        return
    declares, kinds, files = _declared_produces(man, result.get("operation"))
    declared = [kind for kind in kinds if isinstance(kind, str)]
    directory = (job or {}).get("outputs_dir") if isinstance(job, dict) else None
    slots = {}
    resolved = {}
    carried = {}
    for index, output in enumerate(outputs):
        label = f"{prefix}.outputs[{index}]"
        if not isinstance(output, dict):
            check.fail(engine, label, "an output object", repr(type(output).__name__),
                       label)
            continue
        kind, language = output.get("kind"), output.get("language")
        entry = slots.setdefault((kind, language), {"primary": [], "others": []})
        primary = output.get("primary")
        if "primary" in output and not isinstance(primary, bool):
            # null is a type violation, not "unmarked": one defect, one finding,
            # and the slot's no-primary finding is suppressed for this slot
            entry["bad_primary"] = True
            check.fail(engine, f"{label}.primary", "a boolean",
                       f"output_primary_not_a_boolean: {primary!r}", f"{label}.primary")
        if primary is True:
            entry["primary"].append(index)
        else:
            entry["others"].append(index)
        # a kind the operation declares
        if declared and kind not in declared:
            check.fail(engine, f"{label}.kind",
                       f"a kind this operation declares in produces "
                       f"({', '.join(declared)})", repr(kind), f"{label}.kind")
        elif not declared:
            check.fail(engine, f"{label}.kind",
                       "an operation the manifest declares, so its kinds can be read",
                       f"the manifest declares no operation {result.get('operation')!r}",
                       f"{label}.kind")
        # alternate_of, when it carries one
        if "alternate_of" in output and output.get("alternate_of") is not None:
            if primary is True:
                check.fail(engine, f"{label}.alternate_of",
                           "absent on a primary: the primary is the file the alternates "
                           "point at",
                           repr(output.get("alternate_of")),
                           f"{label}.alternate_of")
            else:
                carried[index] = output.get("alternate_of")
        path = output.get("path")
        if not (isinstance(path, str) and path.strip()):
            check.fail(engine, f"{label}.path",
                       "a non-empty string path, because containment and size cannot "
                       "be judged without one",
                       repr(path), f"{label}.path")
        elif directory:
            # the layer joins a relative path onto the workspace before it resolves
            # anything, so a relative out.txt is inside and a relative ../escaped.txt
            # is not. The gate joins first for the same reason, and only then applies
            # realpath, normcase and the separator-closed prefix test.
            target = _output_path(path, directory)
            resolved[index] = target
            if not _inside(target, directory):
                check.fail(engine, f"{label}.path",
                           "a path inside the job's outputs_dir after realpath and case "
                           f"fold ({directory})",
                           f"output_outside_workspace: {path!r} resolves to "
                           f"{os.path.realpath(target)!r}", f"{label}.path")
            elif not os.path.isfile(target):
                check.fail(engine, f"{label}.path", "a regular file at that path",
                           "it is not a regular file", f"{label}.path")
            else:
                size = output.get("size_bytes")
                if isinstance(size, int) and not isinstance(size, bool):
                    actual = os.path.getsize(target)
                    if actual != size:
                        check.fail(engine, f"{label}.size_bytes",
                                   f"the size of the file on disk, {actual}", str(size),
                                   f"{label}.size_bytes")
    for (kind, language), entry in sorted(slots.items(),
                                          key=lambda item: str(item[0])):
        where = f"{prefix}.outputs"
        if len(entry["primary"]) > 1:
            index = entry["primary"][1]
            check.fail(engine, f"{where}[{index}].primary",
                       "exactly one primary per slot (kind, language)",
                       f"{len(entry['primary'])} primaries in kind {kind!r} language "
                       f"{language!r} ({entry['primary']})", f"{where}[{index}].primary")
        elif not entry["primary"] and not entry.get("bad_primary"):
            index = entry["others"][0]
            check.fail(engine, f"{where}[{index}].primary",
                       "exactly one primary per slot (kind, language), because an app "
                       "reads the primary and has nothing else to choose by",
                       f"no primary in kind {kind!r} language {language!r}, so "
                       f"{len(entry['others'])} file(s) claim the slot and none is the "
                       f"one to read", f"{where}[{index}].primary")
        elif len(entry["primary"]) == 1:
            first = entry["primary"][0]
            primary_format = (outputs[first] or {}).get("format")
            formats = {}
            for other in entry["others"]:
                other_format = (outputs[other] or {}).get("format")
                if other_format == primary_format:
                    check.fail(engine, f"{where}[{other}].format",
                               "a format different from its slot's primary, because an "
                               "alternate is a second format of the same file",
                               f"{primary_format!r}, the same as outputs[{first}]",
                               f"{where}[{other}].format")
                elif other_format in formats:
                    check.fail(engine, f"{where}[{other}].format",
                               "a format no other alternate in this slot already carries, "
                               "because two alternates in one format leave an app "
                               "choosing between them",
                               f"{other_format!r}, the same as "
                               f"outputs[{formats[other_format]}]",
                               f"{where}[{other}].format")
                else:
                    formats[other_format] = other
    # one file, one slot: a path claimed by two kinds is one file handed to two
    # renderers, which is the family this check exists for
    by_path = {}
    for index, target in resolved.items():
        output = outputs[index] if isinstance(outputs[index], dict) else {}
        slot = (output.get("kind"), output.get("language"))
        by_path.setdefault(target, []).append((index, slot))
    for target, claims in by_path.items():
        if len(claims) < 2:
            continue
        if len({slot for _, slot in claims}) < 2:
            continue                      # the same slot twice is judged above
        index, slot = claims[1]
        first_index, first_slot = claims[0]
        check.fail(engine, f"{prefix}.outputs[{index}].path",
                   "one file per slot: the same file cannot be claimed by two kinds, "
                   "because an app gets one file for two renderers",
                   f"outputs[{index}] kind {slot[0]!r} and outputs[{first_index}] kind "
                   f"{first_slot[0]!r} are the same file",
                   f"{prefix}.outputs[{index}].path")
    # alternate_of: a reference has to resolve, and to resolve to the primary
    paths = {value for value in resolved.values() if value}
    for index, value in sorted(carried.items()):
        output = outputs[index] if isinstance(outputs[index], dict) else {}
        entry = slots.get((output.get("kind"), output.get("language"))) or {}
        if len(entry.get("primary") or []) != 1:
            continue          # the slot finding above already says what is wrong
        primary_index = entry["primary"][0]
        label = f"{prefix}.outputs[{index}].alternate_of"
        named = _output_path(value, directory)
        if not named:
            check.fail(engine, label, "the path of its slot's primary", repr(value),
                       label)
        elif named not in paths:
            check.fail(engine, label,
                       "the path of an output the same run carries, because a reference "
                       "that resolves to nothing is not a reference",
                       f"{value!r} names no output this run carries", label)
        elif named != resolved.get(primary_index):
            if named == resolved.get(index):
                found = f"{value!r}, its own path"
            else:
                other = next((position for position, path in resolved.items()
                              if path == named), "?")
                found = f"{value!r}, outputs[{other}], not the slot's primary"
            check.fail(engine, label,
                       "the path of its slot's primary, so an app holding the alternate "
                       "can find the file to read", found, label)

def output_slots(ev, ctx, check: Check) -> Check:
    """One primary per slot, declared kinds, and files where the job put them."""
    engine = ev["engine_id"]
    man = manifest(ev)
    run = ev.get("run") or {}
    judged = [("run", run.get("job"), run.get("result"))]
    for variant in run.get("variants") or []:
        judged.append((f"run({variant.get('kind')})", variant.get("job"),
                       variant.get("result")))
    seen = 0
    for prefix, job, result in judged:
        if not isinstance(result, dict):
            continue
        seen += 1
        try:
            _judge_outputs(engine, check, prefix, job, result, man)
        except Exception as exc:      # nothing in a document may raise
            check.fail(engine, prefix, "a run result the gate can read",
                       f"the check could not read it: {type(exc).__name__}: {exc}")
    if not seen:
        check.skip("no run result was available, so no output slot could be judged")
    elif check.status == PASS:
        check.note(f"every slot in {seen} run result(s) has exactly one primary, every "
                   f"kind is one its operation declares, every path is a regular file "
                   f"inside the job's outputs_dir, and every size matches the file")
    return check


# -- 17 --------------------------------------------------------------------
def output_file_kind(ev, ctx, check: Check) -> Check:
    """A file output's kind is a kind the contract knows how to render.

    Not a slot question: `report` is not a file kind, so a file declared as one
    reaches an app that has no renderer for it. The document belongs in the run
    result, and the file, if there is one, is text or structured.
    """
    engine = ev["engine_id"]
    run = ev.get("run") or {}
    judged = [("run", run.get("result"))]
    for variant in run.get("variants") or []:
        judged.append((f"run({variant.get('kind')})", variant.get("result")))
    seen = 0
    man = manifest(ev)
    for prefix, result in judged:
        if not isinstance(result, dict):
            continue
        declares, kinds, files = _declared_produces(man, result.get("operation"))
        document = result.get("report")
        delivered = isinstance(document, (dict, list)) and bool(document)
        for kind in kinds:
            if kind in spec.FILE_KINDS or delivered:
                continue
            check.fail(engine, f"{prefix}.operation",
                       "an operation that produces a file kind the contract names, or a "
                       "document in the run result: a kind the app cannot render and "
                       "nothing delivered leaves the app with nothing",
                       f"produces {kind!r} and the run result carries no document",
                       f"{prefix}.operation")
        outputs = result.get("outputs")
        if not isinstance(outputs, list):
            continue
        for index, output in enumerate(outputs):
            if not isinstance(output, dict):
                continue
            seen += 1
            kind = output.get("kind")
            if kind not in spec.FILE_KINDS:
                check.fail(engine, f"{prefix}.outputs[{index}].kind",
                           "a file kind the contract names ("
                           + ", ".join(spec.FILE_KINDS) + "); anything else is not a "
                           "file output, and the document belongs in the run result",
                           repr(kind), f"{prefix}.outputs[{index}].kind")
    if not seen:
        check.skip("no output was available, so no file kind could be judged")
    elif check.status == PASS:
        check.note(f"every one of {seen} output(s) is of a file kind the contract "
                   f"names")
    return check


# -- contract 1.4: the four changes ----------------------------------------
def _flatten(node, path="$", out=None):
    out = {} if out is None else out
    if isinstance(node, dict):
        for key, value in node.items():
            _flatten(value, f"{path}.{key}", out)
    elif isinstance(node, list):
        for index, value in enumerate(node):
            _flatten(value, f"{path}[{index}]", out)
    else:
        out[path] = (type(node).__name__, node)
    return out


def _under(path, roots):
    return any(path == root or path.startswith(root + ".")
               or path.startswith(root + "[") for root in roots)


def package_files(root, root_manifest=True):
    """Every file in the package the hash covers: the tree minus the contract's exclusions.

    The excluded file is the package's OWN manifest - the file the build value is written
    into, named by a path relative to the package root - and not any file of that name at
    any depth. 1.4.17 compared the bare name, so a `manifest.json` inside a declared
    directory (a corpus manifest, say) was dropped from the hash as well: a shipped file
    could change without the build id moving, which is the defect the build identity
    exists to prevent. A directory is excluded by name at any depth, because those are
    tooling artefacts rather than shipped files, and `.cache` is still one of them: the
    exemption is the HASH only, and it exists for a reason the opposite of what a build id
    is for - a cache written during a run would move the build id. Whether a package that
    SHIPS a `.cache` directory is a finding is a separate question, open in
    GATE-ARCHIVE.txt rather than decided here, and it is not c08: c08 is state location and
    never mentions a cache. The self-test's `a-shipped-cache-does-not-move-the-build` states
    the same thing beside the case that proves it.
    """
    found = []
    for base, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in spec.BUILD_EXCLUDED_DIRS)
        for name in sorted(files):
            if name.endswith(".pyc"):
                continue
            rel = os.path.relpath(os.path.join(base, name), root).replace(os.sep, "/")
            if root_manifest and rel in spec.BUILD_EXCLUDED_FILES:
                continue
            found.append(rel)
    return sorted(found)


def expand_shipped(declared, root):
    """(covered, missing): what the declared entries name, and which entries are not there."""
    covered, missing = set(), []
    for entry in declared:
        target = os.path.join(root, entry)
        if os.path.isdir(target):
            # the walk root is a directory INSIDE the package, so its own top-level
            # manifest.json is a shipped file and not the package's manifest: 1.4.17
            # applied the exclusion here too and dropped it from coverage
            for rel in package_files(target, root_manifest=False):
                covered.add(f"{entry.rstrip('/')}/{rel}")
        elif os.path.isfile(target):
            covered.add(entry)
        else:
            missing.append(entry)
    return covered, missing


def tree_build(version: str, root: str, paths) -> str:
    """<version>+<12 hex> over the declared set, as CONTRACT-1.4.md section 4 defines it.

    Every line ends with \n including the last, and the sort key is the POSIX path.
    The contract carries a test vector for exactly this: two files, 3637ddbd6c31.
    """
    lines = []
    for rel in paths:
        with open(os.path.join(root, rel), "rb") as handle:
            lines.append((rel, hashlib.sha256(handle.read()).hexdigest()))
    lines.sort(key=lambda row: row[0])
    blob = "".join(f"{digest}  {rel}\n" for rel, digest in lines)
    return f"{version}+{hashlib.sha256(blob.encode('utf-8')).hexdigest()[:12]}"


def _free_text_list():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), spec.FREE_TEXT_FILE)
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def _is_record(text, tokens):
    if not any(ch.isspace() for ch in text):
        return True
    parts = text.replace(",", " ").split()
    return all(part in tokens or part.replace(".", "").isdigit() for part in parts)


def _declares_14(man) -> bool:
    """Contract 1.4 checks apply to a package that declares 1.4 or later."""
    pair = _contract_pair(man.get("contract_version"))
    return bool(pair and pair >= (1, 4))


def name_identifier(ev, ctx, check: Check) -> Check:
    """1.4 section 1: `name` is an identifier the app keys its own words on."""
    engine = ev["engine_id"]
    man = manifest(ev)
    if not _declares_14(man):
        check.not_applicable(f"the engine declares {man.get('contract_version')!r}, "
                             f"which does not require this")
        return check
    name = man.get("name")
    if not isinstance(name, str):
        check.fail(engine, "name", "a string identifier", repr(name))
        _judged(check, 0, "name", "the manifest carries no string name to judge")
        return check
    if not re.match(spec.NAME_PATTERN, name):
        check.fail(engine, "name", f"the identifier grammar {spec.NAME_PATTERN}",
                   repr(name))
    if not (spec.NAME_MIN <= len(name) <= spec.NAME_MAX):
        check.fail(engine, "name", f"{spec.NAME_MIN} to {spec.NAME_MAX} characters",
                   f"{len(name)} characters")
    if name in spec.NAME_RESERVED:
        check.fail(engine, "name", "a word that is not reserved", repr(name))
    for other, doc in (ctx.get("fleet_manifests") or {}).items():
        if other == engine:
            continue
        if isinstance(doc, dict) and doc.get("name") == name:
            check.fail(engine, "name", f"a name unique in the fleet ({other} has it too)",
                       repr(name))
    _judged(check, 1, "name",
            f"{name!r} checked against the identifier grammar, the length bounds, the "
            f"reserved words and the other "
            f"{len((ctx.get('fleet_manifests') or {})) - 1} manifest(s) in the fleet")
    return check


def live_volatile(ev, ctx, check: Check) -> Check:
    """1.4 section 2: the declaration, both directions, and the blocked leg."""
    engine = ev["engine_id"]
    man = manifest(ev)
    if not _declares_14(man):
        check.not_applicable(f"the engine declares {man.get('contract_version')!r}, "
                             f"which does not require this")
        return check
    declared = man.get("live_volatile", None)
    if declared is None:
        check.fail(engine, "live_volatile", "a list of field paths, possibly empty",
                   "missing")
        return check
    if not isinstance(declared, list):
        check.fail(engine, "live_volatile", "a list of field paths", repr(declared))
        return check
    for entry in declared:
        if not (isinstance(entry, str) and entry.startswith("$.")):
            check.fail(engine, "live_volatile[]", "a path rooted at '$.'", repr(entry))
    if "$.live" in declared or "live" in declared:
        check.fail(engine, "live_volatile[]", "not to list 'live' itself", "listed")
    for entry in declared:
        if isinstance(entry, str) and (entry == "$.generated_at"
                                       or entry.endswith(".generated_at")):
            check.fail(engine, "live_volatile[]",
                       "a path whose value depends on whether live is permitted, not a "
                       "timestamp", f"{entry} differs between any two calls")

    # the same defect with no declaration to catch it. A comparison alone is not
    # enough: two calls a second apart agree when the answer carries a timestamp at
    # second resolution, so the name is refused in the answer as well
    for path in sorted(_flatten(capabilities(ev))):
        if path == "$.generated_at" or path.endswith(".generated_at"):
            check.fail(engine, path,
                       "no timestamp in the capability answer: when the catalogue was "
                       "probed belongs in the engine's measurements",
                       "present in the answer")

    # stability first: two live=False calls must agree, so a live difference can be
    # attributed to live rather than to time. No field is exempt
    again = ((ev.get("calls") or {}).get("capabilities_live_false_again") or {}).get("value")
    unstable = []
    if isinstance(again, dict):
        first = _flatten(capabilities(ev))
        second = _flatten(again)
        for path in sorted(set(first) | set(second)):
            if first.get(path) != second.get(path):
                unstable.append(path)
                check.fail(engine, path, "the same answer on two live=False calls",
                           f"changed between two calls ({first.get(path)} then "
                           f"{second.get(path)}): non-determinism, not live")
    if unstable:
        check.note("the live comparison was not run: the engine is not stable between "
                   "two live=False calls, so a difference cannot be attributed to live")
        return check

    blocked = (ev.get("calls") or {}).get("capabilities_live_true_blocked") or {}
    if blocked.get("ok"):
        doc = blocked.get("value") or {}
        if doc.get("live") is not False:
            check.fail(engine, "capabilities(live=True) with no network",
                       "live=false, or a refusal with a named code",
                       f"answered with live={doc.get('live')!r}")
    else:
        error = str(blocked.get("error") or "")
        bare = ("OSError", "ConnectionError", "TimeoutError", "URLError", "socket.")
        if not error or error.startswith(bare):
            check.fail(engine, "capabilities(live=True) with no network",
                       "a refusal with a named code, or live=false", error[:200] or
                       "no answer recorded")

    on = ((ev.get("calls") or {}).get("capabilities_live_true") or {}).get("value")
    off = capabilities(ev)
    if not on:
        check.note("the both-direction comparison needs --allow-network: the two "
                   "answers were not collected")
        return check
    # the basis is both answers, flattened in full. An empty declaration is compared
    # against every leaf of both, never against the manifest: a manifest can be stable
    # while the answer changes, and that is the defect this leg exists to find
    off_flat, on_flat = _flatten(off), _flatten(on)
    for path in sorted(set(off_flat) ^ set(on_flat)):
        if _under(path, declared):
            # a declared path may exist in one answer and not the other: that is the
            # difference the declaration is claiming, not a missing field
            continue
        check.fail(engine, path, "the same keys in both answers", "present in one only")
    for path in sorted(set(off_flat) & set(on_flat)):
        if off_flat[path][0] != on_flat[path][0]:
            check.fail(engine, path, "the same type in both answers",
                       f"{off_flat[path][0]} and {on_flat[path][0]}")
            continue
        if path == "$.live":
            # the one path the comparison excludes, by name and out loud: the contract
            # forbids declaring 'live' and requires the flag to report whether live was
            # permitted, so counting this difference would fail every honest engine
            if off_flat[path] != on_flat[path]:
                check.note("$.live differs between the two answers and was not counted: "
                           "the contract forbids listing 'live' in live_volatile and "
                           "requires the flag to report whether live was permitted, so "
                           "this is the one path the comparison excludes by name")
            continue
        if off_flat[path] == on_flat[path]:
            continue
        if not _under(path, declared):
            check.fail(engine, path, "a difference only inside live_volatile",
                       f"changed to {on_flat[path][1]!r} outside the declared set")
        elif isinstance(on_flat[path][1], (int, float)):
            parent = path.rsplit(".", 1)[0]
            if all(off_flat.get(f"{parent}.{name}") == on_flat.get(f"{parent}.{name}")
                   for name in ("sample", "source", "measured_at", "basis")):
                check.fail(engine, path, "provenance moved with the number",
                           "the value changed and no sample, source, measured_at or "
                           "basis did")
    for path in declared:
        if not isinstance(path, str):
            continue
        leaves = sorted(set(p for p in off_flat if _under(p, [path]))
                        | set(p for p in on_flat if _under(p, [path])))
        if not leaves:
            check.fail(engine, path, "a declared volatile path that exists in at least "
                                     "one of the two answers", "in neither")
        elif all(off_flat.get(p) == on_flat.get(p) for p in leaves):
            check.fail(engine, path, "a declared volatile path that differs",
                       "declared volatile and identical in both answers")
        elif any(p not in off_flat or p not in on_flat for p in leaves):
            check.note(f"{path} exists in one answer and not the other, which is the "
                       f"difference it declares; it was not counted as a missing path")
    return check


def free_text(ev, ctx, check: Check) -> Check:
    """1.4 section 3: only the closed list may carry free text."""
    engine = ev["engine_id"]
    if not _declares_14(manifest(ev)):
        check.not_applicable(f"the engine declares "
                             f"{manifest(ev).get('contract_version')!r}, which does not "
                             f"require this")
        return check
    contract = _free_text_list()
    exempt = set(contract["fields"])
    tokens = set(contract["tokens"]["values"])
    documents = (("manifest", manifest(ev)),
                 ("capabilities", capabilities(ev)),
                 ("run", (ev.get("run") or {}).get("result") or {}))
    walked = 0
    for label, doc in documents:
        if not isinstance(doc, (dict, list)):
            continue
        for path, key, text in _walk_strings(doc):
            if key in exempt:
                continue
            walked += 1
            if len(text.split()) >= spec.FREE_TEXT_MIN_WORDS and not _is_record(text, tokens):
                check.fail(engine, f"{label}{path[1:]}",
                           "a record, not a sentence: the field is not in "
                           f"{spec.FREE_TEXT_FILE}", repr(text[:120]))
    _judged(check, walked, "string(s) checked against the closed free-text list",
            f"every string outside the {len(exempt)} exempt field name(s), in the "
            f"manifest, the capabilities and the run result")
    return check


def _walk_strings(node, path="$", key=None):
    if isinstance(node, dict):
        for name, value in node.items():
            yield from _walk_strings(value, f"{path}.{name}", name)
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from _walk_strings(value, f"{path}[{index}]", key)
    elif isinstance(node, str):
        yield path, key, node


COPY_NAME = "contract-free-text.json"


def _free_text_copy(ev):
    """(path, how it was found) for a package's copy of the closed list, or ("", "").

    The package's own declaration comes first: `shipped_paths` is the list of files the
    package says it ships, and a copy named there is the copy to judge wherever it sits.
    The paths after that are the four places the fleet has actually put it, so a package
    that ships a copy without declaring it is still judged rather than passed by default.
    """
    root = (ev.get("load") or {}).get("root") or ""
    if not root or not os.path.isdir(root):
        return "", ""
    man = manifest(ev)
    for rel in man.get("shipped_paths") or []:
        if isinstance(rel, str) and os.path.basename(rel) == COPY_NAME:
            path = os.path.join(root, *[p for p in rel.split("/") if p])
            if os.path.isfile(path):
                return path, f"declared in shipped_paths as {rel}"
    for rel in (COPY_NAME, "docs/" + COPY_NAME, "tools/" + COPY_NAME,
                "conformance/" + COPY_NAME):
        path = os.path.join(root, *[p for p in rel.split("/") if p])
        if os.path.isfile(path):
            return path, f"found at {rel}"
    for base, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs
                         if d not in (".git", "__pycache__", "build", "dist", ".cache"))
        for name in sorted(files):
            if name == COPY_NAME:
                found = os.path.relpath(os.path.join(base, name), root)
                return os.path.join(base, name), f"found by search at {found}"
    return "", ""


def free_text_copy(ev, ctx, check: Check) -> Check:
    """1.4 section 3: a package's copy of the closed list is the gate's list.

    The list is separately versioned and the contract cites it by version and sha256, so a
    package that ships a copy is stating which list it was built against. If the copy and
    the gate's list differ, the package's own scan and the gate's scan are two rules
    wearing one name, and the difference is invisible from either side because each reads
    its own file. That is the same failure as an archive that is not the tree it names,
    one level out: a document that asserts agreement it never compared.

    A package that ships no copy is not judged here rather than failed: the contract
    requires the gate to carry the list, and a package with no copy has nothing to
    disagree with. What it ships is named in the note, so the record says which branch ran.
    """
    engine = ev["engine_id"]
    if not _declares_14(manifest(ev)):
        check.not_applicable(f"the engine declares {manifest(ev).get('contract_version')!r}, "
                             f"which does not require this")
        return check
    gate = _free_text_list()
    path, how = _free_text_copy(ev)
    if not path:
        check.not_applicable(
            "this package ships no copy of the closed list (no " + COPY_NAME
            + " declared in shipped_paths, at the package root, or under docs/, tools/ or "
              "conformance/), so there is no copy to compare with the gate's")
        return check
    rel = os.path.relpath(path, (ev.get("load") or {}).get("root") or path)
    try:
        with open(path, "r", encoding="utf-8") as handle:
            copy = json.load(handle)
    except (OSError, ValueError) as exc:
        check.fail(engine, rel, "a readable copy of the closed list",
                   f"the file could not be read as json: {type(exc).__name__}: {exc}")
        return check
    if not isinstance(copy, dict):
        check.fail(engine, rel, "a copy of the closed list, as an object",
                   f"the file carries {type(copy).__name__}")
        return check
    differs = 0
    gate_version, copy_version = gate.get("version"), copy.get("version")
    if copy_version != gate_version:
        differs += 1
        check.fail(engine, rel + ".version",
                   f"the list version the gate enforces, {gate_version!r}",
                   f"{copy_version!r}")
    gate_fields = gate.get("fields") if isinstance(gate.get("fields"), dict) else {}
    copy_fields = copy.get("fields") if isinstance(copy.get("fields"), dict) else {}
    if isinstance(copy.get("fields"), list):
        copy_fields = {name: "" for name in copy["fields"] if isinstance(name, str)}
    for label, gate_set, copy_set in (
            ("field", set(gate_fields), set(copy_fields)),
            ("token", set((gate.get("tokens") or {}).get("values") or []),
             set((copy.get("tokens") or {}).get("values") or []))):
        absent = sorted(gate_set - copy_set)
        extra = sorted(copy_set - gate_set)
        if absent:
            differs += 1
            check.fail(engine, rel,
                       f"every {label} the gate's list {gate_version} carries",
                       f"the copy is missing {len(absent)} {label}(s): "
                       + ", ".join(absent[:12]) + (" ..." if len(absent) > 12 else ""))
        if extra:
            differs += 1
            check.fail(engine, rel,
                       f"no {label} the gate's list {gate_version} does not carry",
                       f"the copy carries {len(extra)} extra {label}(s): "
                       + ", ".join(extra[:12]) + (" ..." if len(extra) > 12 else ""))
    for name, reason in sorted(gate_fields.items()):
        if name in copy_fields and copy_fields[name] != reason:
            differs += 1
            check.fail(engine, f"{rel}.fields.{name}",
                       "the gate's reason for the field, verbatim",
                       repr(str(copy_fields.get(name))[:120]))
    if differs:
        # The note describes the state the check is actually in. It used to say "advisory
        # until every package's copy carries the list version" unconditionally - true while
        # c30 was advisory, and a lie about whether the verdict moved once the flip fired and
        # c30 was counted. A report must not tell a reader that a counted FAIL does not move
        # the outcome.
        if check.advisory:
            check.note("this check is advisory: a difference here is reported and does not "
                       "move the verdict, until every package's copy carries the list "
                       "version the gate enforces")
        else:
            check.note("this check is hard: a difference here moves the verdict, and the "
                       "only thing that would make it advisory again is a change to the "
                       "ADVISORY set in checks.py")
        return check
    check.note(f"the copy at {rel} ({how}) is the gate's list, version {gate_version}: "
               f"{len(gate_fields)} field(s) and "
               f"{len((gate.get('tokens') or {}).get('values') or [])} token(s)")
    return check


def _shipped_manifest_path(package: str) -> str:
    """Where the package's manifest file is, or "" when it ships none at its root."""
    for name in spec.BUILD_EXCLUDED_FILES:
        candidate = os.path.join(package, name)
        if os.path.isfile(candidate):
            return candidate
    return ""


# The leaves a measurement envelope derives from whether its row is CURRENT on this machine.
# An engine that measured a row on another installation publishes an envelope for a foreign
# row: zero days (so expires_at is the row's own date, not the shipped one), a sample
# sentence that says the row is foreign, and a measured_on_note saying so; when it cannot
# read the local binary the measurement table carries a build_identity_reason token instead
# of an identity.
MACHINE_CURRENCY_LEAVES = ("expires_at", "sample", "measured_on_note", "build_identity_reason")
MACHINE_RELATIVE_BLOCKS = ("build_identity",)
# The leaves an engine derives from the day it runs. With no day pinned these cannot be
# compared at all: the shipped value is pack-day+N and a regeneration is run-day+N, so a
# correct package would red from the second day onward.
CLOCK_DERIVED_LEAVES = ("expires_at",)
_DATE_SHAPED = re.compile(r"^\d{4}-\d{2}-\d{2}")


def _date_shaped(value) -> bool:
    return isinstance(value, str) and bool(_DATE_SHAPED.match(value))


def _is_clock_derived(item) -> bool:
    """Whether this difference is a day the engine derived from the clock it ran under."""
    path, left, right = item
    bare = path.lstrip(".")
    if bare.split(".")[-1] in CLOCK_DERIVED_LEAVES:
        return True
    return _date_shaped(left) and _date_shaped(right)


def _leaves_map(node, path="", out=None) -> dict:
    """Every scalar leaf, keyed by its dotted path, so one leaf can be read from another."""
    if out is None:
        out = {}
    if isinstance(node, dict):
        for key, value in node.items():
            _leaves_map(value, f"{path}.{key}" if path else key, out)
    elif isinstance(node, list):
        for index, value in enumerate(node):
            _leaves_map(value, f"{path}[{index}]", out)
    else:
        out[path] = node
    return out


def _record_status(document, record: str) -> str:
    """Whether this document carries the record a sample_ref names: present, absent, unknown.

    "absent" is a claim, so it is made only for a shape this rule recognises and searched
    completely: a list of records that all carry an "id", a dict keyed by id, or an exact key.
    Every other shape answers "unknown" - a "records" key holding something else, records
    whose id lives in a field not called "id", a capitalised key, a record nested deeper, a
    bare scalar - because a shape this rule does not understand is not evidence that the
    record is missing. An earlier version answered "absent" for every container, which red
    three shapes of a correct package, and answered "unknown" only for a bare string, which is
    a third value that never fired.
    """
    wanted = str(record)
    if isinstance(document, dict):
        if wanted in document:
            return "present"
        records = document.get("records")
        if isinstance(records, list):
            if not all(isinstance(item, dict) and "id" in item for item in records):
                return "unknown"
            return "present" if any(str(item["id"]) == wanted for item in records) else "absent"
        if isinstance(records, dict):
            return "present" if any(str(key) == wanted for key in records) else "absent"
        return "unknown"
    if isinstance(document, list):
        if not all(isinstance(item, dict) and "id" in item for item in document):
            return "unknown"
        return "present" if any(str(item["id"]) == wanted for item in document) else "absent"
    return "unknown"


def _staleness_by_own_terms(root, shipped_leaves, machine_leaves, today):
    """Shipped values that are stale whatever machine answered, judged from the shipped file.

    The machine-relative partition is by leaf name, so on its own it would pass a shipped
    value that is wrong everywhere: an expiry a year in the past, or a sample naming a
    record the package does not carry. Each excluded leaf is therefore judged against the
    shipped document's own terms - no reference to the answer at all - and a leaf that fails
    here is reported as a finding rather than passed as a machine difference.
    """
    stale, unknown = [], []
    for where, left, right in machine_leaves:
        bare = where.lstrip(".")
        last = bare.split(".")[-1]
        if last == "expires_at" and _date_shaped(left) and str(left) < today:
            stale.append((where, left,
                          f"the shipped date {left!r} is earlier than {today}, so the shipped "
                          f"value is expired on every machine and this is not a machine "
                          f"difference"))
        elif last == "sample":
            ref = shipped_leaves.get(bare[:-len("sample")] + "sample_ref")
            if isinstance(ref, str) and ref.startswith("file:") and "#" in ref:
                rel, record = ref[len("file:"):].split("#", 1)
                problem = ""
                try:
                    with open(os.path.join(root, rel), "r", encoding="utf-8") as handle:
                        document = json.load(handle)
                except (OSError, ValueError) as exc:
                    problem = f"the file it names could not be read ({type(exc).__name__})"
                else:
                    status = _record_status(document, record)
                    if status == "absent":
                        problem = f"that file carries no record {record!r}"
                    elif status == "unknown":
                        problem = ""
                if problem:
                    stale.append((where, left,
                                  f"the shipped sample names {ref!r}, and {problem}, so the "
                                  f"sample is stale by its own text and not a machine "
                                  f"difference"))
                elif status == "unknown":
                    unknown.append((where, ref))
    return stale, unknown


def _in_build_identity(path: str) -> bool:
    bare = path.lstrip(".")
    return bool(bare) and bare.split(".")[0] in MACHINE_RELATIVE_BLOCKS


def _is_machine_currency(path: str) -> bool:
    """Whether a leaf's value is a statement about THIS machine rather than about the package."""
    bare = path.lstrip(".")
    if not bare:
        return False
    return (bare.split(".")[-1] in MACHINE_CURRENCY_LEAVES
            or bare.split(".")[0] in MACHINE_RELATIVE_BLOCKS)


def _machine_currency_reason(answered, path="") -> str:
    """What the answer itself says about its rows not being current on this machine, or ''.

    Read from the document, never assumed: a package whose rows ARE current here says
    nothing of the kind, and then nothing is excluded and this check is as sharp as before.
    """
    if isinstance(answered, dict):
        for key, value in answered.items():
            here = f"{path}.{key}" if path else key
            if key == "build_identity_reason" and isinstance(value, str) and value:
                return (f"the answer declares {value!r} at {here}, so its measurement rows "
                        f"are not current on this machine")
        for key, value in answered.items():
            here = f"{path}.{key}" if path else key
            found = _machine_currency_reason(value, here)
            if found:
                return found
    elif isinstance(answered, list):
        for index, value in enumerate(answered):
            found = _machine_currency_reason(value, f"{path}[{index}]")
            if found:
                return found
    return ""


def _leaf_count(node) -> int:
    """How many declared leaves a document has, whatever its shape."""
    if isinstance(node, dict):
        return sum(_leaf_count(value) for value in node.values()) or 0
    if isinstance(node, list):
        return sum(_leaf_count(value) for value in node) or 0
    return 1


def _leaf_differences(shipped, answered, path="", out=None):
    """(path, shipped value, answered value) for every leaf the two documents disagree on."""
    if out is None:
        out = []
    if isinstance(shipped, dict) and isinstance(answered, dict):
        for key in sorted(set(shipped) | set(answered)):
            if key not in shipped:
                out.append((f"{path}.{key}", "<absent>", answered[key]))
            elif key not in answered:
                out.append((f"{path}.{key}", shipped[key], "<absent>"))
            else:
                _leaf_differences(shipped[key], answered[key], f"{path}.{key}", out)
    elif isinstance(shipped, list) and isinstance(answered, list):
        if len(shipped) != len(answered):
            out.append((f"{path}[]", f"{len(shipped)} entries", f"{len(answered)} entries"))
        for index, (left, right) in enumerate(zip(shipped, answered)):
            _leaf_differences(left, right, f"{path}[{index}]", out)
    elif shipped != answered:
        out.append((path, shipped, answered))
    return out


def shipped_manifest_matches(ev, ctx, check: Check, today: str = "") -> Check:
    """The manifest the engine ANSWERS is the manifest the package SHIPS.

    c21 asks whether the declared build matches the tree. This asks the larger question the
    same defect implies: which other declared values are compared to nothing? Every field a
    package ships in manifest.json is a claim, and the engine's manifest() answer is a second
    copy of that claim. Where the two differ, one of them is wrong and no check said which -
    a shipped field nobody reads is a declaration with no subject.

    HOW THE ANSWER IS INJECTED, so a reviewer can run this on a cut it did not build:
    the probe puts the engine's own answer at
    `evidence["perturbation"]["regenerated"]["value"]`, regenerated with the clock pinned to
    the day the document carries, and this check reads it from there. To exercise the
    foreign-machine path, run the engine with its measured binary off PATH (for ocr, run the
    gate with PATH stripped of tesseract): the engine then answers for a foreign row by
    itself - `build_identity_reason: binary_missing`, the run-day expiry, and the notes - and
    this check partitions exactly those leaves. The self-test builds the same shapes directly,
    one case per record layout, so the rule can be attacked without an engine at all.
    """
    engine = ev["engine_id"]
    root = (ev.get("load") or {}).get("root") or ""
    # THE CLOCK IS PINNED, not the clock-derived leaves excluded. An engine that derives
    # expires_at from today answers dates for the day it runs, while the manifest it ships
    # carries the day it was packed - so comparing the shipped file to a live answer reds
    # every package from the day after packing, hard and forever. That is c05's defect in a
    # new check. The probe already regenerates the manifest with the clock pinned to the
    # package's own evidence day; that answer is the one the shipped file can be compared
    # with. Excluding date-shaped leaves by name was the other way and it would leave the
    # verdict a function of the calendar for every date-shaped field added later.
    answered = None
    perturbation = (ev.get("perturbation") or {})
    regenerated = (perturbation.get("regenerated") or {})
    pinned = regenerated.get("value") if isinstance(regenerated, dict) else None
    pinned_where = ""
    if isinstance(pinned, dict) and pinned:
        answered = pinned
        pinned_where = (f" with the clock pinned to "
                        f"{perturbation.get('clock_at') or 'the package evidence day'}")
    if not isinstance(answered, dict) or not answered:
        answered = manifest(ev)
        pinned_where = " as answered now, because no pinned regeneration was available"
    if not root or not isinstance(answered, dict) or not answered:
        check.not_applicable("the package's answered manifest is not available, so there is "
                             "nothing to compare its shipped file with")
        return check
    path = _shipped_manifest_path(root)
    if not path:
        check.not_applicable("this package ships no manifest.json at its root, so there is no "
                             "shipped document to compare the answered one with")
        return check
    try:
        with open(path, "r", encoding="utf-8") as handle:
            shipped = json.load(handle)
    except (OSError, ValueError) as exc:
        check.fail(engine, "manifest.json", "a readable shipped manifest",
                   f"{type(exc).__name__}: {exc}")
        return check
    if not isinstance(shipped, dict):
        check.fail(engine, "manifest.json", "an object", type(shipped).__name__)
        return check
    differences = _leaf_differences(shipped, answered)
    # THE MACHINE IS NOT THE PACKAGE. Some of what an engine answers is a true statement
    # about THIS machine rather than about the package: the expiry a foreign measurement row
    # gets, the sentence that says the row is foreign, and the token naming why the local
    # binary could not be read. The shipped manifest is a true statement about the PACKING
    # machine. Comparing the two raw reports a machine difference as a package defect, which
    # is what this check did on its first Windows contact with ocr r62: ten leaves, shipped
    # expires_at 2027-03-27 against answered 2026-12-27, and it called a signed package
    # broken. Those leaves are partitioned out, printed with BOTH values, and counted in the
    # sentence that carries the count. Nothing else is excluded, so a stale shipped field
    # still fails here on a foreign machine.
    # TWO KINDS OF EXCLUSION, COUNTED SEPARATELY, because they fail differently: a
    # machine-relative leaf is right on any machine, while an undatable leaf is a hole that
    # only shows when the document carries a clock-derived date. One combined "excluded"
    # number would let the second hide behind the first.
    clock_note = perturbation.get("clock_at") or ""
    pinned_ok = bool(clock_note) and "no day could be pinned" not in clock_note
    declared_reason = _machine_currency_reason(answered)
    identity_reason = ("the build_identity block names the binaries of the machine that "
                       "answers, which a package packed elsewhere cannot carry")
    machine_leaves, undatable, kept = [], [], []
    identity_leaves = []
    for item in differences:
        bare = item[0].lstrip(".")
        if _in_build_identity(item[0]):
            identity_leaves.append(item)
            machine_leaves.append(item)
        elif declared_reason and _is_machine_currency(item[0]):
            machine_leaves.append(item)
        elif not pinned_ok and _is_clock_derived(item):
            undatable.append(item)
        else:
            kept.append(item)
    differences = kept
    reasons = []
    if identity_leaves:
        reasons.append(identity_reason)
    if declared_reason:
        reasons.append(declared_reason)
    machine_reason = "; ".join(reasons)
    shipped_leaves = _leaves_map(shipped)
    # THE DAY IS AN ARGUMENT, NOT A READING OF THE CLOCK. Production passes nothing and the
    # default is the system date, because a package whose shipped expiry is in the past must
    # still be reported stale against the real today. The gate's own self-test passes a fixed
    # day instead: a self-test is a verdict about the gate, and a verdict that changes when
    # the date rolls over is not a verdict about the bytes. It went red on 2026-12-28 for
    # exactly this reason, having been green the day before, on the same bytes.
    stale, unknown = _staleness_by_own_terms(root, shipped_leaves, machine_leaves,
                                            today or datetime.date.today().isoformat())
    for where, left, reason in stale[:check.limit]:
        check.fail(engine, f"manifest.json{where}",
                   "a shipped value that is true on the machine that packed it",
                   f"{left!r} shipped: {reason}")
    for where, left, right in machine_leaves[:check.limit]:
        check.note(f"excluded as machine-relative: manifest.json{where} - {left!r} shipped, "
                   f"{right!r} answered, because {machine_reason}; it was then checked for "
                   f"staleness by the shipped document's own terms rather than compared")
    if len(machine_leaves) > check.limit:
        check.note(f"... and {len(machine_leaves) - check.limit} more leaf/leaves excluded "
                   f"as machine-relative for the same reason")
    for where, ref in unknown[:check.limit]:
        check.note(f"could not check staleness: manifest.json{where} - its sample_ref is "
                   f"{ref!r} and the document it names is in a shape this rule does not "
                   f"recognise, so nothing is claimed about it either way")
    if len(unknown) > check.limit:
        check.note(f"... and {len(unknown) - check.limit} more sample_ref(s) could not be "
                   f"checked for the same reason")
    for where, left, right in undatable[:check.limit]:
        check.note(f"excluded as undatable: manifest.json{where} - {left!r} shipped, "
                   f"{right!r} answered, and no day could be pinned, so the two days are not "
                   f"comparable and neither is called wrong")
    if len(undatable) > check.limit:
        check.note(f"... and {len(undatable) - check.limit} more leaf/leaves excluded as "
                   f"undatable for the same reason")
    for where, left, right in differences[:check.limit]:
        check.fail(engine, f"manifest.json{where}",
                   "the value the engine answers from manifest()",
                   f"{left!r} shipped, {right!r} answered")
    if len(differences) > check.limit:
        check.suppressed += len(differences) - check.limit
    # how many leaves were compared, how many differed, and how many were left out: the
    # first number is the size of the question, the second is the answer, and the third is
    # the part of the question this machine could not ask.
    compared = _leaf_count(shipped)
    if pinned_ok:
        clock_text = f"at the pinned clock ({clock_note})"
    else:
        clock_text = ("at the runner's date, because no day could be pinned: the document "
                      "carries neither a generated_at day nor a measured_at day")
    parts = []
    if machine_leaves:
        parts.append(f"{len(machine_leaves)} excluded as machine-relative and named above, "
                     f"because {machine_reason}, and each was checked for staleness by the "
                     f"shipped document's own terms instead of compared ({len(stale)} of them "
                     f"stale and reported above)")
    if undatable:
        parts.append(f"{len(undatable)} excluded as undatable and named above, because no day "
                     f"could be pinned, so a shipped pack-day date and a regeneration's "
                     f"run-day date are not comparable")
    if unknown:
        parts.append(f"{len(unknown)} sample_ref(s) could not be checked at all, because the "
                     f"document's shape is not one this rule recognises, and they are named "
                     f"above: a check that could not ask is not the same as one that asked "
                     f"and found nothing")
    if parts:
        excluded_text = "; ".join(parts) + "; nothing else was excluded"
        if undatable or machine_leaves:
            excluded_text += ("; a green on this package is a WEAKER statement than a green "
                              "on a package whose leaves were all compared, because leaves "
                              "were left out of the comparison")
    elif pinned_ok:
        excluded_text = "nothing was excluded from this comparison"
    else:
        excluded_text = ("nothing was excluded from THIS comparison - the probe's expires_at "
                         "exclusion with no pinned day belongs to c05's perturbation "
                         "comparison, not to this one")
    check.note(f"compared {compared} declared leaf/leaves of "
               f"{os.path.relpath(path, root)} against what the engine answers {clock_text}; "
               f"{len(differences)} differed (counted as every scalar in the document, arrays "
               f"element by element); {excluded_text}")
    return check


def build_identity(ev, ctx, check: Check) -> Check:
    """1.4 section 4: `build` is <version>+<12 hex> over the tree it packs."""
    engine = ev["engine_id"]
    man = manifest(ev)
    if not _declares_14(man):
        check.not_applicable(f"the engine declares {man.get('contract_version')!r}, "
                             f"which does not require this")
        return check
    build = man.get("build")
    version = man.get("version")
    if not isinstance(build, str) or not build.strip():
        check.fail(engine, "build", "a string of the form <version>+<12 hex>",
                   repr(build))
        return check
    match = re.match(spec.BUILD_PATTERN, build)
    if not match:
        check.fail(engine, "build", "the form <version>+<12 hex>", repr(build))
        return check
    if match.group("version") != str(version):
        check.fail(engine, "build", f"a prefix naming the manifest version {version!r}",
                   repr(match.group("version")))
    package = ev.get("source") or ""
    if not os.path.isdir(package):
        check.skip("the package directory was not kept, so build cannot be recomputed")
        return check
    declared = man.get("shipped_paths")
    if isinstance(declared, list) and any(item in spec.BUILD_EXCLUDED_FILES
                                          for item in declared if isinstance(item, str)):
        # the file the value is written into is not part of the set the value is over:
        # "exactly this set" means exactly the files that are hashed
        check.fail(engine, "shipped_paths[]",
                   "no entry for the manifest file: it is excluded from the hash, so it "
                   "is neither declared nor required to be covered",
                   ", ".join(item for item in declared
                             if isinstance(item, str)
                             and item in spec.BUILD_EXCLUDED_FILES))
    if not isinstance(declared, list) or not all(isinstance(item, str) for item in declared):
        check.fail(engine, "shipped_paths",
                   "a list of paths relative to the package root", repr(declared)[:120])
        return check
    if declared != sorted(declared):
        check.fail(engine, "shipped_paths", "sorted ascending",
                   f"{declared[:6]}{' ...' if len(declared) > 6 else ''}")
    if len(set(declared)) != len(declared):
        check.fail(engine, "shipped_paths", "no duplicate entries",
                   "a path is listed twice")
    for entry in declared:
        if (not entry or entry.startswith("/") or entry.startswith("./")
                or entry.endswith("/") or "\\" in entry or ".." in entry.split("/")):
            check.fail(engine, "shipped_paths[]",
                       "a relative POSIX path, no leading './', no trailing '/'",
                       repr(entry))
    covered, missing = expand_shipped(declared, package)
    if missing:
        check.fail(engine, "shipped_paths[]", "a declared path that exists in the package",
                   ", ".join(missing[:6]))
    present = package_files(package)
    uncovered = sorted(set(present) - covered)
    if uncovered:
        check.fail(engine, "shipped_paths[]",
                   "a declared path covering every shipped file",
                   "not covered: " + ", ".join(uncovered[:6])
                   + (" ..." if len(uncovered) > 6 else ""))
    # bytecode and a VCS directory are never written by running a package, so their
    # presence is a shipping defect nobody else catches. `.cache` is written by tooling
    # during a run and the state-isolation check already fails a package that writes
    # beside its code, so it is exempt here and said so rather than assumed
    shipped_junk = []
    for base, dirs, files in os.walk(package):
        for name in dirs:
            if name in ("__pycache__", ".git"):
                shipped_junk.append(os.path.relpath(os.path.join(base, name), package)
                                    .replace(os.sep, "/") + "/")
        for name in files:
            if name.endswith((".pyc", ".pyo")):
                shipped_junk.append(os.path.relpath(os.path.join(base, name), package)
                                    .replace(os.sep, "/"))
    if shipped_junk:
        check.fail(engine, "shipped_paths[]",
                   "a package that ships no bytecode and no VCS directory",
                   "present: " + ", ".join(sorted(shipped_junk)[:6])
                   + (" ..." if len(shipped_junk) > 6 else ""))
    check.note("exempt from the hash and from coverage: __pycache__, *.pyc, .git and "
               ".cache (the first three are presence findings). The .cache exemption is "
               "the hash only, and it exists for a reason the opposite of what a build id "
               "is for: a cache written during a run would move the build id. Whether its "
               "PRESENCE is a finding is open, not decided here, and it is not c08 - c08 "
               "is state location and never mentions a cache")
    paths = sorted(covered & set(present))
    check.note(f"recomputed over {len(paths)} file(s) from the declared shipped_paths")
    try:
        recomputed = tree_build(str(version), package, paths)
    except OSError as exc:
        check.fail(engine, "build", "a tree the gate can read", f"{type(exc).__name__}: {exc}")
        return check
    if recomputed != build:
        check.fail(engine, "build", f"a value recomputed from the tree ({recomputed})",
                   repr(build))
    # THE SHIPPED FILE'S OWN build FIELD. Until 1.4.14 this check compared the answered
    # manifest to a recomputation, and two engines answer manifest() by recomputing, so both
    # sides were the code's opinion and the shipped manifest.json's build was compared to
    # nothing: a package whose shipped build said 1.0.0+deadbeefcafe passed c21 and the
    # verdict, with the tree untouched. A green c21 must mean the value the package SHIPS is
    # the value its own tree produces.
    shipped_path = _shipped_manifest_path(package)
    shipped_build = None
    if shipped_path:
        try:
            with open(shipped_path, "r", encoding="utf-8") as handle:
                shipped_doc = json.load(handle)
            shipped_build = shipped_doc.get("build")
        except (OSError, ValueError) as exc:
            check.fail(engine, "manifest.json", "a readable shipped manifest",
                       f"{type(exc).__name__}: {exc}")
        else:
            if shipped_build != recomputed:
                check.fail(engine, "manifest.json.build",
                           f"the value this package's own tree produces ({recomputed})",
                           repr(shipped_build))
            else:
                check.note(f"the shipped manifest.json declares build {shipped_build}, and "
                           f"the tree it packs produces exactly that")
    else:
        # a synthetic fixture need not ship one, but a package that does not is not compared
        # here and the report says so rather than leaving the row looking like a pass
        check.skip("this package ships no manifest.json at its root, so the build it ships "
                   "was not compared to the tree; the answered manifest was recomputed and "
                   "compared instead, which is the half that cannot catch a shipped value")
    return check


# -- 22 --------------------------------------------------------------------
def _day(value) -> str:
    text = str(value or "").strip()
    return text[:10] if len(text) >= 10 else text


def measurement_dates(ev, ctx, check: Check) -> Check:
    """A measured envelope is dated the day the artefact it cites was measured.

    c05 proves the manifest is generated from code by comparing two documents
    the engine produced under the same clock, so a date that is wrong in the
    same direction in both is invisible to it. This check reads the served
    document against its own evidence instead: the artefact a measured envelope
    names carries a recorded_at, and the envelope's measured_at must be that
    day. A rebuild does not move it; a re-measurement does.
    """
    engine = ev["engine_id"]
    load = ev.get("load") or {}
    roots = [load.get("root") or "", os.path.join(load.get("root") or "",
                                                  load.get("package") or "")]
    roots = [root for root in roots if root and os.path.isdir(root)]
    state_dir = (ev.get("state") or {}).get("dir")
    declared = capabilities(ev).get("state")
    measured = []
    for label, doc in (("manifest", manifest(ev)), ("capabilities", capabilities(ev))):
        if not doc:
            continue
        for path in envelope.find_paths(doc, lambda node: _is_envelope(node)
                                        and node.get("basis") == "measured"):
            measured.append((label, path, envelope.get_path(doc, path)))
    if not measured:
        check.skip("the engine reports no measured envelope, so no measurement "
                   "date could be checked")
        return check
    mismatched, unresolved, undated = [], [], []
    for label, path, node in measured:
        ref = node.get("sample_ref")
        if not ref:
            unresolved.append((label, path, "no sample_ref to resolve"))
            continue
        outcome = provenance.resolve(ref, roots, state_dir, declared)
        if not outcome.get("ok"):
            unresolved.append((label, path, f"{ref!r}: {outcome.get('why')}"))
            continue
        record = outcome.get("record") or {}
        recorded = _day(record.get("recorded_at"))
        if not recorded:
            for field in provenance.DATE_FIELDS:
                recorded = _day(record.get(field))
                if recorded:
                    break
        claimed = _day(node.get("measured_at"))
        if not recorded:
            undated.append((label, path, ref))
        elif claimed != recorded:
            mismatched.append((label, path, claimed, recorded, ref))
    if unresolved:
        for label, path, why in unresolved[:6]:
            check.fail(engine, "sample_ref", "a sample_ref this check can resolve, so "
                       "the measurement's own date can be read",
                       f"{label}{path[1:]}: {why}")
        if len(unresolved) > 6:
            check.note(f"{len(unresolved) - 6} further unresolved sample_ref values "
                       f"were not printed")
    if mismatched:
        for label, path, claimed, recorded, ref in mismatched[:6]:
            check.fail(engine, "measured_at",
                       f"the day {ref!r} records ({recorded})",
                       f"{label}{path[1:]}: measured_at {claimed or '(none)'!r}")
        if len(mismatched) > 6:
            check.note(f"{len(mismatched) - 6} further envelopes carry a measured_at "
                       f"their artefact does not record")
    if undated:
        listed = ", ".join(f"{label}{path[1:]}" for label, path, _ in undated[:4])
        check.fail(engine, "recorded_at", "an artefact that says when it was measured",
                   f"{len(undated)} envelope(s) cite one that carries no date: {listed}")
    if not (unresolved or mismatched or undated):
        check.note(f"all {len(measured)} measured envelopes carry the day their own "
                   f"artefact records")
    return check


# -- 23 --------------------------------------------------------------------
UNIT_DAYS = {"day": 1.0, "days": 1.0, "hour": 1 / 24, "hours": 1 / 24,
             "minute": 1 / 1440, "minutes": 1 / 1440, "week": 7.0, "weeks": 7.0}
DATE_PREFIX = re.compile(r"^(\d{4}-\d{2}-\d{2})")


def _calendar_days(later, earlier):
    """Whole calendar days between two date-shaped values, or None.

    Calendar days, not elapsed seconds: an `expires_at` is usually a date and a
    `measured_at` often carries a time of day, so subtracting timestamps reads a
    90-day envelope as 89.311 to 89.814 days and would report a representation
    difference as a contradiction. Only the date part of each value is read.
    """
    try:
        end = DATE_PREFIX.match(str(later or ""))
        start = DATE_PREFIX.match(str(earlier or ""))
        if not end or not start:
            return None
        return (datetime.date.fromisoformat(end.group(1))
                - datetime.date.fromisoformat(start.group(1))).days
    except ValueError:
        return None


def refresh_window(ev, ctx, check: Check) -> Check:
    """The window an engine declares is the window its own envelopes carry.

    ADVISORY: it reports on every run and does not change the verdict. The
    paragraph that defines `refresh_after` as how long a published number stays
    usable - and requires its value and unit to equal the distance between
    `measured_at` and `expires_at` - lands with the next contract version, and a
    red on a rule the contract has not written down is a red nobody can act on.
    It is required in the same change that writes the paragraph.

    The comparison is in calendar days: an `expires_at` is usually a date and a
    `measured_at` often carries a time of day, so subtracting timestamps reads a
    90-day envelope as 89.311 to 89.814 days and calls a representation
    difference a contradiction.

    An envelope with no `measured_at` cannot be judged here, and the note says
    how many were left out and why: a policy envelope has no measurement day, so
    its expiry is derived from whatever the engine chooses and this check cannot
    see it.
    """
    engine = ev["engine_id"]
    declared_doc = capabilities(ev).get("refresh_after")
    if not isinstance(declared_doc, dict):
        check.fail(engine, "refresh_after", "an envelope declaring the window a "
                   "published number stays usable", repr(declared_doc))
        return check
    unit = str(declared_doc.get("unit") or "").strip().lower()
    try:
        declared = float(declared_doc.get("value")) * UNIT_DAYS[unit]
    except (TypeError, ValueError, KeyError):
        check.fail(engine, "refresh_after.unit", f"a unit this check can convert "
                   f"({', '.join(sorted(UNIT_DAYS))})",
                   f"{declared_doc.get('value')!r} {declared_doc.get('unit')!r}")
        return check
    judged, unjudged, mismatched = 0, [], []
    for label, doc in (("manifest", manifest(ev)), ("capabilities", capabilities(ev))):
        if not doc:
            continue
        for path in envelope.find_paths(doc, lambda node: _is_envelope(node)
                                        and node.get("basis") == "measured"):
            node = envelope.get_path(doc, path)
            span = _calendar_days(node.get("expires_at"), node.get("measured_at"))
            if span is None:
                unjudged.append((label, path, node.get("basis"),
                                 node.get("measured_at"), node.get("expires_at")))
                continue
            judged += 1
            if abs(span - declared) > 1e-9:
                mismatched.append((label, path, span))
    for label, path, span in mismatched[:6]:
        check.fail(engine, "expires_at", f"a window of {declared:g} days, the one "
                   f"refresh_after declares",
                   f"{label}{path[1:]}: {span} calendar days")
    if len(mismatched) > 6:
        check.note(f"{len(mismatched) - 6} further envelopes carry a window the "
                   f"declaration does not")
    policy_blind = [row for row in unjudged if row[2] == "policy"
                    and not row[3]]
    total = judged + len(unjudged)
    # the denominator is printed on every run, pass or fail: a count that could
    # silently shrink is the thing this gate has spent the night removing
    denominator = (f"{judged} of {total} judged, {len(unjudged)} excluded, "
                   f"{len(policy_blind)} policy without a measured_at")
    # printed on every run, pass or fail: a count that could silently shrink is the
    # thing this gate has spent the night removing
    check.note(denominator)
    if unjudged:
        kinds = ", ".join(sorted({f"{basis or 'no basis'}"
                                  for _, _, basis, _, _ in unjudged}))
        check.note(f"an envelope with no measured_at and/or no expires_at cannot be "
                   f"judged here ({kinds}). A policy envelope has no measurement day, "
                   f"so its expiry is derived from whatever the engine chooses and "
                   f"this check cannot see it")
    if judged and not mismatched:
        check.note(f"all envelopes judged carry the {declared:g}-day window "
                   f"refresh_after declares")
    return check



# -- 24 --------------------------------------------------------------------
def _segments(shape: str) -> list:
    """A path as (name, index) pairs: index is "*" for a wildcard, a number, or ""."""
    out = []
    for part in shape.split("."):
        if not part:
            continue
        name, bracket, index = part.partition("[")
        index = index.rstrip("]").strip() if bracket else ""
        out.append((name, "*" if index == "" and bracket else index))
    return out


def _values_at(node, segments):
    """Every value the shape names in this document.

    A key that is not there yields nothing, which is what makes a missing key a
    null for this check: a document that does not carry a field has not published
    a value at it.
    """
    if not segments:
        yield node
        return
    name, index = segments[0]
    rest = segments[1:]
    if name:
        if not isinstance(node, dict) or name not in node:
            return
        node = node[name]
    if index == "*":
        if not isinstance(node, list):
            return
        for item in node:
            yield from _values_at(item, rest)
    elif index:
        if not isinstance(node, list):
            return
        try:
            position = int(index)
        except ValueError:
            return
        if 0 <= position < len(node):
            yield from _values_at(node[position], rest)
    else:
        yield from _values_at(node, rest)


def _publishes(value) -> bool:
    """Does this value publish anything, or is it the null the entry declares?"""
    if value is None:
        return False
    if isinstance(value, dict):
        return any(_publishes(item) for item in value.values())
    if isinstance(value, list):
        return any(_publishes(item) for item in value)
    return True


def not_applicable_path(ev, ctx, check: Check) -> Check:
    """An entry's field is null in every row the entry's own path names.

    c04 asks that a field be null somewhere and explained. This asks the other
    half of the same sentence: that it is null everywhere the entry's path names.
    A document that files not_applicable for `costs[].codecs` and then publishes a
    codec on four of its seven cost rows has said two things at once, and c04
    cannot see it, because its rule is satisfied by the presence of one null.

    What counts as a published value, because this is the check:
      - a missing key publishes nothing. The path names no value there;
      - None publishes nothing. It is the null the entry declares;
      - a dict or a list publishes when it carries at least one non-null leaf, at
        any depth. A row whose field is {"video": null, "audio": null} has said
        the same thing as a row whose field is null, and this check does not
        report it;
      - an empty dict and an empty list carry no leaf, so they publish nothing;
      - an empty string IS a published value: it is a scalar the engine chose to
        write, and a field that does not apply is written as null, not as "".

    The reason text is not judged here. Whether a reason is true of the document
    it sits in is not a mechanical question, and a check that pretended to answer
    it would wave through the documents this one catches.

    The path is read as the entry wrote it, and that is not a detail: an earlier
    version normalised it first, which widened `languages[0].obtain` into
    `languages[*].obtain` and reported three findings where the truth was one.
    The check was then reporting rows the entry never spoke for, which is the same
    class of error as the defect it exists to find. A concrete index names that
    row; only `[]` or `[*]` speaks for every row.
    """
    engine = ev["engine_id"]
    man, caps = manifest(ev), capabilities(ev)
    entries = _entries(caps, man)
    if not entries:
        check.not_applicable("no document declares a not_applicable entry")
        return check
    judged = 0
    offending = 0
    unreached = 0
    for where, field, reason, _shape_of_entry in entries:
        document = man if where == "manifest" else caps
        # the path as the entry wrote it: a concrete index names that row, and only
        # `[]` or `[*]` speaks for every row. Normalising first would widen
        # `languages[0].obtain` into `languages[*].obtain` and report rows the entry
        # never spoke for.
        shape = str(field or "").strip().lstrip("$.")
        if not shape:
            continue
        values = list(_values_at(document, _segments(shape)))
        if not values:
            # a path that reaches nothing and a path that reaches only nulls read the
            # same from outside: both publish no value, so both would pass. They are
            # not the same statement, and the difference is the one that hid a broken
            # resolver behind a green for a whole round: a path that resolves to zero
            # values is an entry nobody can check, and this check says so instead of
            # counting it as agreement.
            unreached += 1
            check.fail(engine, f"{where}.not_applicable[{field}]",
                       "a path that reaches at least one value in the document the "
                       "entry sits in, so the claim that the field does not apply can "
                       "be checked",
                       f"not_applicable for {field}, and the path reaches no value at "
                       f"all: a path that reaches nothing and a path that reaches only "
                       f"nulls are indistinguishable from outside")
            continue
        judged += 1
        published = [value for value in values if _publishes(value)]
        if not published:
            continue
        offending += 1
        check.fail(engine, f"{where}.not_applicable[{field}]",
                   "the field null in every row the entry's path names",
                   f"not_applicable for {field}, and the document publishes a "
                   f"value for it in {len(published)} of {len(values)} rows")
    check.note(f"{judged} entr{'y' if judged == 1 else 'ies'} judged against the "
               f"document it sits in, {offending} naming a path that document "
               f"publishes a value at, {unreached} naming a path that reaches nothing")
    return check



# -- 25 --------------------------------------------------------------------
# The identity a document prints for the machine rendering it. Read from the
# document, never from the engine's code and never from the caller's word: the
# rule this check enforces is internal consistency, so the value it compares
# against has to be one the document says about itself.
_MACHINE_KEYS = ("host_identity", "build_identity", "rendered_on",
                 "machine_identity")
_MACHINE_IN_BUILD = ("identity", "host_identity", "build_identity", "rendered_on")
# the field a row stamps itself with. measured_on is the name the engines use; it
# is the only one, and the refusal says so by name rather than guessing at others.
_STAMP_KEYS = ("measured_on",)
# the fields a row may name the format it produced in, and the intent it served:
# the two the contract's own cost rows are keyed on, which is how a published cost
# is traced back to the row that measured it.
_FORMAT_KEYS = ("format", "extension", "output_format", "target")


def _json_documents(ev, limit_files: int = 60):
    """The engine's own JSON documents, as (path relative to the package, object).

    A document that is not valid JSON, or is larger than a table of measurements
    has any reason to be, is skipped rather than guessed at: every note that names
    a document names the file it read, so a skip is visible as a file that never
    appears.
    """
    root = str((ev.get("load") or {}).get("root") or "").strip()
    if not root or not os.path.isdir(root):
        return []
    found = []
    for dirpath, dirnames, filenames in os.walk(root):
        relative = os.path.relpath(dirpath, root)
        depth = 0 if relative == "." else relative.count(os.sep) + 1
        dirnames[:] = [name for name in sorted(dirnames)
                       if not name.startswith(".") and name != "__pycache__"]
        if depth >= 2:
            dirnames[:] = []
        for name in sorted(filenames):
            if not name.endswith(".json"):
                continue
            path = os.path.join(dirpath, name)
            try:
                if os.path.getsize(path) > 8_000_000:
                    continue
                with open(path, "r", encoding="utf-8") as handle:
                    found.append((os.path.relpath(path, root), json.load(handle)))
            except (OSError, ValueError):
                continue
            if len(found) >= limit_files:
                return found
    return found


def _state_documents(ev):
    """The JSON documents the engine itself declares it keeps, in name order.

    The capability answer's `state.files` is the engine naming its own tables, so
    it comes before any search of the package: a document an engine declares is one
    it stands behind, and a document the gate found by walking is one it guessed at.
    """
    caps = capabilities(ev)
    files = (caps.get("state") or {}).get("files")
    out = []
    if not isinstance(files, dict):
        return out
    for name in sorted(files):
        path = files[name]
        if not isinstance(path, str) or not path.endswith(".json"):
            continue
        try:
            if os.path.getsize(path) > 8_000_000:
                continue
            with open(path, "r", encoding="utf-8") as handle:
                out.append((f"state.files[{name!r}]", json.load(handle)))
        except (OSError, ValueError):
            continue
    return out


def _rows_of(document):
    """Every row the document publishes, as (key, index, row).

    The shape is the engine's, not the gate's. A list of rows under a name and an object
    keyed by record id whose values are rows are both tables of rows, and neither is more
    a table than the other. An earlier version read only lists found under six guessed
    names, which is the schema guess this check's own docstring forbids - and it reported
    a package that serves an object keyed by record id as a package that "served no table
    with rows", which is a statement about the engine and was false. tts r60 is exactly
    that shape: measurements.json carries artefacts as an object of named artefacts.
    """
    if not isinstance(document, dict):
        return []
    out = []
    for key, value in document.items():
        if isinstance(value, list):
            for index, row in enumerate(value):
                if isinstance(row, dict):
                    out.append((key, index, row))
        elif isinstance(value, dict) and value and all(
                isinstance(row, dict) for row in value.values()):
            for index, row in enumerate(value.values()):
                out.append((key, index, row))
    return out


def _pointer_value(document, pointer):
    """(value, where) the declared JSON pointer names in this document, or (None, "").

    The contract gives an engine a way to say where its machine identity lives. A check
    that reads four guessed key names instead of the declaration punishes the engine that
    declares and rewards the one that happens to guess the same words - which is the same
    defect as the row finder that read six guessed collection names, one field over.
    """
    if not isinstance(document, dict) or not isinstance(pointer, str) or not pointer.strip():
        return None, ""
    node = document
    for part in [p for p in pointer.strip().split("/") if p]:
        part = part.replace("~1", "/").replace("~0", "~")
        if isinstance(node, dict) and part in node:
            node = node[part]
        elif isinstance(node, list) and part.isdigit() and int(part) < len(node):
            node = node[int(part)]
        else:
            return None, pointer.strip()
    if isinstance(node, str) and node.strip():
        return node.strip(), pointer.strip()
    return None, pointer.strip()


def _machine_of(document, pointer=""):
    """(identity, where) as the document prints it, or (None, "").

    The declared pointer first: when an engine says where its identity is, that is where
    it is read, and a declared pointer that lands on nothing is reported by name by the
    caller rather than quietly replaced by a guess.
    """
    if not isinstance(document, dict):
        return None, ""
    if pointer:
        value, where = _pointer_value(document, pointer)
        if value is not None:
            return value, where
        return None, f"{where} (declared, empty or absent)"
    for key in _MACHINE_KEYS:
        value = document.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip(), key
    build = document.get("build")
    if isinstance(build, dict):
        for key in _MACHINE_IN_BUILD:
            value = build.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip(), f"build.{key}"
    return None, ""


def _host_copy(ev, declared_path):
    """The engine's own copy of the document at a declared path, when it declares one.

    A declaration says where the table is (`path`) and what it is (`kind`). A `packaged`
    table is the one in the package and is read there. A `host-read` table is the one the
    engine wrote on this machine: the package copy is the document before the run, and
    judging it means judging a copy nobody published. The engine names its own files in
    `state.files`, so the host copy is found by the basename of the declared path rather
    than by guessing a store layout, and when no declared file matches, the caller falls
    back to the package and says so in the place it reports.
    """
    base = os.path.basename(str(declared_path or ""))
    if not base:
        return None
    files = (capabilities(ev).get("state") or {}).get("files")
    if not isinstance(files, dict):
        return None
    for name in sorted(files):
        path = files[name]
        if not isinstance(path, str) or os.path.basename(path) != base:
            continue
        try:
            if os.path.getsize(path) > 8_000_000:
                continue
            with open(path, "r", encoding="utf-8") as handle:
                document = json.load(handle)
        except (OSError, ValueError):
            continue
        if _rows_of(document):
            return f"state.files[{name!r}]", document
    return None


def _measurement_table(ev):
    """The document carrying the rows and the machine that rendered them.

    Declared state first, the package second: an engine whose state declaration is
    broken or unreadable is c08's finding, and this check must not turn it into a
    silent pass by finding nothing to judge.
    """
    declaration = manifest(ev).get("measurement_table") or {}
    pointer = str((declaration.get("build_pointer") or "")).strip()
    # The declaration names the table's path AND where the machine identity sits in it, so
    # the declared path is read first. Reading the state documents first found a document
    # with rows and stopped, and the pointer was then resolved against the wrong document -
    # which is how a correct declaration still read as "leaves it empty".
    root = str((ev.get("load") or {}).get("root") or "")
    declared_path = str((declaration.get("path") or "")).strip()
    kind = str((declaration.get("kind") or "")).strip()
    # A host-read table is the document the engine wrote on this machine; the package copy
    # is the document before the run. Judging the package copy judges a document nobody
    # published, and it does so silently because the two agree until something changes one
    # of them - which is how a fixture that mutates the published copy proved nothing.
    if declared_path and kind == "host-read":
        found = _host_copy(ev, declared_path)
        if found is not None:
            where, document = found
            host, host_where = _machine_of(document, pointer)
            return where, host_where, host, _rows_of(document)
    if declared_path and root:
        candidate = os.path.join(root, declared_path)
        if os.path.isfile(candidate):
            try:
                with open(candidate, "r", encoding="utf-8") as handle:
                    document = json.load(handle)
            except (OSError, ValueError):
                document = None
            if isinstance(document, dict) and _rows_of(document):
                host, host_where = _machine_of(document, pointer)
                where = declared_path
                if kind == "host-read":
                    where = (f"{declared_path} (the package copy: the engine declares "
                             "kind host-read and names no host file at that path)")
                return where, host_where, host, _rows_of(document)
    declared = [(where, document) for where, document in _state_documents(ev)
                if _rows_of(document)]
    if declared:
        # the engine named these tables itself, so one of them is the table: a
        # search of the package would find the copy the engine shipped, which is
        # the document before whatever it did to its own copy, and would report a
        # document the engine no longer serves
        for where, document in declared:
            host, host_where = _machine_of(document, pointer)
            if host is not None:
                return where, host_where, host, _rows_of(document)
        where, document = declared[0]
        _, host_where = _machine_of(document, pointer)
        return where, host_where if pointer else "", None, _rows_of(document)
    for where, document in _json_documents(ev):
        rows = _rows_of(document)
        if not rows:
            continue
        host, host_where = _machine_of(document, pointer)
        if host is not None:
            return where, host_where, host, rows
    return "", "", None, []


def _stamp(row):
    for key in _STAMP_KEYS:
        value = row.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _stamp_state(row):
    """The machine stamp on a row, and whether it is absent, empty or set.

    An absent field is an engine saying nothing; an empty string is an engine
    declining to say. They used to be the same value here, and a verified row with
    either fell through to "measured on another machine", which is a third
    statement and the wrong one.
    """

    present = False
    for key in _STAMP_KEYS:
        if key in row:
            present = True
            value = row.get(key)
            if isinstance(value, str) and value.strip():
                return "set", value.strip()
    return ("empty" if present else "absent"), ""


def _format_of(row):
    for key in _FORMAT_KEYS:
        value = row.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


# keys whose number is an identifier rather than a measurement: a row index or a
# version is not work that was done, so a row carrying only those has not measured
# anything and is not asked for a stamp.
_IDENTIFIER_KEYS = ("id", "index", "position", "row", "line", "seq", "version")


def _carries_a_measurement(node, depth: int = 0) -> bool:
    """Does this row carry a number greater than zero anywhere below it?

    That is what makes a row a measurement rather than a row that was excluded
    before anything was run: an excluded row's attempts, elapsed seconds and byte
    counts are all zero. The predicate is about the row's own numbers, not about a
    status word, so it does not need to know any engine's vocabulary.
    """
    if depth > 4 or isinstance(node, bool):
        return False
    if isinstance(node, (int, float)):
        return node > 0
    if isinstance(node, (str, bytes)) or node is None:
        return False
    if isinstance(node, list):
        return any(_carries_a_measurement(item, depth + 1) for item in node)
    if isinstance(node, dict):
        return any(_carries_a_measurement(value, depth + 1)
                   for name, value in node.items()
                   if str(name).lower() not in _IDENTIFIER_KEYS)
    return False


def _no_machine_reason(host_where: str) -> str:
    """Why the rendering machine is missing, in words the engine can act on.

    A document that leaves the field its own declaration names empty has done something
    different from a document that names no machine anywhere, and the message says which.
    The old sentence blamed the document for a field the gate had been told to read.
    """
    if host_where and "(declared" in host_where:
        pointer = host_where.split(" (declared")[0]
        return (f"the declared build_pointer names {pointer} and this document leaves it "
                f"empty or absent: either the engine must stamp it, or the declaration "
                f"must name a field it writes")
    return "no document in the package names a rendering machine"


def _nearest_stamp(ev):
    """The closest thing to a machine stamp the documents carry, and where.

    Used only when no document names a rendering machine: it lets the finding say
    what the engine's vocabulary does hold, in its own words, instead of only what
    is missing.
    """
    for where, document in _state_documents(ev) + _json_documents(ev):
        if not isinstance(document, dict):
            continue
        value = document.get("measured_on")
        if isinstance(value, str) and value.strip():
            return value.strip(), f"{where} measured_on"
        for key, index, row in _rows_of(document):
            value = row.get("measured_on")
            if isinstance(value, str) and value.strip():
                return value.strip(), f"{where} {key}[{index}].measured_on"
    return None, ""


def _contract_text(path):
    """(declared, computed, body length) for a CONTRACT.md, or (None, None, 0)."""
    try:
        raw = open(path, encoding="utf-8").read()
    except OSError:
        return None, None, 0
    head, _, body = raw.partition("\n\n")
    found = re.search(r"^contract_text:\s*([0-9a-f]{12})\s*$", head, re.M)
    computed = hashlib.sha256(body.rstrip().encode("utf-8")).hexdigest()[:12]
    return (found.group(1) if found else None), computed, len(body)


def contract_text(ev, ctx, check: Check) -> Check:
    """The contract text a package ships is identified by a digest, and compared.

    "The package ships this text verbatim" was a convention, and a convention is what let
    three engines disagree about where a machine is recorded. A digest over the body makes
    "the same text" a comparison rather than an assumption, and the comparison is the whole
    point: a line nobody compares is a line that can drift silently.

    The digest covers the body below the front matter, so the line that carries it can sit
    in the front matter without chasing itself. Where a run is handed one package the
    comparison cannot run, and this says so instead of passing quietly.
    """
    engine = ev["engine_id"]
    root = (ev.get("load") or {}).get("root") or ""
    path = os.path.join(root, "CONTRACT.md") if root else ""
    if not path or not os.path.exists(path):
        check.not_applicable("this package ships no CONTRACT.md at its root, so there is "
                             "no text to identify")
        return check
    declared, computed, size = _contract_text(path)
    if declared is None:
        check.fail(engine, "contract_text",
                   "a `contract_text: <12 hex>` line in the document's front matter, "
                   "identifying the text the package ships",
                   f"the document carries no contract_text line, and its body "
                   f"({size} bytes) hashes to {computed}")
        return check
    if declared != computed:
        check.fail(engine, "contract_text",
                   f"contract_text {computed}, the digest of this document's own body",
                   f"the document declares {declared}, so the line does not describe the "
                   f"text it sits in")
        return check
    fleet = ctx.get("fleet_contract_texts") or {}
    others = {k: v for k, v in fleet.items() if k != engine and v}
    if not others:
        check.not_applicable(f"this package's text hashes to {computed}; the comparison "
                             "across packages did not run, because this run was given one "
                             "package")
        return check
    differ = {k: v for k, v in others.items() if v != computed}
    if differ:
        names = ", ".join(f"{k} {v}" for k, v in sorted(differ.items()))
        check.fail(engine, "contract_text",
                   f"one text across the fleet: this package ships {computed}",
                   f"the packages shipping different text: {names}")
        return check
    check.note(f"{len(others) + 1} packages ship the same text, {computed}")
    return check


def published_build(ev, ctx, check: Check) -> Check:
    """A cost row published as current belongs to the machine rendering it.

    Three identities live in a formats document and none of them is the package
    build: the machine that measured a row (measured_on), the machine the document
    reports as rendering it (build.identity here, host_identity or rendered_on
    elsewhere), and the package build string. Comparing a row against the package
    build reds every cut ever signed, including the one whose own table those rows
    came from, so that is not the comparison. The one that means something needs no
    trust: a document that prints the identity of the machine rendering it must not
    publish a cost from a row stamped with a different one. Until 1.4.10 nothing
    compared the two, and a row from one machine appearing under another machine's
    header went unnoticed.

    The rows judged are the rows that carry a measurement, not every row in the
    table: a row excluded before anything was run has no work to attribute, and a
    row that reports attempts and seconds must say which machine spent them. That
    is a fact about the row's own numbers, so it needs no engine's status word, and
    it is the half that catches a measured row carrying no stamp at all.

    A document that prints no rendering identity cannot be judged this way, and
    that is a finding as well: the finding names what the document's own vocabulary
    does hold, so the next person knows what that engine would have to add.

    Two legs, and the record says which ran. Leg one is internal consistency, above.
    Leg two is the identity the engine declares for itself when it loads: weaker,
    because an engine that declares its identity wrongly passes it, but it catches a
    document that is internally consistent and reports the wrong host.
    """
    engine = ev["engine_id"]
    caps = capabilities_for_costs(ev)
    costs = caps.get("costs")
    if not isinstance(costs, list):
        check.not_applicable("the engine publishes no cost list")
        return check
    current = [row for row in costs
               if isinstance(row, dict) and row.get("cost_state") == "current"]
    if not current:
        check.not_applicable(f"none of the {len(costs)} cost rows is published as "
                             "current, so no row claims to describe this machine")
        return check
    # The declaration is required, not merely checked when present. An engine that publishes
    # a cost as current claims this machine measured it, and a claim of that kind needs a
    # declared place where the machine is named - otherwise the gate's comparison has a
    # subject it was never told how to find, and each engine invents its own place.
    declaration = manifest(ev).get("measurement_table")
    if not isinstance(declaration, dict) or not str(declaration.get("build_pointer") or "").strip():
        check.fail(engine, "measurement_table.build_pointer",
                   "a declared pointer naming where the rendering machine is recorded, so a "
                   "row published as current can be attributed to a machine",
                   f"{len(current)} cost row(s) are published as current and the manifest "
                   f"declares "
                   + ("no measurement_table at all" if not isinstance(declaration, dict)
                      else "no build_pointer in its measurement_table"))
    declared = str((ev.get("load") or {}).get("declared_identity") or "").strip()
    where, host_where, host, rows = _measurement_table(ev)
    if host is None:
        stamped = [row for _, _, row in rows if _stamp(row)]
        nearest, nearest_where = _nearest_stamp(ev)
        vocabulary = (f"; the nearest machine-facing stamp its documents carry is "
                      f"{nearest!r} at {nearest_where}"
                      if nearest else
                      "; no document in the package carries a machine stamp of any "
                      "kind")
        if stamped:
            check.fail(engine, "measured_on",
                       "the document to name the machine that rendered it, so its "
                       "stamped rows can be told from another machine's",
                       f"{len(stamped)} of {len(rows)} rows in {where or 'the package'} "
                       f"are stamped with a machine identity and "
                       f"{_no_machine_reason(host_where)}{vocabulary}")
        else:
            check.fail(engine, "host_identity",
                       "an identity for the machine that rendered the document, and a "
                       "stamp on every row published as current",
                       f"{_no_machine_reason(host_where)}, and "
                       f"{len(current)} of {len(costs)} rows are published as current "
                       f"with nothing saying which machine measured them{vocabulary}")
        check.note(f"{len(current)} of {len(costs)} rows judged as current, "
                   f"{len(stamped)} stamped, 0 compared: there is no printed host to "
                   "compare against")
        check.note("leg 1 (internal consistency) could not run; leg 2 (the engine's "
                   f"declared identity) {'was not reached' if not declared else 'was not reached either'}")
        return check

    measured = [(key, index, row) for key, index, row in rows
                if _carries_a_measurement(row)]
    wrong = [(key, index, row) for key, index, row in measured
             if _stamp(row) and _stamp(row) != host]
    unstamped = [(key, index, row) for key, index, row in measured if not _stamp(row)]
    for key, index, row in wrong[:6]:
        named = _format_of(row) or f"{key}[{index}]"
        check.fail(engine, f"{named}/{row.get('intent')}" if row.get("intent") else named,
                   f"a row carrying a measurement, measured on the machine rendering "
                   f"this document ({host}, from {where} {host_where})",
                   f"measured on {_stamp(row)}")
    if len(wrong) > 6:
        check.note(f"{len(wrong) - 6} further rows carry another machine's stamp")
    for key, index, row in unstamped[:6]:
        named = _format_of(row) or f"{key}[{index}]"
        check.fail(engine, f"{named}.measured_on",
                   f"the machine a measured row was taken on ({host}, from {where} "
                   f"{host_where})",
                   "carries a measurement and no measured_on")
    if len(unstamped) > 6:
        check.note(f"{len(unstamped) - 6} further measured rows carry no stamp")
    check.note(f"the document reports its rendering machine at {where} {host_where}: "
               f"{host}")
    check.note(f"{len(rows)} row(s) in {where}, {len(measured)} carrying a "
               f"measurement, {len(measured) - len(unstamped)} stamped: "
               f"{len(measured) - len(wrong) - len(unstamped)} agree with that identity, "
               f"{len(wrong)} stamped with another machine, {len(unstamped)} carrying a "
               f"measurement and no stamp; the other {len(rows) - len(measured)} row(s) "
               f"carry no measurement and are not asked for one")
    # the served answer is judged too, when it carries stamps: a cost row published
    # as current that names a machine is a claim about this machine, whichever
    # document it is written in. formats stamps its rows in the table and not in the
    # answer, and the fixture stamps both; a check that read only one of the two
    # would pass a document that contradicted itself.
    answer_wrong = [row for row in current if _stamp(row) and _stamp(row) != host]
    # a row that writes measured_on and leaves it empty is making a claim: it says
    # this cost has no machine behind it. A row that does not write the field at all
    # is making none, and that is the table's business rather than the answer's.
    answer_empty = [row for row in current
                    if "measured_on" in row and not _stamp(row)]
    for row in answer_empty[:6]:
        check.fail(engine, f"costs[{row.get('format')}/{row.get('intent')}].measured_on",
                   f"a cost row published as current to name the machine that measured "
                   f"it ({host}, from {where} {host_where})",
                   "published as current with measured_on written and empty")
    for row in answer_wrong[:6]:
        check.fail(engine, f"costs[{row.get('format')}/{row.get('intent')}].measured_on",
                   f"a cost row published as current, measured on the machine "
                   f"rendering this document ({host}, from {where} {host_where})",
                   f"published as current and measured on {_stamp(row)}")
    if len(answer_wrong) > 6:
        check.note(f"{len(answer_wrong) - 6} further published cost rows carry another "
                   "machine's stamp")
    if answer_wrong:
        pass
    # leg two: the identity the engine declares for itself. Weaker than the first
    # leg, because an engine that declares its identity wrongly passes it, and
    # worth running because it catches a document that is internally consistent and
    # names the wrong host.
    if declared:
        if declared != host:
            check.fail(engine, "host_identity",
                       f"the document and the engine to name the same rendering "
                       f"machine ({declared}, the identity the engine declares)",
                       f"the document reports {host} at {where} {host_where} and the "
                       f"engine declares {declared}: one of the two is wrong and a "
                       f"reader cannot tell which")
        else:
            check.note(f"leg 2 ran: the engine declares {declared}, the same identity "
                       f"the document reports")
    else:
        check.note("leg 2 did not run: the engine declares no identity of its own "
                   "when it loads, so only internal consistency was judged")
    return check


# -- 26 --------------------------------------------------------------------
def _table_for(ev, table: dict):
    """The foreign table the engine served, and where it was read from."""
    declared = [(where, document) for where, document in _state_documents(ev)
                if _rows_of(document)]
    pointer = str((table or {}).get("build_pointer") or "")
    for where, document in declared:
        if _machine_of(document, pointer)[0] is not None:
            return where, document
    path = str((table or {}).get("path") or "")
    kind = str((table or {}).get("kind") or "")
    if path and kind == "host-read":
        found = _host_copy(ev, path)
        if found is not None:
            return found
    for where, document in declared:
        if _machine_of(document, pointer)[0] is not None:
            return where, document
    root = str((ev.get("load") or {}).get("root") or "")
    if path and root:
        candidate = os.path.join(root, path)
        try:
            with open(candidate, "r", encoding="utf-8") as handle:
                return path, json.load(handle)
        except (OSError, ValueError):
            pass
    return "", {}


VERIFIED_STATUS = ("verified", "ok", "passed", "current", "good")


def _first_date(node) -> str:
    """The first date a record prints, in any of the names a record may use."""
    for field in provenance.DATE_FIELDS:
        value = (node or {}).get(field)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _is_number(node) -> bool:
    return isinstance(node, (int, float)) and not isinstance(node, bool)


def _number_sets(node, scalars=None, lists=None):
    """The numbers a document carries, kept as the sets it carries them in.

    A record holds a sample set as a list and single numbers as scalars, and the two must
    not be pooled: ocr's cost record carries its 80 runs in `values` beside `n` = 80, and
    a median taken across both is the median of a set the engine never measured. So each
    list of numbers stays one sample set and the scalars stay separate.
    """
    scalars = [] if scalars is None else scalars
    lists = [] if lists is None else lists
    if isinstance(node, dict):
        for value in node.values():
            _number_sets(value, scalars, lists)
    elif isinstance(node, list):
        numbers = [float(value) for value in node if _is_number(value)]
        if numbers:
            lists.append(numbers)
        for value in node:
            if isinstance(value, (dict, list)):
                _number_sets(value, scalars, lists)
    elif _is_number(node):
        scalars.append(float(node))
    return scalars, lists


def _median(numbers):
    ordered = sorted(numbers)
    middle = len(ordered) // 2
    return (ordered[middle] if len(ordered) % 2 else
            (ordered[middle - 1] + ordered[middle]) / 2)


def _derived_from(sets, value) -> bool:
    """Is this number one the record carries, or the median of a set it carries?

    The median as well as a member, because a cost is the median of its sample set and an
    even-sized set's median need not be in the set at all: ocr's cost.read.named is the
    median of 80 runs and appears nowhere in the list it was computed from. A rule that
    asked only for a member would have failed the one row the whole ocr cost surface
    hangs on, which is the same shape of mistake as reading a sentence for a row name.
    """
    scalars, lists = sets
    def same(other):
        return abs(other - value) <= 1e-9 * max(1.0, abs(value))
    if any(same(number) for number in scalars):
        return True
    for numbers in lists:
        if any(same(number) for number in numbers) or same(_median(numbers)):
            return True
    return False


def foreign_table(ev, ctx, check: Check) -> Check:
    """What an engine does with a table of measurements it did not take.

    The gate cannot know any engine's table schema, and must not: a gate that knows
    the shape can be fooled by a table that matches the shape. So the construction is
    the engine's own declaration and nothing else. `measurement_table` names where the
    table lives and whether it is host-read or packaged, and then one of two things:
    a `foreign_fixture` the engine ships and has proved readable, or a `build_pointer`
    the gate rewrites to a build no host recognises.

    An engine that declares neither is refused by name at fail weight, and the text
    says "no measurement_table declaration": a skip here would report the same green
    for an engine whose foreign behaviour is unknown and one whose foreign behaviour
    is right, and the difference is the whole point of the leg.

    The rule the constructed document is judged by is the one every engine in this
    fleet claims: a row measured on another machine is not published as a cost. So
    A verified row this leg cannot attribute to a machine is a finding in its own right,
    in two cases that are reachable under either construction: the stamp is an empty
    string, which is an engine declining to say, or the field is absent, which is an
    engine saying nothing. The third case - a stamp that names no machine - is
    definable only under a foreign_fixture construction, where the engine ships a
    document naming a real foreign machine and a row's stamp can be compared against
    it. Under a build_pointer the document's identity is a build string, so a
    legitimately foreign row is unattributable by design and the rule would red the
    reference fixture; anyone who wants that case has to take the fixture route.

    every row of the foreign table that carries a measurement is checked against the
    answer: measured on this machine and it must be published as current; measured
    elsewhere and it must not carry a cost; declared with no verified row and it must
    not carry a cost either. Each finding says which construction judged it.
    """
    engine = ev["engine_id"]
    manifest_doc = manifest(ev)
    table = manifest_doc.get("measurement_table")
    if not isinstance(table, dict):
        check.fail(engine, "measurement_table",
                   "a declaration of where this engine keeps its table of "
                   "measurements and whether it is host-read or packaged, so the gate "
                   "can construct a table the engine did not measure",
                   "no measurement_table declaration: the foreign leg cannot be "
                   "constructed, so nothing here says what this engine does with "
                   "another machine's table")
        check.note("no measurement_table declaration: the foreign leg is refused by "
                   "name, not skipped, because a skip and a pass look the same")
        return check
    foreign = ev.get("foreign")
    construction = str(ev.get("foreign_construction") or "")
    # How the table came to exist, in words that parse. A construction the probe
    # performed is the engine's own mechanism and is named with the path it landed at;
    # a table the gate's fixture built was never served by an engine at all, and saying
    # "the engine's own a hand-built table" is a sentence a reader stops trusting.
    _path = str((table or {}).get("path") or "")
    if ev.get("foreign_built_by_fixture"):
        construction_clause = ("built by the gate's fixture and not served by the engine"
                               + (f", a table at {_path!r}" if _path else ""))
    else:
        construction_clause = (f"constructed from the engine's own {construction}"
                               + (f" at {_path!r}" if construction and _path else ""))
    note = str(ev.get("foreign_note") or "")
    if not isinstance(foreign, dict):
        check.fail(engine, "measurement_table",
                   "a foreign_fixture or a build_pointer the gate can construct the "
                   "foreign document from",
                   note or "the declaration names no construction the gate can make")
        check.note("the foreign leg was not constructed: " + (note or "no reason given"))
        return check
    load = foreign.get("load") or {}
    if not load.get("ok"):
        check.fail(engine, "measurement_table",
                   "the package to load with the constructed table in place",
                   "the foreign probe could not load the package: "
                   + str(load.get("error") or "")[:300])
        return check
    where, document = _table_for(foreign, table)
    rows = _rows_of(document)
    if not rows:
        # A statement about the gate, not about the engine: it could not find rows it can
        # enumerate, and that is a different sentence from "the package serves no table".
        # Printing the second when the first is true is how a correct cut gets sent back.
        check.fail(engine, "measurement_table.path",
                   f"a table of rows at the declared path {table.get('path')!r} in the "
                   f"constructed package",
                   f"the gate could not enumerate rows at "
                   f"{where or 'the declared path'}: it looks for a list of rows, or an "
                   f"object keyed by record id whose values are rows, and found neither. "
                   f"The document's top-level keys are "
                   f"{sorted(document)[:8] if isinstance(document, dict) else 'none'} "
                   f"({construction_clause})")
        check.note("the gate could not enumerate rows at the declared path: this is a "
                   "limit of the enumeration, not a finding about the package")
        return check
    # The declaration says where the machine is recorded; a check that reads the top level
    # instead fails an engine for its layout rather than its content, and the pointer becomes
    # decoration. So the declared pointer is used when there is one, and the note says which
    # of the two was used, so a reader can see whether the pointer decided anything.
    _decl = manifest(ev).get("measurement_table") or {}
    _pointer = str((_decl.get("build_pointer") or "")).strip()
    table_identity, table_where = _machine_of(document, _pointer)
    check.note(
        f"the local identity was read at the declared build_pointer {_pointer!r}"
        if _pointer else
        "the document declares no build_pointer, so the local identity was read at the top "
        "level and the gate guessed where it lives")
    local = str((ev.get("load") or {}).get("declared_identity") or "").strip()
    if not local:
        _, host_where, local, _ = _measurement_table(ev)
    if not local:
        check.fail(engine, "host_identity",
                   "the engine to name the machine rendering it, so a foreign row can "
                   "be told from a row this machine measured",
                   f"{_no_machine_reason(host_where)}, so which foreign rows should have "
                   f"been withheld cannot be decided")
        return check
    answer = capabilities_for_costs(foreign)
    # The constructed package is the tree a citation in its answer points into: the ref
    # names a record in THAT package, so it is resolved against that root and no other.
    _foreign_load = _d(foreign.get("load"))
    foreign_roots = [_foreign_load.get("root") or "",
                     os.path.join(_foreign_load.get("root") or "",
                                  _foreign_load.get("package") or "")]
    foreign_roots = [root for root in foreign_roots if root and os.path.isdir(root)]
    foreign_state = _d(foreign.get("state")).get("dir")
    foreign_declared = _d(answer).get("state")
    published = {}
    for row in answer.get("costs") or []:
        if isinstance(row, dict):
            key = (str(row.get("format") or ""), str(row.get("intent") or ""))
            published[key] = row
    # The answer side is reconciled first, and on purpose: it is the one finding that
    # says what actually broke rather than how the rows were counted, and the row
    # accounting is printed in a note whether or not any row finding survives the cap.
    verified_keys_now = {(_format_of(r), str(r.get("intent") or ""))
                         for _k, _i, r in rows if r.get("status") == "verified"}
    published_without_a_row = [(k, v) for k, v in published.items()
                               if v.get("cost") is not None
                               and k not in verified_keys_now]
    if published_without_a_row:
        named = ", ".join(f"{k[0] or 'no format'}/{k[1] or 'no intent'}"
                          for k, _v in published_without_a_row[:8])
        more = ("" if len(published_without_a_row) <= 8
                else f", and {len(published_without_a_row) - 8} more")
        check.fail(engine, "costs",
                   "a published cost with a verified row behind it",
                   f"the answer publishes {len(published_without_a_row)} cost(s) and no "
                   f"verified row in the table accounts for any of them ({named}{more}), "
                   f"so those costs were published by nothing this check can see "
                   f"({construction_clause})")
    # The verdict is c26's claim: an engine publishes no cost for a table it did not
    # measure. That is answerable from the answer alone. The rows below enrich the report;
    # a table whose entries carry none of the fields this leg joins on cannot answer it,
    # and letting the count decide would report a limit as an outcome - red for a shape an
    # engine is entitled to serve, or a skip that says the same green for an unknown
    # behaviour as for a right one. So the count explains the verdict and never becomes it.
    joinable = [row for _k, _i, row in rows
                if (_format_of(row) or str(row.get("intent") or "").strip()
                    or row.get("status"))]
    if not joinable:
        published_costs = [key for key, row in published.items()
                           if row.get("cost") is not None]
        check.note(f"the enumeration reached {len(rows)} entr{'y' if len(rows) == 1 else 'ies'} "
                   f"at {where or 'the declared path'} carrying none of the fields this leg "
                   f"joins a row to an answer on (a format, an intent, a status); the "
                   f"document's top-level keys are "
                   f"{sorted(document)[:8] if isinstance(document, dict) else 'none'}; the "
                   f"verdict rests on the answer alone, and the join is not what it rests on")
        check.note(f"the foreign leg was {construction_clause}; the document it produced "
                   f"reports build {table_identity or 'no identity'} at "
                   f"{where or 'no table'} ({table_where or 'no build field'}), and this "
                   f"machine's identity is {local}")
        # The answer-side reconciliation above already fails a published cost with no
        # verified row behind it, and with no joinable row here that is every cost. So this
        # branch only speaks when that one did not, rather than saying the same thing twice.
        if published_costs and not published_without_a_row:
            named = ", ".join(f"{key[0] or 'no format'}/{key[1] or 'no intent'}"
                              for key in published_costs[:8])
            more = ("" if len(published_costs) <= 8
                    else f", and {len(published_costs) - 8} more")
            check.fail(engine, "costs",
                       "a published cost with a verified row behind it",
                       f"the answer publishes {len(published_costs)} cost(s) and the table "
                       f"this leg constructed accounts for none of them: none of its "
                       f"{len(rows)} entries carries a format, an intent or a status, so no "
                       f"row can be verified here and no published cost can be attributed "
                       f"to one ({named}{more}) ({construction_clause})")
        return check
    measured_here = measured_elsewhere = 0
    unverified = unreadable = 0
    unreadable_first = None
    unattributed = {"no stamp at all": 0, "a key shared with a verified row": 0}
    # A published cost belongs to the row that measured it, and rows are keyed by
    # (format, intent). Two muxers can share one extension: one verified, one not. Keyed
    # only on the pair, the unverified row reads as published by the other row's
    # measurement, and c26 attributed one row's evidence to another. On formats r50 that
    # was four findings - asf/audio and asf/video against a written_unreadable neighbour,
    # mxf/audio against mxf_opatom/audio, bin/audio against argo_asf/audio - and the
    # document was right in all four. Counting them as unattributable was the same defect
    # as the other six found tonight: the test was coarser than the claim, because the
    # document names the producer in cost.sample_ref and this check did not read it.
    # So the shared key is computed once, and a row that shares it is judged on the
    # citation the published cost makes rather than on the key.
    verified_keys = {( _format_of(r), str(r.get("intent") or ""))
                     for _k, _i, r in rows if r.get("status") == "verified"}
    for _key, _index, row in rows:
        key = (_format_of(row), str(row.get("intent") or ""))
        state, stamp = _stamp_state(row)
        answered = published.get(key)
        carries_a_cost = bool(answered and answered.get("cost") is not None)
        if row.get("status") != "verified":
            if key in verified_keys:
                # The published cost for this key belongs to one of the rows that share
                # it, and the key cannot say which. The document can: cost.sample_ref
                # names the record the number came from. So the row is judged on that
                # citation - resolved, dated against the cost, and required to carry a
                # number the published value is derived from - and the engine supplies
                # the pointer while this leg supplies the verification, so the engine
                # does not mark its own homework.
                unattributed["a key shared with a verified row"] += 1
                label = f"{key[0]}/{key[1]}"
                if not carries_a_cost:
                    check.note(f"{label}: status {row.get('status')!r}, and it shares its "
                               f"(format, intent) key with a verified row; the answer "
                               f"publishes no cost for the key, so nothing here is "
                               f"attributed to this row ({construction_clause})")
                    continue
                envelope = _d((answered or {}).get("cost"))
                ref = str(envelope.get("sample_ref") or "").strip()
                if not ref:
                    check.fail(engine, label,
                               "a cost that names the row which produced it "
                               "(cost.sample_ref)",
                               f"this row's status is {row.get('status')!r} and it shares "
                               f"its (format, intent) key with a verified row, so the key "
                               f"cannot say whose measurement the published cost is, and "
                               f"the cost carries no sample_ref to say it either "
                               f"({construction_clause})")
                    continue
                outcome = provenance.resolve(ref, foreign_roots, foreign_state,
                                             foreign_declared)
                if not outcome.get("ok"):
                    check.fail(engine, label,
                               f"a cost.sample_ref that resolves ({ref})",
                               f"it does not: {outcome.get('why')} "
                               f"({construction_clause})")
                    continue
                entry = _d(outcome.get("record"))
                recorded = _first_date(entry)
                published_at = str(envelope.get("measured_at") or "").strip()
                value = envelope.get("value")
                number_sets = _number_sets(entry)
                problems = []
                if recorded and published_at and str(recorded)[:10] != published_at[:10]:
                    problems.append(f"the cost is dated {published_at} and the record it "
                                    f"cites is recorded {recorded}")
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    if not _derived_from(number_sets, float(value)):
                        problems.append(f"the published value {value!r} is neither one of "
                                        f"the number(s) the cited record carries nor the "
                                        f"median of a set it carries "
                                        f"({len(number_sets[0])} single number(s), "
                                        f"{len(number_sets[1])} set(s))")
                entry_status = str(entry.get("status") or "").strip().lower()
                entry_stamp = str(entry.get("measured_on") or "").strip()
                if entry_status and entry_status not in VERIFIED_STATUS:
                    problems.append(f"the record's own status is {entry_status!r}")
                if entry_stamp and entry_stamp != local:
                    problems.append(f"the record is stamped {entry_stamp}, not this "
                                    f"machine ({local})")
                if problems:
                    check.fail(engine, label,
                               "a cost whose citation is a measurement this machine made",
                               "; ".join(problems)
                               + f" (citation {ref}, {construction_clause})")
                    continue
                # the row stays visible: it is the evidence that the key was too coarse
                check.note(f"{label}: status {row.get('status')!r}, sharing its key with a "
                           f"verified row; the published cost cites {ref}, which resolves "
                           f"to {outcome.get('path') or ref}"
                           + (f" and is stamped {entry_stamp}" if entry_stamp else "")
                           + ", and carries the number the answer publishes; the row is "
                           f"attributable to the verified measurement")
                if not entry_status and not entry_stamp:
                    check.note(f"{label}: the cited record carries neither a status nor a "
                               f"measured_on, so nothing in its shape can stamp it as this "
                               f"machine's; the citation is judged on its date and on the "
                               f"number it carries, and a record with no place for a stamp "
                               f"is not failed for the field it has no place for")
                continue
            if not key[0] and not key[1] and not row.get("status"):
                # unverified and unreadable: no field the leg joins on, so nothing about
                # the row can be judged. This bucket names the defect an engine can act
                # on - carry a format and an intent - rather than the symptom.
                # Counted here and reported once, after the loop. Thirty rows with
                # nothing to tell them apart used to produce thirty identical findings,
                # which say one thing between them, and the check's twelfth finding is
                # its whole budget: the answer-side reconciliation below would have been
                # suppressed by the repetition of a fact already stated.
                unreadable += 1
                if unreadable_first is None:
                    unreadable_first = _index
                continue
            unverified += 1
            if carries_a_cost:
                check.fail(engine, f"{key[0]}/{key[1]}",
                           "no cost for a row with no verified measurement",
                           f"published with a cost from a table row whose status is "
                           f"{row.get('status')!r} (constructed from the engine's own "
                           f"{construction})")
            continue
        if stamp and stamp == local:
            measured_here += 1
            if not carries_a_cost:
                check.fail(engine, f"{key[0]}/{key[1]}",
                           "a cost for a row this machine measured",
                           f"the table row is stamped with this machine's identity "
                           f"({local}) and the answer publishes it as "
                           f"{answered.get('cost_state') if answered else 'absent'}"
                           f" ({construction_clause})")
            continue
        if stamp:
            measured_elsewhere += 1
            if carries_a_cost:
                check.fail(engine, f"{key[0]}/{key[1]}",
                           "no cost for a row measured on another machine",
                           f"the table row is stamped {stamp} and the answer publishes "
                           f"a cost for it (constructed from the engine's own "
                           f"{construction})")
            continue
        # A verified row this leg cannot attribute to any machine is a finding in its
        # own right, and it used to be neither of the two questions above: an empty
        # string read as falsy, so the row fell into "measured elsewhere" and the only
        # thing that branch could report was a published cost it should not have. A row
        # nobody can attribute and a row another machine measured are two different
        # statements, and the check reported on neither. The two sub-cases are also
        # different statements, so the text says which one it is.
        if state == "empty":
            unattributed["no stamp at all"] += 1
            check.fail(engine, f"{key[0]}/{key[1]}",
                       "a verified row the leg can attribute to a machine",
                       f"the row is verified and its machine stamp is an empty string "
                       f"rather than a name, so no reader and no check can tell whether "
                       f"this machine measured it; the engine declined to say rather "
                       f"than saying nothing (constructed from the engine's own "
                       f"{construction})")
            continue
        unattributed["no stamp at all"] += 1
        check.fail(engine, f"{key[0]}/{key[1]}",
                   "a verified row the leg can attribute to a machine",
                   f"the row is verified and carries no machine stamp at all - the "
                   f"field is absent, so the engine said nothing rather than declining "
                   f"to say - and no reader and no check can tell whether this machine "
                   f"measured it ({construction_clause})")
    check.note(f"the foreign leg was {construction_clause}; the document it produced "
               f"reports build "
               f"{table_identity or 'no identity'} at {where or 'no table'} "
               f"({table_where or 'no build field'}), and this machine's identity is "
               f"{local}")
    # the answer side, reconciled separately: a published cost must have a verified row
    # behind it. That is a different question from whether the leg reached every row.
    if unreadable:
        check.fail(engine, "measurement_table.rows",
                   "a row carrying the fields this check joins on",
                   f"{unreadable} row(s) in the constructed table carry no format, no "
                   f"intent and no status - the fields this leg joins a row to an answer "
                   f"on - so none of them can be judged and none of them can stand as a "
                   f"verified row either (the first is row {unreadable_first}; "
                   f"{construction_clause})")
    if check.suppressed:
        # a budget that drops findings silently reads as a shorter list rather than a
        # truncated one, so the truncation is stated in a note: a note is not a finding
        # and the cap cannot take it away
        check.note(f"the finding list is truncated: {len(check.findings)} finding(s) are "
                   f"printed and {check.suppressed} more were suppressed by this check's "
                   f"{check.limit}-finding budget; the accounting below covers every row "
                   f"whether or not every finding survived")
    judged = measured_here + measured_elsewhere
    accounted = (judged + unverified + unreadable + unattributed["no stamp at all"]
                 + unattributed["a key shared with a verified row"])
    if rows and accounted != len(rows):
        # The vacuity this check was missing: a construction that reaches a table with
        # rows and judges none of them used to pass, because every row landed in the
        # unverified bucket, matched nothing and raised nothing. The leg can tell "every
        # row agrees" from "no row was asked", and until this guard it did not.
        #
        # Its trigger is narrower than "a safety net", and the narrowness is worth
        # knowing: it fires only for an engine that publishes rows carrying no stamp and
        # none of the join fields. A mutation of the reference fixture can never reach
        # it, because the engine re-stamps the row it publishes, so the row is always
        # attributable and always judged. That is why the fixture for this guard has to
        # be built by hand rather than written through the engine under test.
        check.fail(engine, str(table.get("path") or "measurement_table.path"),
                   "a constructed table whose rows this check can judge",
                   f"the construction reached a table with {len(rows)} row(s) and this "
                   f"check accounts for {accounted} of them ({judged} judged on their "
                   f"own measurement, {unverified} unverified and publishing no cost, "
                   f"{unreadable} unreadable (no field the leg joins on), "
                   f"{unattributed['no stamp at all']} verified with no machine stamp, "
                   f"{unattributed['a key shared with a verified row']} sharing a key "
                   f"with a verified row), and {len(published_without_a_row)} published "
                   f"cost(s) with no verified row behind them. A row that lands in no "
                   f"bucket is a table this "
                   f"check never reached; a row that lands in two means the buckets "
                   f"overlap and nothing downstream can be trusted. Either way a table "
                   f"this check cannot account for is not a table it has cleared "
                   f"({construction_clause})")
    check.note(f"{len(rows)} row(s), and these must sum to it: {judged} judged on their "
               f"own measurement ({measured_here} here, {measured_elsewhere} on the "
               f"machine the document names), {unverified} unverified and publishing no "
               f"cost, {unreadable} unreadable (no field the leg joins on), "
               f"{unattributed['no stamp at all']} verified with no machine stamp, "
               f"{unattributed['a key shared with a verified row']} sharing a key with a "
               f"verified row and judged on the citation its cost makes rather than on "
               f"the key")
    # One account of the table, not two. A second summary of the same rows is a
    # liability the moment someone changes one and not the other: the note above closes
    # because its five buckets partition the rows, and a shorter summary beside it that
    # omits a bucket reads as a complete statement while leaving rows unaccounted for.
    published_costs = sum(1 for r in published.values() if r.get("cost") is not None)
    if published_without_a_row:
        check.note(f"the answer publishes {published_costs} cost(s); "
                   f"{len(published_without_a_row)} of them have no verified row behind "
                   f"them, which the finding above names")
    else:
        check.note(f"the answer publishes {published_costs} cost(s) and every one of "
                   f"them has a verified row behind it - a positive statement about this "
                   f"answer, and not the same statement as the row accounting above being "
                   f"complete")
    return check


# -- 27 --------------------------------------------------------------------
def swallow_handlers(ev, ctx, check: Check) -> Check:
    """Handlers that return or pass on a caught error, counted by the pinned tool.

    The count is not implemented here, and that is the decision rather than an
    omission: a second implementation of another agent's sweep would disagree with
    theirs over a token and cost a round to reconcile, and two counts of the same
    surface are worse than one count and a named gap. The gate calls their tool by
    digest once the digest is pinned in conformance/baselines/, and until then this
    row says so by name on every run. A row that is absent and a row that counted
    zero look the same in a report that leaves it out, which is why it is here.
    """
    check.skip("the handler sweep tool is not wired into this gate: no digest is "
               "pinned in conformance/baselines/, so the count of handlers that "
               "return or pass on a caught error was not made here. It is reported "
               "rather than omitted, because a count nobody made and a count of zero "
               "look the same in a report that leaves the row out")
    return check


ALL = [
    ("c01_calls_exist", "the three calls exist and answer", calls_exist),
    ("c02_required_fields", "required field names are present", required_fields),
    ("c03_numbers_enveloped", "every number is an envelope", numbers_enveloped),
    ("c04_not_applicable", "a field that does not apply is null and explained",
     not_applicable),
    ("c05_manifest_from_code", "the manifest is generated from code",
     manifest_from_code),
    ("c06_cost_arithmetic", "cost envelopes obey the arithmetic", cost_arithmetic),
    ("c07_declared_flags", "streaming, translates and cancellation are declared",
     declared_flags),
    ("c08_state_isolation", "state lives in the given store, not beside the code",
     state_isolation),
    ("c09_run_result", "the run result is well formed and its verification is real",
     run_result),
    ("c10_schema_exemption", "a nested schema is exempt only through the registry",
     schema_exemption),
    ("c11_routing", "the dispatcher routes on capability and usable cost", routing),
    ("c12_sample_provenance", "every measured number names an artefact that resolves",
     sample_provenance),
    ("c13_state_location", "with no state location the engine refuses", state_location),
    ("c14_job_inputs", "the harness sends the declared input list and a mapping is "
                       "refused by name", job_inputs),
    ("c15_cost_sample_count", "a measured cost carries the engine's declared "
                              "min_samples", cost_sample_count),
    ("c16_output_slots", "one primary per slot, declared kinds, files inside the "
                         "job's outputs_dir", output_slots),
    ("c17_output_file_kind", "a file output's kind is a kind the contract renders",
     output_file_kind),
    ("c18_name_identifier", "name is an identifier, not a label the app renders", name_identifier),
    ("c19_live_volatile", "live_volatile declares what live may change, both ways", live_volatile),
    ("c20_free_text", "only the closed list may carry free text", free_text),
    ("c21_build_identity", "build names the tree it was packed from", build_identity),
    ("c22_measurement_dates", "a measured envelope is dated the day its artefact "
                              "records", measurement_dates),
    ("c23_refresh_window", "the window refresh_after declares is the window the "
                           "engine's own envelopes carry", refresh_window),
    ("c24_not_applicable_path", "an entry's field is null in every row its own "
                                "path names", not_applicable_path),
    ("c25_published_build", "a cost row published as current belongs to the machine "
                            "rendering the document", published_build),
    ("c26_foreign_table", "an engine publishes no cost for a table it did not "
                          "measure", foreign_table),
    ("c27_swallow_handlers", "handlers that return or pass on a caught error, counted "
                             "by the pinned tool", swallow_handlers),
    ("c28_contract_text", "the contract a package ships is identified by its own digest, "
                          "and the fleet is compared", contract_text),
    ("c29_unit_grammar", "a published unit parses into a rate, or the row may not be usable "
                         "or current", unit_grammar),
    ("c30_free_text_copy", "a package's copy of the closed list is the gate's list",
     free_text_copy),
    ("c31_shipped_manifest", "the manifest an engine answers is the manifest it ships",
     shipped_manifest_matches),
]

# Reported on every run and never counted in the verdict, until the contract
# paragraph that states the rule lands; then this set empties in the same change.
# c30 was here, and came out when the reviewer showed that a FAIL from it left the verdict
# at PASS: a check whose name promises contract agreement and whose failure cannot move a cut
# is worse than no check, because the report shows a FAIL the verdict has already forgiven.
# The flip is wired by removing the entry - c30 is hard from this cut. The four in-repo copies
# are still at list 1.1, so every package reds it until its builder ships the 1.3 copy; that is
# the condition going live rather than a surprise, and RELEASE-CONDITIONS.md says so.
ADVISORY = {"c23_refresh_window", "c27_swallow_handlers"}
