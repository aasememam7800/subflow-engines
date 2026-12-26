"""Choosing which engine, and which options, and keeping the reason.

Routing happens on two things and never on a third: what an engine declares it
can do, and what it has measured. A cost the engine marks unknown or expired is
not a number and is not compared; the candidate is still eligible, and the
record says it was chosen on capability with its cost unknown, because a user
who is told "we could not tell" is better served than one who is told a number
that stopped being true.

Every decision keeps its alternatives and the reason each one lost, so the app
can show a person why this voice, this region, this format, this engine — and
so a reviewer can see that the cheap option was rejected because it misses text,
not because it was cheap.

The engines' surfaces are disjoint by design (one dubs, one reads, one
transforms), so most requests have exactly one candidate. The router still runs
the whole comparison, and says so, rather than special-casing "the only engine".
"""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from typing import Iterable, Sequence

from . import choices as choices_module
from . import errors
from .brand import Brand
from .errors import EngineLinkError
from .loader import EngineHandle
from .model import (Alternative, Capability, Cost, Decision, Plan, Quantity,
                    now_utc)

# Subtitle extensions, so an intent can be read from a target when the app did
# not state one. This is the contract's own list of subtitle formats, not one
# engine's.
SUBTITLE_FORMATS = {
    "srt", "ass", "ssa", "vtt", "webvtt", "ttml", "dfxp", "sub", "sbv", "lrc",
    "scc", "mcc", "jacosub", "microdvd",
}


@dataclass
class Request:
    """One thing a person asked for, before anything is chosen."""

    operation: str
    inputs: dict[str, str]
    options: dict = field(default_factory=dict)
    output_base: str | None = None
    quantity: Quantity | None = None
    engine: str | None = None
    job_id: str | None = None

    def input_kind(self) -> str:
        return next(iter(self.inputs), "")

    def input_path(self) -> str:
        return next(iter(self.inputs.values()), "")


class RouteRefused(EngineLinkError):
    """No engine can do this job, and every engine's reason is kept."""

    code = errors.NO_ENGINE

    def __init__(self, sentence: str, reasons: list[Alternative], detail: str = ""):
        super().__init__(detail or sentence, errors.NO_ENGINE)
        self.sentence = sentence
        self.reasons = reasons


@dataclass
class _Candidate:
    handle: EngineHandle
    capability: Capability
    inputs: dict
    options: dict
    decisions: list[Decision]
    alternatives: list[Alternative]
    cost: Cost | None
    estimate_ms: float | None
    cost_reason: str
    notes: list[str]
    quantity: Quantity


