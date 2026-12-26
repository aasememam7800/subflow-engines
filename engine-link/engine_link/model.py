"""The shapes the app works with, built from what the engines answer.

The three engines share field names but not field shapes: `inputs` is a mapping
in one and a list in another, `costs_not_measured` is a list in two and a mapping
in the third, `not_applicable` is a list of `{field, reason}` in two and a
mapping in the third, `state.files` is a list in one and a mapping in two, and
`operations` carry different keys in each capability answer. The app must not
know any of that, so this module turns every answer into one shape and records
what it had to normalise, field by field, in `notes`.

Nothing here guesses: a number the engine did not state is `None` and a reason,
never zero, and a cost the engine marks unknown or expired is unknown whatever
its value field says.
"""

from __future__ import annotations

import datetime as _dt
import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping


# ---------------------------------------------------------------------------
# time
# ---------------------------------------------------------------------------

def now_utc() -> _dt.datetime:
    return _dt.datetime.now(_dt.timezone.utc)


def parse_time(value: Any) -> _dt.datetime | None:
    """A date or a timestamp, as the engines write them, or None.

    Engines write `2027-03-26`, `2026-12-26T04:44:32+00:00` and
    `2026-12-26T06:27:36+0200`; all three mean something and none of them is
    a format the other two use.
    """

    if not value or not isinstance(value, str):
        return None
    text = value.strip().replace("Z", "+00:00")
    try:
        moment = _dt.datetime.fromisoformat(text)
    except ValueError:
        try:
            moment = _dt.datetime.fromisoformat(text[:10])
        except ValueError:
            return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=_dt.timezone.utc)
    return moment


def is_expired(expires_at: Any, at: _dt.datetime | None = None) -> bool:
    moment = parse_time(expires_at)
    if moment is None:
        return False
    return moment <= (at or now_utc())


# ---------------------------------------------------------------------------
# numbers: an envelope, or nothing
# ---------------------------------------------------------------------------

ENVELOPE_BASIS = ("measured", "derived", "policy")


def envelope_value(node: Any) -> Any:
    """The value of a contract envelope, or the node itself when it is bare."""
    if isinstance(node, Mapping) and "value" in node:
        return node.get("value")
    return node


def envelope_dict(node: Any) -> dict:
    return dict(node) if isinstance(node, Mapping) else {}


_UNIT = re.compile(
    r"^(?P<scale>ms|s)\b(?:[\s_]*per[\s_]*(?P<amount>\d+(?:\.\d+)?)?[\s_]*(?P<per>[a-z ]+))?$")


@dataclass(frozen=True)
class Unit:
    """A cost unit, parsed: milliseconds per one unit of work.

    `per` is what the unit counts: `job`, `audio second`, `media second`,
    `image`, `page`, or None when the unit is not a rate the layer can turn
    into an estimate. `per_amount` is the size of the stated unit, so
    "ms per 10 s clip" is 10 seconds of media.
    """

    raw: str
    value_ms: float | None
    per: str | None
    per_amount: float

    @classmethod
    def parse(cls, raw: Any, value: Any) -> "Unit":
        text = str(raw or "").strip()
        number = _number(value)
        lowered = text.lower().replace("_", " ").strip()
        match = _UNIT.match(lowered)
        if not match or number is None:
            return cls(raw=text, value_ms=None, per=None, per_amount=1.0)
        scale = 1.0 if match.group("scale") == "ms" else 1000.0
        amount = float(match.group("amount") or 1.0)
        per = (match.group("per") or "job").strip()
        per = re.sub(r"\s+", " ", per)
        if per in ("second", "seconds", "sec", "s") or per.startswith("s "):
            # "ms per 10 s clip" is milliseconds per ten seconds of media.
            per = "media second"
        return cls(raw=text, value_ms=number * scale, per=per, per_amount=amount)

    @property
    def ms_per_unit(self) -> float | None:
        if self.value_ms is None:
            return None
        return self.value_ms / self.per_amount if self.per_amount else None

    @property
    def human(self) -> str:
        """The unit as a person reads it: `ms_per_image` is `ms per image`."""

        text = re.sub(r"\s+", " ", str(self.raw or "").replace("_", " ").strip().lower())
        return text or "units"


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value))
    except (TypeError, ValueError):
        return None


