"""Every choice that exists, with its real cost written next to it.

The rule this module exists for: nothing that can work is hidden, and nothing
shown as current unless it is. A voice, a language, an automatic detection, a
frame region, a provider, an output format — each one is offered with the
engine's own unit and the state of its measurement, so a person can see that the
cheap option costs less because it does less, and that an option with no
measurement is not a cheaper one, it is an unknown one.

A dimension the engine does not declare is simply absent; a dimension it does
declare is never filtered down to the ones that happen to be measured.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .brand import Brand
from .loader import EngineHandle
from .model import Capability, Cost, Quantity, envelope_value


@dataclass
class Choice:
    """One value a person may pick, with what it costs and what it misses."""

    dimension: str
    value: str
    label: str
    detail: str | None
    available: bool
    reason: str | None
    cost: Cost | None
    cost_state: str
    cost_text: str
    extra: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "dimension": self.dimension, "value": self.value, "label": self.label,
            "detail": self.detail, "available": self.available, "reason": self.reason,
            "cost_state": self.cost_state, "cost": self.cost_text,
            "extra": self.extra,
        }


def cost_text(brand: Brand, cost: Cost | None) -> str:
    """One sentence for a cost: the number and its state, or why it is unknown."""

    if cost is None:
        return brand.say("cost.unknown.none")
    if cost.state == "current":
        if cost.samples is None or cost.low is None or cost.high is None:
            return brand.say("cost.current.short", value=_num(cost.unit.value_ms),
                             unit=cost.unit.human)
        return brand.say("cost.current", value=_num(cost.unit.value_ms),
                         unit=cost.unit.human, samples=cost.samples,
                         low=_num(cost.low), high=_num(cost.high))
    if cost.engine_state == "not_measured_here":
        # The engine said where the numbers came from and it was not here. That is a
        # different fact from a row nothing has measured, and the sentence says which.
        return brand.say("cost.unknown.elsewhere")
    key = {
        "expired": "cost.unknown.expired",
        "undersampled": "cost.unknown.undersampled",
        "engine": "cost.unknown.engine",
        "none": "cost.unknown.none",
    }.get(cost.reason, "cost.unknown")
    if key == "cost.unknown.expired":
        return brand.say(key, date=str(cost.expires_at or "?")[:10])
    if key == "cost.unknown.undersampled":
        return brand.say(key, samples=cost.samples if cost.samples is not None else 0,
                         needed=cost.needed or 0)
    return brand.say(key)


def estimate_text(brand: Brand, cost: Cost | None, quantity: Quantity | None) -> tuple[str | None, str]:
    """The estimate for this request, and why there is none when there is none."""

    if cost is None:
        return None, brand.say("cost.unknown.none")
    if not cost.usable:
        return None, cost_text(brand, cost)
    estimate = cost.estimate_ms(quantity or Quantity())
    if estimate is None:
        return None, brand.say("cost.unknown.not_estimable",
                              per=cost.unit.per or cost.unit.human)
    return brand.say("cost.estimated", value=_num(estimate),
                     basis=cost.estimate_basis(quantity or Quantity())), cost_text(brand, cost)


def choices(handle: EngineHandle, operation: str, request_options: dict | None = None,
            live: bool = False, brand: Brand | None = None) -> list[Choice]:
    """Everything this engine offers for one operation, measured or not."""

    brand = brand or Brand("The app")
    capability = handle.capability(live=live)
    info = handle.info
    request_options = dict(request_options or {})
    out: list[Choice] = []
    out.extend(_format_choices(brand, handle, capability, operation))
    out.extend(_language_choices(brand, handle, capability, operation))
    out.extend(_voice_choices(brand, handle, capability, request_options))
    out.extend(_region_choices(brand, handle, capability))
    out.extend(_provider_choices(brand, handle, capability))
    out.extend(_detection_choices(brand, capability, operation))
    out.extend(_intent_choices(brand, capability, operation))
    return out


# ---------------------------------------------------------------------------

def _format_choices(brand: Brand, handle: EngineHandle, capability: Capability,
                    operation: str) -> list[Choice]:
    rows = handle.info.operation(operation)
    if rows is None or not rows.produces:
        return []
    # The first produced kind is the operation's main product. A format is a
    # choice only when that kind has more than one, or when the engine measures
    # a cost per output format; an engine that always writes the same files has
    # no format to choose and is not offered a fake one.
    kind = rows.produces[0]
    formats = handle.info.formats_for(kind)
    measured_formats = {cost.format for cost in capability.costs if cost.format}
    if len(formats) < 2 and not (set(formats) & measured_formats):
        return []
    out = []
    unmeasured = set(capability.unmeasured_formats(operation))
    for fmt in formats:
        cost = capability.cost_for(operation, fmt)
        state = cost.state if cost else "unknown"
        out.append(Choice(
            dimension="format", value=fmt,
            label=f"{fmt} ({kind})",
            detail=(
                brand.maybe("option.reason.unmeasured", "")
                if fmt in unmeasured or cost is None else
                # A row that exists and is not usable: the engine's own note for
                # this row is the reason, verbatim and attributed to it. Per row,
                # not per engine - one generic sentence would attach one format's
                # reason to all of them.
                brand.say("option.reason.engine_note", reason=cost.engine_note)
                if not cost.usable and cost.engine_note else
                # A row measured on another build is not a row nobody measured, and the
                # engine said so in the row's own state. Same two facts as cost_text.
                brand.say("option.reason.elsewhere")
                if not cost.usable and cost.engine_state == "not_measured_here" else
                brand.say("option.reason.unmeasured")
                if not cost.usable else None),
            available=True,
            reason=None,
            cost=cost,
            cost_state=state,
            cost_text=cost_text(brand, cost),
            extra={"kind": kind}))
    return out


def _language_choices(brand: Brand, handle: EngineHandle, capability: Capability,
                      operation: str) -> list[Choice]:
    out = []
    for row in capability.languages or []:
        # Only this language's own measured rows. Borrowing the operation's cost
        # row when the language has none would show the operation's median as if
        # it were this language's number, which is a fabricated number, not an
        # unknown one.
        cost = row.costs[0] if row.costs else None
        detail = None
        if not row.proven:
            detail = brand.say("option.reason.unproven", language=row.tag)
        elif row.quality is not None and row.quality.state == "current":
            detail = brand.say("option.language.quality", value=_num(row.quality.value),
                               unit=row.quality.unit,
                               samples=row.quality.samples or "?")
        elif row.note:
            detail = row.note
        out.append(Choice(
            dimension="language", value=row.tag,
            label=(row.name or row.tag),
            detail=detail,
            available=True,
            reason=None,
            cost=cost,
            cost_state=cost.state if cost else "unknown",
            cost_text=cost_text(brand, cost),
            extra={"proven": row.proven, "voices": row.voice_count,
                   "needs_key": row.needs_key}))
    return out


def _voice_choices(brand: Brand, handle: EngineHandle, capability: Capability,
                   request_options: dict) -> list[Choice]:
    languages = request_options.get("languages") or []
    tags = [row.get("tag") for row in languages if isinstance(row, dict) and row.get("tag")]
    out = []
    for row in capability.languages or []:
        if tags and row.tag not in tags:
            continue
        for voice in row.voices or []:
            commercial = None
            if isinstance(voice.licence, dict):
                commercial = voice.licence.get("commercial")
            out.append(Choice(
                dimension="voice", value=voice.id,
                label=voice.id,
                detail=(voice.note or None),
                available=True,
                reason=None,
                cost=None,
                cost_state="unknown",
                cost_text="",
                extra={"language": row.tag, "gender": voice.gender,
                       "provider": voice.provider, "needs_key": voice.needs_key,
                       "commercial": commercial,
                       "licence": voice.licence}))
    return out


def _region_choices(brand: Brand, handle: EngineHandle,
                    capability: Capability) -> list[Choice]:
    """Frame regions, when an engine declares them.

    The engine states each region's cost and a default; the app owns the
    sentence that says what the region misses.
    """

    block = capability.raw.get("frame_region") or {}
    values = block.get("values") or []
    if not values:
        return []
    default = block.get("default")
    out = []
    for row in values:
        option = str(row.get("id"))
        envelope = row.get("cost")
        # The region's own envelope or nothing. A region with no measured cost is
        # offered with its cost unknown, never with another row's number.
        cost = None
        if isinstance(envelope, dict):
            cost = Cost(operation=None, format=None, intent=None, codecs={},
                        unit=_unit_from(envelope), basis=envelope.get("basis"),
                        measured_at=envelope.get("measured_at"),
                        expires_at=envelope.get("expires_at"),
                        low=(envelope.get("range") or {}).get("low"),
                        high=(envelope.get("range") or {}).get("high"),
                        samples=None, needed=None,
                        state="current" if envelope.get("value") is not None else "unknown",
                        reason="measured" if envelope.get("value") is not None else "none",
                        engine_state=None, engine_note=None, raw=dict(envelope))
        sentence_key = f"option.frame_region.{option}"
        detail = brand.maybe(sentence_key, brand.say(
            "option.engine_wording", text=str(row.get("purpose") or "")))
        out.append(Choice(
            dimension="frame_region", value=option,
            label=option,
            detail=detail,
            available=True,
            reason=None,
            cost=cost,
            cost_state=cost.state if cost else "unknown",
            cost_text=cost_text(brand, cost),
            extra={"default": option == default}))
    return out


def _provider_choices(brand: Brand, handle: EngineHandle,
                      capability: Capability) -> list[Choice]:
    out = []
    for row in handle.info.providers or []:
        if "needs_key" not in row:
            continue          # a component, not something a person picks
        provider_id = row.get("id")
        if not provider_id:
            continue
        unmeasured = [u for u in capability.unmeasured
                      if u.kind == "provider" and u.member == provider_id]
        # No cost row is keyed by provider, so there is no number to show. The
        # provider is still offered, with its cost unknown and why.
        cost = None
        out.append(Choice(
            dimension="provider", value=str(provider_id),
            label=str(provider_id),
            detail=(unmeasured[0].reason if unmeasured else row.get("note")),
            available=True,
            reason=None,
            cost=cost,
            cost_state="unknown",
            cost_text=(brand.say("option.reason.unmeasured") if unmeasured
                       else cost_text(brand, None)),
            extra={"needs_key": bool(row.get("needs_key")),
                   "unmeasured": bool(unmeasured)}))
    return out


def _detection_choices(brand: Brand, capability: Capability,
                       operation: str) -> list[Choice]:
    """Named language or automatic detection, each with what it costs.

    Only an engine that measures the two separately can offer them separately;
    where it does, both are offered with their own number, and where it does not,
    the dimension is absent rather than invented.
    """

    rows = [cost for cost in capability.costs if cost.operation == operation]
    auto = next((cost for cost in rows if "auto" in str(cost.intent or "").lower()), None)
    named = next((cost for cost in rows
                  if "language supplied" in str(cost.intent or "").lower()), None)
    if auto is None or named is None:
        return []
    return [
        Choice(dimension="detection", value="named",
               label=brand.say("option.language.named", language="the named language"),
               detail=None, available=True, reason=None, cost=named,
               cost_state=named.state, cost_text=cost_text(brand, named),
               extra={"intent": named.intent}),
        Choice(dimension="detection", value="auto",
               label=brand.say("option.language.auto"),
               detail=None, available=True, reason=None, cost=auto,
               cost_state=auto.state, cost_text=cost_text(brand, auto),
               extra={"intent": auto.intent}),
    ]


def _intent_choices(brand: Brand, capability: Capability, operation: str) -> list[Choice]:
    """The measured rows themselves, one choice per row.

    An engine measures what it measures: an automatic detection and a named
    language are different rows with different numbers, and the person sees
    both rather than a default that hides what it costs.
    """

    out = []
    for cost in capability.costs:
        if cost.operation and cost.operation != operation:
            continue
        out.append(Choice(
            dimension="measured_row", value=f"{cost.format or '-'}|{cost.intent or '-'}",
            label=(cost.intent or cost.format or "measured"),
            detail=None,
            available=True,
            reason=None,
            cost=cost,
            cost_state=cost.state,
            cost_text=cost_text(brand, cost),
            extra={"format": cost.format, "intent": cost.intent,
                   "codecs": cost.codecs}))
    return out


def _unit_from(envelope: dict):
    from .model import Unit

    return Unit.parse(envelope.get("unit"), envelope.get("value"))


def _num(value) -> str:
    if value is None:
        return "?"
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else f"{value:.2f}".rstrip("0").rstrip(".")
    return str(value)