def route(handles: Sequence[EngineHandle], request: Request, brand: Brand) -> Plan:
    """The engine and the options for one request, with every reason kept."""

    if not request.operation:
        raise RouteRefused(brand.say("route.refused", reason="no operation was named"), [])
    candidates: list[_Candidate] = []
    rejected: list[Alternative] = []
    declared_elsewhere = 0

    for handle in handles:
        if handle.info.operation(request.operation) is not None:
            declared_elsewhere += 1
        try:
            capability = handle.capability(live=False)
        except EngineLinkError as exc:
            rejected.append(Alternative(
                handle.engine_id, None, None,
                brand.say("route.refused.engine_down", id=handle.engine_id,
                          reason=exc.detail), False))
            continue
        ok, reason = eligibility(handle, capability, request, brand)
        if not ok:
            rejected.append(Alternative(handle.engine_id, None, None, reason, False))
            continue
        try:
            # The kinds the manifest accepts, resolved once and used for both the
            # job and the cost match. A collision is refused rather than resolved
            # by dropping one: a caller who hands the layer two inputs must never
            # get a job that ran with one of them.
            inputs = _resolved_inputs(handle, request)
            options, decisions, option_alternatives, notes = decide_options(
                handle, capability, request, brand)
        except EngineLinkError as exc:
            rejected.append(Alternative(handle.engine_id, None, None, exc.detail, False))
            continue
        resolved_kind = next(iter(inputs), None)

        cost, cost_reason = match_cost(capability, request.operation, options,
                                       resolved_kind)
        estimate = cost.estimate_ms(request.quantity or Quantity()) if cost else None
        candidates.append(_Candidate(handle, capability, inputs, options, decisions,
                                     option_alternatives, cost, estimate, cost_reason,
                                     notes, request.quantity or Quantity()))

    if not candidates:
        reasons = rejected or [Alternative(None, None, None, brand.say(
            "route.refused.no_engine", operation=request.operation,
            kind=request.input_kind()), False)]
        raise RouteRefused(
            brand.say("route.refused", reason="; ".join(a.reason for a in reasons)),
            reasons, detail=f"no engine for {request.operation} "
                            f"on {request.input_kind()} input")

    chosen, why = _choose(candidates, request, brand)
    alternatives = [Alternative(c.handle.engine_id, None, None, a, False)
                    for c, a in why["others"]]
    alternatives.extend(rejected)
    return Plan(
        engine_id=chosen.handle.engine_id,
        engine_kind=chosen.handle.kind,
        operation=request.operation,
        inputs=dict(chosen.inputs),
        options=chosen.options,
        output_base=request.output_base,
        reason=why["reason"],
        decisions=chosen.decisions,
        alternatives=alternatives + chosen.alternatives,
        cost=chosen.cost,
        estimate_ms=chosen.estimate_ms,
        cost_reason=(choices_module.cost_text(brand, chosen.cost) if chosen.cost
                     else brand.say("cost.unknown.none")),
        cost_note=_engine_cost_note(capability, chosen.cost),
        job_id=request.job_id or _job_id(),
        notes=chosen.notes,
    )


# ---------------------------------------------------------------------------
# eligibility
# ---------------------------------------------------------------------------

def _resolved_inputs(handle: EngineHandle, request: Request) -> dict:
    """The job's inputs, with each kind resolved to one the manifest accepts.

    Eligibility resolves a kind by extension when the caller named one the
    manifest does not; the job has to carry the same kind, or the layer hands an
    engine a job its own manifest says it cannot read. Two inputs that resolve to
    one kind are refused by name: the contract has no way to name two inputs of
    one kind, and dropping one would run the job with half the caller's input.
    """

    inputs: dict = {}
    for kind, path in request.inputs.items():
        resolved = resolve_kind(handle.info, handle.info.operation(
            request.operation), kind, path) or kind
        if resolved in inputs:
            raise EngineLinkError(
                f"two inputs resolve to the same kind {resolved!r} "
                f"({errors.shown_path(inputs[resolved])} and "
                f"{errors.shown_path(path)}); the contract has no way to name two "
                f"inputs of one kind, so this job is refused rather than "
                f"run with one of them", errors.INPUTS_COLLIDE)
        inputs[resolved] = path
    return inputs


def eligibility(handle: EngineHandle, capability: Capability, request: Request,
                brand: Brand) -> tuple[bool, str]:
    """Whether this engine can do this job at all, and why not when it cannot."""

    info = handle.info
    operation = info.operation(request.operation)
    if operation is None:
        return False, brand.say("route.rejected.cannot",
                                reason=f"it does not declare {request.operation}")
    state = capability.operation(request.operation)
    if state is None:
        return False, brand.say("route.refused.unavailable", id=handle.engine_id,
                                operation=request.operation,
                                reason="its capability answer does not list the operation")
    if not state.available:
        return False, brand.say("route.refused.unavailable", id=handle.engine_id,
                                operation=request.operation,
                                reason=state.reason or "no reason was given")
    for kind, path in request.inputs.items():
        resolved = resolve_kind(info, operation, kind, path)
        if resolved is None:
            return False, brand.say("route.rejected.cannot",
                                    reason=f"it accepts no {kind} input")
        accepted = info.accepts_kind(resolved)
        extension = _extension(path)
        if accepted and accepted.formats and extension and extension not in accepted.formats:
            return False, brand.say("route.refused.input_format", id=handle.engine_id,
                                    format=extension, operation=request.operation)
    for tag in _requested_languages(request):
        if not _covers_language(handle, capability, tag):
            return False, brand.say("route.refused.language", id=handle.engine_id,
                                    language=tag, operation=request.operation)
    provider = request.options.get("provider")
    if provider:
        known = {str(row.get("id")) for row in info.providers or []}
        if known and provider not in known:
            return False, brand.say("route.rejected.cannot",
                                    reason=f"it has no provider {provider!r}")
    target = request.options.get("target_format") or request.options.get("format")
    if target and request.operation == "convert":
        produced = set()
        for row in info.produces:
            produced.update(row.formats)
        if produced and target not in produced:
            return False, brand.say("route.refused.input_format", id=handle.engine_id,
                                    format=target, operation=request.operation)
    return True, ""