@dataclass
class Quantity:
    """What the request itself states, so a rate can become an estimate.

    Only what is stated: a duration nobody measured is None, and a cost that
    needs it stays unknown instead of being invented.
    """

    media_seconds: float | None = None
    audio_seconds: float | None = None
    images: int | None = None
    pages: int | None = None

    def amount_for(self, per: str | None) -> float | None:
        if per == "job":
            return 1.0
        if per == "audio second":
            return self.audio_seconds
        if per == "media second":
            return self.media_seconds
        if per == "image":
            return float(self.images) if self.images is not None else None
        if per == "page":
            return float(self.pages) if self.pages is not None else None
        return None


@dataclass
class Cost:
    """One measured cost, with the state the app must show beside it."""

    operation: str | None
    format: str | None
    intent: str | None
    codecs: dict
    unit: Unit
    basis: str | None
    measured_at: str | None
    expires_at: str | None
    low: float | None
    high: float | None
    samples: int | None
    needed: int | None
    state: str                      # "current" | "unknown"
    reason: str                     # why it is unknown, or "measured"
    engine_state: str | None
    engine_note: str | None
    raw: dict = field(default_factory=dict)

    @property
    def usable(self) -> bool:
        return self.state == "current"

    def estimate_ms(self, quantity: Quantity) -> float | None:
        """Milliseconds for the request, when both the unit and the request allow."""
        if not self.usable:
            return None
        amount = quantity.amount_for(self.unit.per)
        rate = self.unit.ms_per_unit
        if amount is None or rate is None:
            return None
        return round(rate * amount, 3)

    def estimate_basis(self, quantity: Quantity) -> str:
        amount = quantity.amount_for(self.unit.per)
        if amount is None or self.unit.per is None:
            return self.unit.human
        if amount == 1 and self.unit.per_amount == 1:
            return self.unit.human
        return f"{self.unit.human} x {_pretty(amount)} {self.unit.per}"

    def key(self) -> tuple:
        return (self.operation, self.format, self.intent)