def resolve_kind(info, operation, kind: str, path: str) -> str | None:
    """The input kind this engine reads for this input, or None.

    A caller may name a kind the engine does not use (the app's own word, or a
    plain `file`); the extension decides then, against the kinds the operation
    actually accepts.
    """

    accepted = operation.accepts or [row.kind for row in info.accepts]
    if kind in accepted and info.accepts_kind(kind) is not None:
        return kind
    extension = _extension(path)
    if not extension:
        return None
    for row in info.accepts:
        if row.kind not in accepted:
            # An operation accepts some kinds and not others; a kind it does not
            # take is not a kind this engine may be routed for it.
            continue
        if extension in row.formats:
            return row.kind
    return None


def _covers_language(handle: EngineHandle, capability: Capability, tag: str) -> bool:
    for row in capability.languages or []:
        if row.tag == tag:
            return True
    for row in handle.info.languages or []:
        if row.tag == tag:
            return True
    for accepted in handle.info.accepts:
        if accepted.text_languages and tag in accepted.text_languages:
            return True
    return False


def _requested_languages(request: Request) -> list[str]:
    tags = []
    for row in request.options.get("languages") or []:
        if isinstance(row, dict) and row.get("tag"):
            tags.append(str(row["tag"]))
        elif isinstance(row, str):
            tags.append(row)
    if request.options.get("lang"):
        tags.append(str(request.options["lang"]))
    return tags


# ---------------------------------------------------------------------------
# options
# ---------------------------------------------------------------------------

def decide_options(handle: EngineHandle, capability: Capability, request: Request,
                   brand: Brand) -> tuple[dict, list[Decision], list[Alternative], list[str]]:
    """Fill the options the request left open, by measurement where there is one."""

    info = handle.info
    operation = info.operation(request.operation)
    options = dict(request.options or {})
    decisions: list[Decision] = []
    alternatives: list[Alternative] = []
    notes: list[str] = []

    # -- the output format ------------------------------------------------
    if request.operation == "convert":
        if not options.get("target_format") and not options.get("target_path"):
            raise EngineLinkError("a convert job needs a target format",
                                  errors.ENGINE_INELIGIBLE)
        if options.get("target_format"):
            decisions.append(Decision("target_format", options["target_format"],
                                      brand.say("option.reason.asked")))
        if not options.get("intent") and options.get("target_format"):
            extension = str(options["target_format"]).lower()
            options["intent"] = "subtitle" if extension in SUBTITLE_FORMATS else None
            notes.append("the intent is left to the engine when the target does not "
                         "settle it")
            decisions.append(Decision("intent", options.get("intent") or "engine",
                                      brand.say("option.intent.engine")))
    elif operation.produces:
        main_kind = operation.produces[0]
        formats = info.formats_for(main_kind)
        if options.get("format"):
            # A value the app supplied is checked, not passed through: an
            # engine that produces only mp3 must not be handed "flac".
            asked = str(options["format"]).lower()
            if formats and asked not in [str(fmt).lower() for fmt in formats]:
                raise EngineLinkError(
                    brand.say("route.refused",
                              reason=f"this engine produces {', '.join(formats)} for "
                                     f"{main_kind}, not {asked}"),
                    errors.ENGINE_INELIGIBLE)
            options["format"] = asked
            decisions.append(Decision("format", asked, brand.say("option.reason.asked")))
        if len(formats) > 1 and not options.get("format"):
            chosen, decision = _choose_format(capability, request.operation, formats, brand)
            options["format"] = chosen
            decisions.append(decision)
            for other in formats:
                if other == chosen:
                    continue
                cost = capability.cost_for(request.operation, other)
                alternatives.append(Alternative(
                    handle.engine_id, "format", other,
                    brand.say("option.reason.unmeasured") if cost is None or not cost.usable
                    else choices_module.cost_text(brand, cost), True))
        elif len(formats) == 1 and not options.get("format") and main_kind != "text":
            options["format"] = formats[0]

    # -- the frame region -------------------------------------------------
    # A region is a choice about video frames; for a still image or a PDF page
    # it would be a decision about nothing.
    is_video = any(resolve_kind(info, operation, kind, path) == "video"
                   for kind, path in request.inputs.items())
    region_block = capability.raw.get("frame_region") or {}
    declared_regions = [str(row.get("id")) for row in region_block.get("values") or []]
    if options.get("frame_region"):
        # The app's choice, in the engine's own vocabulary, recorded as a
        # decision like every other dimension and checked against what the engine
        # declares.
        if not is_video:
            raise EngineLinkError(
                brand.say("route.refused",
                          reason="a frame region only means something for video"),
                errors.ENGINE_INELIGIBLE)
        if not declared_regions:
            raise EngineLinkError(
                brand.say("route.refused",
                          reason=f"this engine declares no frame regions, so "
                                 f"{options['frame_region']!r} is not a choice it "
                                 f"offers"),
                errors.ENGINE_INELIGIBLE)
        if str(options["frame_region"]) not in declared_regions:
            raise EngineLinkError(
                brand.say("route.refused",
                          reason=f"this engine has no frame region "
                                 f"{options['frame_region']!r}; it offers "
                                 f"{', '.join(declared_regions)}"),
                errors.ENGINE_INELIGIBLE)
        decisions.append(Decision("frame_region", options["frame_region"],
                                  brand.say("option.reason.asked")))
    elif is_video and region_block.get("values") and not options.get("frame_region"):
        default = region_block.get("default")
        options["frame_region"] = default
        decision = Decision("frame_region", default,
                            brand.say("option.reason.default"))
        for row in region_block.get("values") or []:
            option = str(row.get("id"))
            if option == default:
                continue
            envelope = row.get("cost") or {}
            cheaper = _cheaper(envelope, region_block, default)
            caveat = brand.maybe(f"option.frame_region.{option}",
                                 brand.say("option.engine_wording",
                                           text=str(row.get("purpose") or "")))
            reason = (brand.say("option.reason.misses", caveat=caveat) if cheaper
                      else brand.say("option.reason.not_cheaper"))
            alternatives.append(Alternative(handle.engine_id, "frame_region", option,
                                            reason, True))
        decisions.append(decision)

    # -- workers ----------------------------------------------------------
    workers = options.get("workers")
    if workers is not None:
        cores = os.cpu_count() or 1
        if workers not in (1, 2) or int(workers) > cores:
            raise EngineLinkError(
                brand.say("route.refused",
                          reason=f"workers {workers!r} is not a worker count this "
                                 f"machine can run; it is 1 or 2, and it has {cores} "
                                 f"cores"),
                errors.ENGINE_INELIGIBLE)
        options["workers"] = int(workers)
        decisions.append(Decision("workers", int(workers),
                                  brand.say("option.reason.asked")))
    if workers is None and is_video and region_block.get("values"):
        parallel = [c for c in capability.costs
                    if c.operation == request.operation and c.usable
                    and "two workers" in str(c.intent or "").lower()]
        region = str(options.get("frame_region") or "")
        if region:
            parallel = [c for c in parallel if region in str(c.intent or "").lower()] \
                or parallel
        cores = os.cpu_count() or 1
        if parallel and cores >= 2:
            options["workers"] = 2
            decisions.append(Decision(
                "workers", 2,
                brand.say("option.workers.two",
                          cost=choices_module.cost_text(brand, parallel[0]))))
            alternatives.append(Alternative(
                handle.engine_id, "workers", 1,
                brand.say("option.reason.costlier_same_result"), True))
        else:
            options["workers"] = 1
            decisions.append(Decision(
                "workers", 1,
                brand.say("option.workers.one") if not parallel
                else brand.say("option.workers.one_cores")))

    # -- languages and voices ---------------------------------------------
    if request.operation == "dub" or "languages" in (request.options or {}):
        languages = options.get("languages")
        if not languages:
            raise EngineLinkError(
                brand.say("route.refused", reason="no language was asked for"),
                errors.ENGINE_INELIGIBLE)
        resolved = []
        for row in languages:
            row = dict(row) if isinstance(row, dict) else {"tag": str(row)}
            if row.get("voice"):
                decisions.append(Decision(f"voice[{row['tag']}]", row["voice"],
                                          brand.say("option.reason.asked")))
            else:
                # Per-voice quality is not measured, so the layer does not
                # invent a favourite: the engine resolves the voice for the
                # language and the run reports which one it used.
                decisions.append(Decision(
                    f"voice[{row['tag']}]", "",
                    brand.say("option.voice.engine_picks", language=row["tag"])))
            resolved.append(row)
        options["languages"] = resolved

    for tag in _requested_languages(request):
        row = capability.language(tag)
        if row is not None and not row.proven:
            decisions.append(Decision(
                f"language[{tag}]", tag,
                brand.say("option.reason.unproven", language=tag)))

    if request.operation == "read" and "lang" not in options:
        options["lang"] = "auto"
        decisions.append(Decision("lang", "auto",
                                  brand.say("option.reason.default")))
        for cost in capability.costs:
            if cost.operation == request.operation and "language supplied" in str(
                    cost.intent or "").lower() and cost.usable:
                alternatives.append(Alternative(
                    handle.engine_id, "lang", "named",
                    f"{choices_module.cost_text(brand, cost)} when the language is "
                    f"named", True))
                break

    # -- the provider -----------------------------------------------------
    # A provider is a choice only when the engine offers more than one that
    # needs its own key. One engine's `providers` list is its components
    # (a binary, a library), not something a person picks, and naming one as a
    # decision would be a choice nobody made.
    providers = [row for row in (info.providers or []) if "needs_key" in row]
    if options.get("provider"):
        decisions.append(Decision("provider", options["provider"],
                                  brand.say("option.reason.asked")))
    elif len(providers) > 1 or (len(providers) == 1 and providers[0].get("needs_key")):
        free = [row for row in providers if not row.get("needs_key")]
        if free:
            chosen = free[0].get("id")
            options["provider"] = chosen
            decisions.append(Decision("provider", chosen,
                                      brand.say("option.reason.default")))
        else:
            # Every provider needs a key of the user's, and the layer cannot know
            # which one the person has set up. It picks none and leaves the option
            # unset: one decision, saying that, and each provider offered below
            # with the fact attached. Before this, the same block recorded "none
            # is chosen" and then set the first one anyway.
            chosen = None
            decisions.append(Decision(
                "provider", "", brand.say("option.provider.needs_key")))
        for row in providers:
            if row.get("id") == chosen:
                continue
            unmeasured = any(u.kind == "provider" and u.member == row.get("id")
                             for u in capability.unmeasured)
            if row.get("needs_key"):
                reason = brand.say("option.provider.needs_key")
            elif unmeasured:
                reason = brand.say("option.reason.unmeasured")
            else:
                reason = brand.say("option.reason.not_default")
            alternatives.append(Alternative(
                handle.engine_id, "provider", row.get("id"), reason, True))
    return options, decisions, alternatives, notes