def _pretty(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else f"{value:g}"


# ---------------------------------------------------------------------------
# manifest
# ---------------------------------------------------------------------------

@dataclass
class Operation:
    id: str
    accepts: list[str]
    produces: list[str]


@dataclass
class Accept:
    kind: str
    formats: list[str]
    encodings: list[str] | None
    text_languages: list[str] | None
    codecs: dict | None


@dataclass
class Produce:
    kind: str
    formats: list[str]


@dataclass
class LanguageInfo:
    tag: str
    name: str | None
    proven: bool
    needs_key: bool
    provider: str | None
    voices: int | None
    note: str | None


@dataclass
class EngineInfo:
    """What the engine is, from its manifest, with the contract fields named."""

    engine_id: str
    version: str
    # Contract 1.4: an identifier, not a label. `None` when the manifest declares
    # none or declares something that is not a string; the app's label table has
    # no key then, and the identifier is never rendered in its place.
    name: str | None
    kind: str
    contract_version: str
    operations: list[Operation]
    accepts: list[Accept]
    produces: list[Produce]
    languages: list[LanguageInfo] | None
    providers: list[dict] | None
    resources: dict
    licence: dict
    limits: dict
    cancellation: dict | None
    streaming: bool | None
    translates: bool | None
    entry: dict
    directory: str
    manifest_source: str            # "file" | "engine"
    # Contract 1.4: the identity of the bytes (`<version>+<12 hex>`), and why the
    # value the manifest carried is not one, when it is not. Absent stays `None`:
    # `version` is a release label two different packages have shared, so it is
    # never used in this field's place.
    build: str | None = None
    build_problem: str | None = None
    # Contract 1.4: the field paths whose values may differ between a stored and a
    # live capability answer. `None` means not declared, which is unknown; an empty
    # tuple is the engine's claim that live changes nothing. The two are different
    # answers and are kept apart.
    live_volatile: tuple[str, ...] | None = None
    # Why `name` is not a contract 1.4 identifier, when it is not. Recorded, never
    # refused: a package that ships a display name is signed, and its value is an
    # opaque key until the engine's next cut.
    name_problem: str | None = None
    # Contract 1.4: the files a package declares it ships, as POSIX paths - the set
    # `build` is computed over, and the only way a consumer can recompute it. `None`
    # means not declared, which is the interim rule for a package that predates the
    # field; it is not an empty set, which would claim the package ships nothing.
    shipped_paths: tuple[str, ...] | None = None
    shipped_paths_problem: str | None = None
    # Compiled files the package ships outside `__pycache__`. Python writes bytecode
    # only into `__pycache__`, so a `.pyc` anywhere else is a file somebody put there
    # and the package ships it. It is content and it is part of the identity - the
    # identity's job is to make it visible, not to hide it - and shipping one is a
    # finding a checker can refuse. Empty means none, which is what a package should
    # have.
    shipped_bytecode: tuple[str, ...] = ()
    raw: dict = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    # Where the shipped manifest.json and the engine's own manifest() answer
    # disagreed, split by what the difference means. `manifest_disagreements`
    # is contract fields, which are the same on every machine and are named in a
    # note. `manifest_snapshot_differences` is the format lists, which are a
    # snapshot of the toolchain the file was built against and are expected to
    # differ; the runtime answer is used and the difference is recorded, not
    # noted. A source of "engine" is always explained by one of the two.
    manifest_disagreements: list[str] = field(default_factory=list)
    manifest_snapshot_differences: list[str] = field(default_factory=list)

    @property
    def cache_key(self) -> str | None:
        """What identifies these bytes: `build`, or nothing.

        A cache keyed on `version` would treat two different packages as one -
        TTS shipped 0.4.0 twice - so `version` is never returned here. A package
        with no `build` has no identity for a cache, and `None` says that rather
        than borrowing one.
        """

        if self.build_problem:
            return None
        return self.build

    def operation(self, operation_id: str) -> Operation | None:
        for row in self.operations:
            if row.id == operation_id:
                return row
        return None

    def accepts_kind(self, kind: str) -> Accept | None:
        for row in self.accepts:
            if row.kind == kind:
                return row
        return None

    def produced_kinds(self) -> list[str]:
        return [row.kind for row in self.produces]

    def formats_for(self, kind: str) -> list[str]:
        for row in self.produces:
            if row.kind == kind:
                return list(row.formats)
        return []

    def external_binaries(self) -> list[dict]:
        """Declared external tools, in one shape.

        One engine lists strings and another lists `{name, min_version}`; both
        say the same thing and the app needs the name.
        """

        rows = (self.resources or {}).get("external_binaries") or []
        out = []
        for row in rows:
            if isinstance(row, str):
                name = row.split()[0] if row.split() else row
                out.append({"name": name, "declared": row})
            elif isinstance(row, Mapping):
                out.append({"name": row.get("name"), "declared": dict(row)})
        return out


# ---------------------------------------------------------------------------
# capability
# ---------------------------------------------------------------------------

@dataclass
class OperationState:
    id: str
    available: bool
    reason: str | None
    raw: dict = field(default_factory=dict)


@dataclass
class Unmeasured:
    """A member with no measured cost, named rather than left as a gap."""

    kind: str
    member: str | None
    operation: str | None
    reason: str


@dataclass
class Voice:
    id: str
    locale: str | None
    gender: str | None
    provider: str | None
    needs_key: bool | None
    licence: dict | None
    note: str | None
    raw: dict = field(default_factory=dict)


@dataclass
class Measured:
    """One measured number that is not a cost: a quality, a rate, a count."""

    value: float | None
    unit: str
    basis: str | None
    measured_at: str | None
    expires_at: str | None
    state: str
    reason: str
    samples: int | None = None
    low: float | None = None
    high: float | None = None


@dataclass
class LanguageState:
    tag: str
    name: str | None
    proven: bool
    needs_key: bool | None
    provider: str | None
    voices: list[Voice] | None
    note: str | None
    costs: list["Cost"] = field(default_factory=list)
    quality: "Measured | None" = None
    raw: dict = field(default_factory=dict)

    @property
    def voice_count(self) -> int | None:
        return None if self.voices is None else len(self.voices)


@dataclass
class StateInfo:
    store: str | None
    key: str | None
    files: list[str]

    def under(self, root: str) -> bool:
        import os

        base = os.path.abspath(root)
        for path in self.files:
            if not os.path.abspath(path).startswith(base + os.sep):
                return False
        return True


@dataclass
class Capability:
    engine_id: str
    version: str
    contract_version: str
    generated_at: str | None
    live: bool
    operations: list[OperationState]
    costs: list[Cost]
    unmeasured: list[Unmeasured]
    languages: list[LanguageState] | None
    limits: dict
    state: StateInfo
    streaming: bool | None
    translates: bool | None
    cancellation: dict
    refresh_after: Any
    not_applicable: list[tuple[str, str]]
    # The engine's own code when it refused a live refresh by name (contract 1.4's
    # live rule lets it refuse rather than answer), or None. A refusal is not a
    # failure: the engine is available and the snapshot below is the answer. The
    # code is the engine's, kept verbatim for diagnostics and never put in a
    # sentence a person reads.
    live_refusal: str | None = None
    raw: dict = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    def operation(self, operation_id: str) -> OperationState | None:
        for row in self.operations:
            if row.id == operation_id:
                return row
        return None

    def cost_for(self, operation: str | None = None, format: str | None = None,
                 intent: str | None = None, match_intent: bool = True) -> Cost | None:
        """The cost row for a choice, or None.

        An exact row wins; otherwise the first row of that operation and
        format. A row is never invented for a combination the engine did not
        measure.
        """

        rows = [c for c in self.costs if operation is None or c.operation == operation]
        if format is not None:
            exact = [c for c in rows if c.format == format]
            rows = exact
        if match_intent and intent is not None:
            with_intent = [c for c in rows if c.intent == intent]
            if with_intent:
                rows = with_intent
        return rows[0] if rows else None

    def language(self, tag: str) -> LanguageState | None:
        for row in self.languages or []:
            if row.tag == tag:
                return row
        return None

    def unproven_languages(self) -> list[str]:
        return [row.tag for row in (self.languages or []) if not row.proven]

    def unmeasured_formats(self, operation: str | None = None) -> list[str]:
        out = []
        for row in self.unmeasured:
            if row.kind == "format" and (operation is None or row.operation == operation):
                if row.member:
                    out.append(row.member)
        return out


# ---------------------------------------------------------------------------
# runs
# ---------------------------------------------------------------------------

@dataclass
class Output:
    """One file the engine says it produced, and what the layer checked itself.

    `verification` is the layer's verdict: `layer` means every check the layer
    can make passed, `engine_only` means the file is there and the right size but
    the layer cannot parse that kind, and `failed` means a check the layer made
    did not pass. `engine_verified` is kept apart: it is only ever the engine's
    own claim.
    """

    kind: str | None
    path: str | None
    format: str | None
    language: str | None
    voice: str | None
    size_bytes: int | None
    verified: bool
    readback: str | None
    engine_verified: bool
    problem: str | None = None
    exists: bool | None = None
    actual_size: int | None = None
    verification: str = "failed"
    inside_workspace: bool | None = None
    primary: bool | None = None
    slot: tuple | None = None
    # What the engine put in `primary` when it was not a JSON boolean (`1`,
    # `"true"`), kept as text so the record can say what arrived.
    primary_problem: str | None = None
    # The sha256 of the bytes the layer read through its own descriptor. The
    # app can compare this with the file it opens later: the verdict is about
    # these bytes, not about the name.
    layer_digest: str | None = None
    # What the layer's re-check of the name established: `identity` when the
    # platform reported a file index for both the descriptor and the name and
    # the two matched, `digest` when it did not and the name was read a second
    # time and hashed instead. `None` on an output the layer could not read.
    name_check: str | None = None
    # How many times the layer had to read the file before the name stopped
    # moving under it. 1 is the ordinary case; more means the engine was still
    # finishing, and the record says so rather than hiding the re-read.
    read_attempts: int = 1

    @property
    def file_name(self) -> str:
        import os

        return os.path.basename(self.path or "")


@dataclass
class EngineErrorRow:
    """One error: its code, its detail, and whose words the detail is.

    `source` is `layer` for a detail the layer wrote and `engine` for one the
    engine wrote (its own `errors` row, or the exception it raised). The app has
    to know which, because an engine's sentence shown as the product's finding is
    the same defect as an engine's readback shown as the product's check.
    """

    code: str
    detail: str
    source: str = "layer"


@dataclass
class ReportDoc:
    """The engine's own result document: what it decided or produced."""

    present: bool
    kind: str                 # "document" | "path" | "none"
    value: Any = None
    path: str | None = None
    detail: str | None = None
    inside_workspace: bool | None = None
    fresh: bool | None = None
    # The sha256 of the bytes the layer read from the document, so the app can
    # confirm the file it opens later is the one the layer parsed.
    digest: str | None = None


@dataclass
class Progress:
    job_id: str | None
    stage: str
    done: float | None
    total: float | None
    fraction: float | None
    detail: str


@dataclass
class RunOutcome:
    job_id: str
    engine_id: str
    operation: str
    status: str                       # "ok" | "failed" | "cancelled"
    outputs: list[Output]
    metrics: dict
    warnings: list[str]
    errors: list[EngineErrorRow]
    report: ReportDoc
    routing: dict
    not_applicable: list[tuple[str, str]]
    workspace: str
    duration_ms: float
    # Whether this job found the lock held and had to block. A fact about the
    # code, taken from the first non-blocking attempt, not a duration that could
    # round to zero on a fast machine.
    lock_waited: bool = False
    # How long it waited, and the wall clock from asking for the lock to the
    # outcome. For the app to show a person; the deadline covers the run, not the
    # queue, so an app that wants a total needs both.
    lock_wait_ms: float = 0.0
    # Which lock mechanisms actually held the engine state for this job, by name
    # (`file`, `thread`, `platform`). A green run on a platform whose lock branch
    # never executed is not a proof of that branch, and this is what tells the
    # two apart in a record.
    lock_mechanism: dict | None = None
    elapsed_ms: float | None = None
    engine_result: dict = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    started_at: float | None = None
    # `None` means the contract rules were never assessed: no result document
    # came back, so there were no outputs to judge. It is not an empty list,
    # because an empty list would read as "assessed and clean".
    conformance: list["EngineErrorRow"] | None = None
    # Whether the layer itself created this job's working directory. A directory
    # it did not create is never deleted by `cleanup`.
    workspace_created: bool = False

    @property
    def verified(self) -> bool:
        """The layer's verdict: ok, every output checked here, and a document.

        This is one of two verdicts, not the whole answer: a job can be
        `verified` and still not `conforming` (its files passed every check the
        layer can make and still break contract 1.2's output rules), and a job
        that failed before returning anything is neither.

        A cancelled or failed job is never verified. An output the engine read
        back but the layer could not parse is not verified either: it is
        `engine_only`, and the record says so rather than borrowing the engine's
        word for it.
        """

        if self.status != "ok":
            return False
        return all(output.verification == "layer" for output in self.outputs)

    @property
    def conformance_assessed(self) -> bool:
        """Whether the contract rules were checked at all for this job."""

        return self.conformance is not None

    @property
    def conforming(self) -> bool:
        """Whether the outputs met the contract's own rules (slots, file kinds).

        False whenever there is a finding, whatever the status says, and false
        when the rules were never assessed: a field that says `true` on a job
        that returned nothing would be worse than no field at all.
        """

        if self.status != "ok" or self.conformance is None:
            return False
        return not self.conformance

    @property
    def engine_claims_verified(self) -> bool:
        """What the engine said about its own outputs, kept apart on purpose."""

        return self.status == "ok" and all(o.engine_verified for o in self.outputs)

    @property
    def failed(self) -> bool:
        return self.status != "ok"

    def as_dict(self) -> dict:
        return {
            "job_id": self.job_id,
            "engine": self.engine_id,
            "operation": self.operation,
            "status": self.status,
            "outputs": [o.__dict__ for o in self.outputs],
            "metrics": self.metrics,
            "warnings": list(self.warnings),
            "errors": [e.__dict__ for e in self.errors],
            "report": self.report.__dict__,
            "routing": self.routing,
            "not_applicable": [{"field": f, "reason": r} for f, r in self.not_applicable],
            "workspace": self.workspace,
            "duration_ms": self.duration_ms,
            "lock_waited": self.lock_waited,
            "lock_wait_ms": self.lock_wait_ms,
            "lock_mechanism": self.lock_mechanism,
            "elapsed_ms": self.elapsed_ms,
            "notes": list(self.notes),
            "conforming": self.conforming,
            "conformance_assessed": self.conformance_assessed,
            "conformance": (None if self.conformance is None
                            else [row.__dict__ for row in self.conformance]),
            "workspace_created": self.workspace_created,
        }


# ---------------------------------------------------------------------------
# routing
# ---------------------------------------------------------------------------

@dataclass
class Alternative:
    """Something the router did not choose, and why."""

    engine_id: str | None
    option: str | None
    value: Any
    reason: str
    eligible: bool


@dataclass
class Decision:
    """One dimension the router settled, with the values it rejected."""

    dimension: str
    chosen: Any
    reason: str
    alternatives: list[Alternative] = field(default_factory=list)


@dataclass
class Plan:
    engine_id: str
    operation: str
    inputs: dict
    options: dict
    output_base: str | None
    reason: str
    decisions: list[Decision]
    alternatives: list[Alternative]
    cost: Cost | None
    estimate_ms: float | None
    cost_reason: str
    engine_kind: str
    job_id: str
    # The engine's own words for why this job's cost is not measured, when it gave
    # any. It travels with the plan because the sentence a person reads needs it and
    # the capability it came from is not in the sentence's hands. The layer's own
    # sentence lives in `cost_reason`; this is the engine's, kept verbatim.
    cost_note: str | None = None
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "engine": self.engine_id,
            "engine_kind": self.engine_kind,
            "operation": self.operation,
            "inputs": dict(self.inputs),
            "options": self.options,
            "reason": self.reason,
            "cost": None if self.cost is None else {
                "unit": self.cost.unit.raw, "state": self.cost.state,
                "reason": self.cost.reason, "samples": self.cost.samples,
            },
            "estimate_ms": self.estimate_ms,
            "cost_reason": self.cost_reason,
            "cost_note": self.cost_note,
            "decisions": [
                {"dimension": d.dimension, "chosen": d.chosen, "reason": d.reason,
                 "alternatives": [a.__dict__ for a in d.alternatives]}
                for d in self.decisions],
            "alternatives": [a.__dict__ for a in self.alternatives],
            "job_id": self.job_id,
            "notes": list(self.notes),
        }