def _choose_format(capability: Capability, operation: str, formats: Sequence[str],
                   brand: Brand) -> tuple[str, Decision]:
    current = []
    for fmt in formats:
        cost = capability.cost_for(operation, fmt)
        # A row is comparable only when it is usable AND its number is there. The
        # second condition cannot fail today, because `usable` means the state is
        # current and current needs a finite value - and that is exactly why it is
        # written: `or 0` would sort a missing number as the cheapest option, and a
        # guard that only holds because another guard holds is not a guard.
        if cost is not None and cost.usable and cost.unit.value_ms is not None:
            current.append((cost.unit.value_ms, fmt, cost))
    if current:
        current.sort(key=lambda row: row[0])
        value, fmt, cost = current[0][1], current[0][1], current[0][2]
        return fmt, Decision("format", fmt, brand.say(
            "option.reason.cheapest") + f" ({choices_module.cost_text(brand, cost)})")
    return formats[0], Decision("format", formats[0], brand.say("option.reason.unmeasured"))


def _cheaper(envelope: dict, block: dict, default: str | None) -> bool:
    """Whether this region's measured cost is below the default region's."""

    mine = (envelope or {}).get("value")
    if mine is None:
        return False
    for row in block.get("values") or []:
        if str(row.get("id")) == str(default):
            theirs = (row.get("cost") or {}).get("value")
            if theirs is None:
                return False
            return float(mine) < float(theirs)
    return False


def _default_voice(capability: Capability, tag: str) -> str | None:
    row = capability.language(tag)
    if row is None or not row.voices:
        return None
    return row.voices[0].id


def _other_voices(capability: Capability, tag: str, chosen: str) -> list[str]:
    row = capability.language(tag)
    if row is None:
        return []
    return [voice.id for voice in row.voices or [] if voice.id != chosen]


# ---------------------------------------------------------------------------
# cost and choice
# ---------------------------------------------------------------------------

def _engine_cost_note(capability: Capability, cost) -> str | None:
    """The engine's own words for why this cost is not measured, when it gave any.

    Two places an engine can put them: a `note` on the cost row, or a
    `not_applicable` entry naming the field it could not fill. The row's note wins
    because it is about this row; the `not_applicable` scan takes the first entry
    that names a cost field. Nothing is invented: when the engine said nothing,
    this returns None and the sentence uses the layer's own words instead of
    putting words in the engine's mouth.
    """

    if cost is not None and getattr(cost, "engine_note", None):
        return str(cost.engine_note)
    for field, reason in getattr(capability, "not_applicable", None) or ():
        name = str(field or "").lower()
        if any(word in name for word in ("cost", "tolerance", "samples")):
            return str(reason)
    return None


def match_cost(capability: Capability, operation: str, options: dict,
               input_kind: str | None = None) -> tuple[Cost | None, str]:
    """The measured row that describes this choice, or None with a reason.

    A row is matched on what the engine itself says about it: the operation, the
    format, and the words in its intent that describe the option. No row is
    invented for a combination the engine did not measure, and an unmeasured
    combination stays unknown rather than borrowing a neighbour's number.
    """

    rows = [row for row in capability.costs if row.operation == operation]
    if not rows:
        return None, "none"
    target_format = options.get("target_format") or options.get("format")
    if target_format:
        narrowed = [row for row in rows if row.format == target_format]
        if narrowed:
            rows = narrowed
        elif any(row.format for row in rows) and input_kind is None:
            return None, "none"
    if input_kind:
        # Some engines key their cost rows by the input kind (an image read, a
        # PDF page, a video clip); naming it picks the row that describes this
        # job instead of a neighbour's.
        narrowed = [row for row in rows if row.format == input_kind]
        if narrowed:
            rows = narrowed
    intent = str(options.get("intent") or "")
    if intent:
        narrowed = [row for row in rows if intent in str(row.intent or "").lower()]
        if narrowed:
            rows = narrowed
    region = str(options.get("frame_region") or "")
    if region:
        narrowed = [row for row in rows if region in str(row.intent or "").lower()]
        if narrowed:
            rows = narrowed
    if options.get("workers") == 2:
        narrowed = [row for row in rows if "two workers" in str(row.intent or "").lower()]
        if narrowed:
            rows = narrowed
    if options.get("lang") == "auto":
        narrowed = [row for row in rows if "auto" in str(row.intent or "").lower()]
        if narrowed:
            rows = narrowed
    elif options.get("lang"):
        narrowed = [row for row in rows if "language supplied" in str(row.intent or "").lower()]
        if narrowed:
            rows = narrowed
    usable = [row for row in rows if row.usable]
    if usable:
        chosen = usable[0]
        return chosen, chosen.reason
    if len(rows) == 1:
        # One row is this job's row, whatever it says.
        return rows[0], rows[0].reason
    # Several rows and none of them usable: no single row describes this job. Taking
    # the first would attach one format's reason - and one format's identity - to
    # every format the engine measures, which is the same defect as inventing a row,
    # in the other direction. The answer is unknown with the shape-level reason.
    return None, "none"


def _choose(candidates: list[_Candidate], request: Request,
            brand: Brand) -> tuple[_Candidate, dict]:
    if request.engine:
        for candidate in candidates:
            if candidate.handle.engine_id == request.engine:
                others = [(c, _rejection(brand, c))
                          for c in candidates if c is not candidate]
                return candidate, {"reason": brand.say("route.reason.asked"),
                                   "others": others}
        raise RouteRefused(
            brand.say("route.refused", reason=f"the {request.engine} engine cannot "
                                              f"do this job"), [])

    if len(candidates) == 1:
        only = candidates[0]
        return only, {"reason": brand.say(
            "route.reason.only_engine", operation=request.operation,
            kind=request.input_kind()), "others": []}
    known = [c for c in candidates if c.estimate_ms is not None]
    if known:
        known.sort(key=lambda c: c.estimate_ms)
        chosen = known[0]
        others = [(c, _rejection(brand, c)) for c in candidates if c is not chosen]
        reason = brand.say("route.reason.cheapest",
                           estimate=_estimate_sentence(brand, chosen))
        return chosen, {"reason": reason, "others": others}

    chosen = candidates[0]
    others = [(c, brand.say("route.rejected.no_cost")) for c in candidates
              if c is not chosen]
    reason = brand.say("route.reason.capability")
    return chosen, {"reason": reason, "others": others}


def _rejection(brand: Brand, candidate: _Candidate) -> str:
    """Why a candidate lost, in a sentence that never calls an unknown a number."""

    if candidate.estimate_ms is None:
        return brand.say("route.rejected.no_cost_detail",
                         detail=choices_module.cost_text(brand, candidate.cost))
    return brand.say("route.rejected.costlier",
                     estimate=_estimate_sentence(brand, candidate))


def _estimate_sentence(brand: Brand, candidate: _Candidate) -> str:
    if candidate.cost is None:
        return brand.say("cost.unknown.none")
    sentence, _ = choices_module.estimate_text(brand, candidate.cost, candidate.quantity)
    return sentence or choices_module.cost_text(brand, candidate.cost)


# ---------------------------------------------------------------------------

def _extension(path: str) -> str:
    return os.path.splitext(str(path or ""))[1].lstrip(".").lower()


_COUNTER = {"n": 0}


def _job_id() -> str:
    _COUNTER["n"] += 1
    return f"job-{now_utc().strftime('%H%M%S')}-{_COUNTER['n']}-{secrets.token_hex(3)}"
