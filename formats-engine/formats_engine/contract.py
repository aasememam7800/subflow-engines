"""The shared engine contract: manifest, capabilities, run.

Three engines sit behind one interface, so every document here has the same
keys in all three: the manifest says what the engine is, the capability answer
says what it can do and what each answer costs when measured, and the run call
takes a job and returns a result. A field that does not apply is present as
null and listed in `not_applicable` with a reason, never absent.

Every number is an envelope:

    {"value": 0.041, "unit": "s", "basis": "measured", "measured_at": "...",
     "sample": "...", "source": "...", "derived_from": null, "expires_at": "..."}

A derived number names the measured numbers it came from and carries their
date and their expiry, so a figure never appears without saying what it is,
where it came from, and when it stops being true. A bare number outside an
envelope is a defect; `tests/test_engine.py` walks every document to prove it.

The version-1 decision shape in `api.py` is not touched by this module: it
predates the contract and is pinned.
"""

from __future__ import annotations

import datetime as _dt
import os

from . import __version__
from .catalog import Catalog

CONTRACT_VERSION = "1.5"
ENGINE_ID = "formats-engine"
# `name` is an identifier, not a label: the app owns the words a person reads
# and never renders this one. It is checked against the shared pattern, the
# shared reserved words and the shared length limits rather than trusted as
# typed.
ENGINE_NAME = "formats"
ENGINE_KIND = "formats"
NAME_PATTERN = r"^[a-z][a-z0-9]*(-[a-z0-9]+)*$"
NAME_MIN, NAME_MAX = 2, 40
RESERVED_NAMES = frozenset({"engine", "unknown", "none", "null", "true",
                            "false", "default", "conformance", "fixture"})
# Field paths of the live capability answer that may differ between
# capabilities(live=False) and capabilities(live=True). Empty is the claim that
# live changes nothing: this engine asks no outside world anything.
LIVE_VOLATILE: list = []
# The tree the manifest's `build` is taken over: the package as it ships.
PACKAGE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# The shipped set, declared positively. A consumer cannot recompute `build`
# over "the files the package ships" unless the package says which files those
# are: an exclusion list cannot be checked in both directions, because a new
# directory is silently excluded by not being listed. A directory entry names
# the whole subtree under it. Sorted, POSIX separators, relative to the package
# root. `manifest.json` is not declared and cannot be: it carries the value it
# would have to be part of, and `work` is the audit's scratch directory, which
# is build output and is removed before the archive is made.
SHIPPED_PATHS = (
    ".gitignore",
    "CHANGELOG.md",
    "CONTRACT.md",
    "LICENSE",
    "NOTICE.md",
    "README.md",
    "STATUS.md",
    "data",
    "docs",
    "formats_engine",
    "live-rule.md",
    "measurements.json",
    "pack.sh",
    "reports",
    "run_all.sh",
    "tests",
    "tools",
)
# The exclusion set is one contract constant for every engine: a path with a
# component named __pycache__ or .git is not shipped, and the manifest file at
# the package root is not shipped because it carries the value. Nothing else is
# excluded, and nothing is excluded by suffix: a compiled file anywhere else is
# a shipped file and a package carrying one is a finding. `work` was a packer
# convention of this package, and an identity that depends on what a packer
# happens to delete means something different per package.
TREE_SKIP_DIRS = frozenset({"__pycache__", ".git"})


def engine_name(name: str | None = None) -> str:
    """The identifier, checked: a bad one is refused here, not at the app."""

    import re

    value = ENGINE_NAME if name is None else name
    if not isinstance(value, str) or not (NAME_MIN <= len(value) <= NAME_MAX):
        raise ValueError(f"engine name {value!r} is not {NAME_MIN}-{NAME_MAX} "
                         "characters")
    if not re.match(NAME_PATTERN, value):
        raise ValueError(f"engine name {value!r} does not match {NAME_PATTERN}")
    if value in RESERVED_NAMES:
        raise ValueError(f"engine name {value!r} is a reserved word")
    return value


def _file_digest(path: str) -> str:
    import hashlib

    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def tree_build(root: str | None = None, paths=None) -> str:
    """`<version>+<12 hex>` over the packed tree.

    One line per shipped file, sorted by POSIX path, each `<sha256>  <path>`,
    with `__pycache__`, `*.pyc`, `.git` and the manifest itself excluded so the
    value can be computed before the manifest is written. No timestamps, no
    absolute paths, no counters: the same tree packs to the same build, and a
    file moved to another path is a different build.
    """

    import hashlib

    root = os.path.abspath(root or PACKAGE_ROOT)
    entries = []
    for declared in (SHIPPED_PATHS if paths is None else paths):
        target = os.path.join(root, *declared.split("/"))
        if os.path.isdir(target):
            for base, directories, files in os.walk(target):
                directories[:] = sorted(d for d in directories
                                        if d not in TREE_SKIP_DIRS)
                for name in sorted(files):
                    path = os.path.join(base, name)
                    relative = os.path.relpath(path, root).replace(os.sep, "/")
                    # Build output is skipped by PATH COMPONENT, never by
                    # suffix: a .pyc anywhere else is a file the package
                    # ships, and covering less than the package holds is how a
                    # build value stops describing its archive.
                    if any(part in TREE_SKIP_DIRS
                           for part in relative.split("/")[:-1]):
                        continue
                    entries.append((relative, _file_digest(path)))
        elif os.path.isfile(target):
            entries.append((declared, _file_digest(target)))
        else:
            raise ValueError(f"declared shipped path {declared!r} does not "
                             "exist in the package")
    # Sorted by POSIX PATH, not by the rendered line: sorting the lines would
    # sort by digest, which is a different order and a different build. Every
    # line ends with one newline, including the last, and the digest is over
    # the UTF-8 bytes of that text - the layer recomputes this value before it
    # trusts the package, so the two must agree byte for byte.
    entries.sort(key=lambda item: item[0])
    text = "".join(f"{digest}  {path}\n" for path, digest in entries)
    total = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return f"{__version__}+{total[:12]}"

# Measurements go stale: a table describes one build at one time. The app is
# told when to re-measure rather than left to guess.
# One sentence, identical in all three engines, so a stale number is a
# recognised state rather than a judgement call.
EXPIRY_RULE = (
    "a measured number expires at expires_at, and an expired number is never "
    "used as a value. It is reported as unknown, the engine is routed on "
    "capability alone, and the row can be measured again on demand through "
    "measure_cost(), which repeats that row's own attempt and reports how long "
    "the measurement took; the engine does not re-measure behind the caller's "
    "back"
)

TOLERANCE_RULE = (
    "tolerance is at least half the spread of the sample set behind the number, "
    "and may be larger: this engine floors it at half the median because three "
    "runs inside one second measure repeatability, not the variation across "
    "minutes and across load, and a zero tolerance claims a cost is exact when "
    "51% of quiet-machine re-runs fall outside a zero-width range "
    "(sample_ref: file:reports/tolerance-evidence.md#idle-remeasure@2026-12-26, "
    "61 of 120 idle re-runs, 72 of 158 rows zero-width)"
)

VERIFICATION_RULE = (
    "verified is true only when all four checks held on the written file, and "
    "the four are the keys of outputs[].checks: wrote_bytes (the file is not "
    "empty), container_recognised (the bytes parsed as the container they "
    "claim to be), streams_present (the stream the intent asks for is in it: "
    "audio for an audio output, video for a video output, subtitle for a "
    "subtitle output) and decoded (that stream was decoded before the part "
    "replaced the target: an audio stream decoded end to end, a video stream "
    "decoded for its first two seconds, a subtitle stream parsed). "
    "container_recognised and decoded are more than write integrity: they "
    "establish that the bytes are the format they claim, not merely that "
    "something was written"
)

DOES_NOT_ESTABLISH = [
    "that the content is what the person expected: the checks prove the "
    "container parsed and the streams decode, not that the picture or the sound "
    "in it is the right one",
    "that the output matches the input: a conversion re-encodes, may drop a "
    "stream it was not asked to carry, and changes quality",
    "that any particular player will open it, or that its metadata survived",
    "that the file is safe to process further: it is the bytes FFmpeg wrote "
    "from the bytes it was given",
    "that the bytes are undamaged: decoded means the stream decodes, and a "
    "corruption the decoder skips past will not fail it. The readback digest "
    "is a value the app or the gate can compare between two files; it is not "
    "evidence this engine gathered about the file",
    "that every stream decoded when the output carries picture: a video "
    "stream is decoded for its first two seconds, not end to end, so a fault "
    "later in the picture is not covered",
]

CANCEL_GRACE_SECONDS = 5.0
REFRESH_AFTER_DAYS = 30

# The key sets. A conformance test can check any engine's documents against
# these lists instead of each reader inventing its own.
ENVELOPE_KEYS = ("value", "unit", "basis", "measured_at", "sample", "sample_ref", "source",
                 "derived_from", "expires_at", "range")
RANGE_KEYS = ("low", "high")
COST_ENVELOPE_KEYS = ENVELOPE_KEYS  # R5 keeps the extra fields beside the envelope
COST_STATES = ("current", "unknown")
BASES = ("measured", "derived", "policy")

# Subtitle text is carried as it is between text formats. Nothing here reads,
# interprets or translates it, so the engine declares no language capability -
# and that is a statement about the text it handles, not about UI strings.
TEXT_LANGUAGES_REASON = (
    "the engine carries subtitle text as it is between text formats and never "
    "interprets or translates it, so it declares no language capability")

# Three ok runs before a cost is treated as confident. One reading is not a
# measurement of a cost; it is one observation of a variable thing.
MIN_SAMPLES = 3

# The same sentence in all three engines, so a reader sees one rule.
COST_RULE = (
    "value is the median of the ok runs in the sample set, range is their min "
    "and max, tolerance is half that spread floored at half the median so it is "
    "never zero, a run outside the range widened by the published tolerance "
    "asks for a refresh, a tolerance of zero or an expired envelope is never "
    "used as a number, and fewer than min_samples ok runs leaves the cost "
    "unknown; only a successful run adds a sample."
)

# A real run of the same work spreads about 1.5x, so a tolerance measured from
# the point would fire on normal variation. The tolerance is measured from the
# range instead: a run outside the range widened by half of it asks for a
# re-measurement.
TOLERANCE_FRACTION = 0.5
MANIFEST_KEYS = ("contract_version", "id", "name", "version", "build",
                 "shipped_paths", "live_volatile", "kind",
                 "operations", "accepts", "produces", "languages", "resources",
                 "licence", "providers", "limits", "cost_rule", "expiry_rule",
                 "verification_rule", "tolerance_rule", "does_not_establish",
                 "min_samples",
                 "not_applicable", "entry")
OPERATION_KEYS = ("id", "accepts", "produces")
ACCEPT_KEYS = ("kind", "formats", "encodings", "codecs", "text_languages")
PRODUCE_KEYS = ("kind", "formats")
RESOURCE_KEYS = ("cpu_cores", "ram_mb", "disk_mb_per_minute", "network",
                 "gpu", "external_binaries")
LICENCE_KEYS = ("id", "path")
ENTRY_KEYS = ("module", "factory")
CAPABILITY_KEYS = ("contract_version", "engine", "version",
                   "live", "operations", "languages", "costs", "costs_not_measured",
                   "limits", "state",
                   "streaming", "translates", "cancellation", "remeasure",
                   "cost_rule", "expiry_rule", "verification_rule",
                   "tolerance_rule", "does_not_establish", "min_samples",
                   "refresh_after", "scope_excluded", "not_applicable")
REMEASURE_KEYS = ("supported", "method", "note", "price_ms")
CAPABILITY_OPERATION_KEYS = ("id", "available", "reason")
# R5: `cost` is one envelope whose unit names what it measures, because the
# router compares one number across engines. Everything else a conversion
# costs is secondary, and tolerance and samples sit beside the envelope so a
# reader finds them in the same place on every engine.
CODEC_ABSENT_REASON = (
    "a codec this conversion does not carry is absent from `codecs`, not null: "
    "that stream is not part of the conversion, not something the engine cannot "
    "carry. It is absent rather than null because a null in the document has to "
    "be explained in `not_applicable`, and that list is a statement about the "
    "engine that has to be true on every machine - while which stream a row "
    "carries is a fact about the row, and on a machine that measured nothing "
    "there are no rows to say it about")
COST_ROW_KEYS = ("operation", "format", "intent", "codecs", "cost",
                 "secondary_costs", "expired", "usable", "cost_state", "note",
                 "tolerance", "samples")
COST_PARTS_KEYS = ("cost", "secondary_costs", "tolerance", "samples")
# `samples` is the envelope of the sample set plus the values themselves, so
# the median and the range can be recomputed rather than believed.
SAMPLES_KEYS = ENVELOPE_KEYS + ("values",)
COST_KEYS = ("wall_clock_seconds", "output_bytes", "seconds_per_megabyte")
COSTS_NOT_MEASURED_KEYS = ("operation", "format", "intent", "reason")
STATE_KEYS = ("store", "key", "files")
CANCELLATION_KEYS = ("granularity", "worst_case_ms")
RUN_JOB_KEYS = ("job_id", "engine", "operation", "inputs", "options", "outputs_dir")
RUN_INPUT_KEYS = ("kind", "path")
RUN_OPTION_KEYS = ("intent", "target_format", "target_path", "deep")
RUN_KEYS = ("contract_version", "job_id", "engine", "operation", "status",
            "outputs", "metrics", "warnings", "errors", "report",
            "not_applicable", "routing")
# R6: a size can be checked against the file itself, so it needs no envelope.
OUTPUT_KEYS = ("kind", "path", "size_bytes", "readback", "checks", "format",
               "language", "primary", "verified")
# A file output's kind is one of these. "media" is not one of them: a container
# that carries sound is audio, one that carries pictures is video, one that
# carries subtitles is subtitles.
FILE_KINDS = ("text", "structured", "audio", "video", "subtitles", "image")
INTENT_KINDS = {"audio": "audio", "video": "video", "subtitle": "subtitles"}
# Five separate facts, never collapsed into one Boolean.
CHECK_KEYS = ("wrote_bytes", "container_recognised", "streams_present", "decoded")
METRIC_KEYS = ("wall_clock_seconds", "media_seconds", "speed",
               "measurement_seconds")
ERROR_KEYS = ("code", "detail")
REPORT_KEYS = ("schema", "decision")
PROGRESS_KEYS = ("job_id", "stage", "done", "total", "fraction", "detail")
NOT_APPLICABLE_KEYS = ("field", "reason")

OPERATIONS = ("probe", "convert")
INTENTS = ("audio", "video", "subtitle")


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat()


def _expiry(measured_at: str | None) -> str | None:
    if not measured_at:
        return None
    try:
        moment = _dt.datetime.fromisoformat(measured_at.replace("Z", "+00:00"))
    except ValueError:
        return None
    return (moment + _dt.timedelta(days=REFRESH_AFTER_DAYS)).replace(
        microsecond=0).isoformat()


def _range(value, low, high) -> dict:
    """The spread of the sample the value came from.

    One run gives one point, so low and high are that point; the caller passes
    a real spread when it has one. The tolerance is read from this range, never
    from the point alone.
    """

    return {"low": value if low is None else low,
            "high": value if high is None else high}


def measurements_doc(audit: dict | None) -> dict:
    """The measurements file that ships beside the manifest.

    One record per verified audit row, each carrying when it was recorded, the
    evidence it rests on, and how to reproduce it - the three things a reader
    needs to check a number instead of trusting it.
    """

    audit = audit or {}
    generated = audit.get("recorded_at")
    records = {}
    for row in _audit_rows(audit):
        if row.get("status") != "verified":
            continue
        name = f"audit-{row.get('muxer')}-{row.get('intent')}"
        records[name] = {
            "recorded_at": generated,
            "evidence": (f"audit row {row.get('muxer')}/{row.get('intent')}: "
                         f"{row.get('detail') or row.get('status')}"),
            "how_to_reproduce": ("python3 -m formats_engine.cli audit --shard i/8 "
                                 "on the same build, then merge-audit"),
            "wall_clock_seconds": row.get("elapsed_s"),
            "output_bytes": row.get("output_bytes"),
        }
    # No top-level timestamp: that field was the record's own production time,
    # which is a run time. Each record keeps its own recorded_at, which is when
    # its numbers were measured.
    return {"schema": "formats-engine/measurements/1", "records": records}


# A number the reader can check against the artefact itself needs no
# envelope. Everything else does.
BARE_NUMBER_FIELDS = ("size_bytes",)


class ContractViolation(RuntimeError):
    """A document this engine was about to hand out breaks the contract."""


def check_document(document, name: str, path: str = "", problems=None) -> list:
    """Assert the document's shape at the moment it is built.

    A test that walked every document once is only as good as the paths the
    tests took. This runs on the real object the caller is about to receive,
    so a shape regression fails here rather than in whatever the app does
    next.
    """

    if problems is None:
        problems = []
    if isinstance(document, dict):
        if set(document) in (set(ENVELOPE_KEYS), set(SAMPLES_KEYS)):
            missing = [key for key in ENVELOPE_KEYS if key not in document]
            if missing:
                problems.append(f"{name}:{path}: envelope missing {missing}")
            elif document.get("basis") not in BASES:
                problems.append(f"{name}:{path}: basis {document.get('basis')!r}")
            return problems
        if "schema" in document and document["schema"] != CONTRACT_VERSION:
            if path not in EXEMPT_PATHS:
                problems.append(f"{name}:{path}: schema-bearing dict off the "
                                f"registered list")
            return problems
        for key, value in document.items():
            child = f"{path}.{key}" if path else key
            check_document(value, name, child, problems)
        return problems
    if isinstance(document, list):
        for index, item in enumerate(document):
            check_document(item, name, f"{path}[{index}]", problems)
        return problems
    if isinstance(document, (int, float)) and not isinstance(document, bool):
        if path.split(".")[-1].replace("[0]", "") not in BARE_NUMBER_FIELDS:
            problems.append(f"{name}:{path}: bare number {document!r}")
    return problems


def assert_document(document, name: str) -> None:
    problems = check_document(document, name)
    if problems:
        raise ContractViolation("; ".join(problems[:5]))


def sample_ref(file: str, pointer: str, at: str | None) -> str:
    """A reference a reader can follow to the row a number came from.

    `<file>#<pointer>@<date>`: the file that holds the record, the row inside
    it, and the date the file was generated, so a stale number is visible as a
    stale reference rather than a plausible one.
    """

    return f"{file}#{pointer}@{at or 'undated'}"


def measured(value, unit: str, measured_at: str | None, sample: str,
             source: str, low=None, high=None, ref: str | None = None) -> dict:
    """A number this build measured: what, on what sample, where, and until when."""

    return {
        "value": value,
        "unit": unit,
        "basis": "measured",
        "measured_at": measured_at,
        "sample": sample,
        "sample_ref": ref,
        "source": source,
        "derived_from": None,
        "expires_at": _expiry(measured_at),
        "range": _range(value, low, high),
    }


def derived(value, unit: str, derived_from: str, measured_at: str | None,
            sample: str, source: str, low=None, high=None,
            basis: str = "derived", ref: str | None = None) -> dict:
    """A number computed from measured numbers, naming them and their date.

    `basis="policy"` is for a number that comes from a rule rather than from a
    measurement: it names the rule, and it is not a measured quantity.
    """

    return {
        "value": value,
        "unit": unit,
        "basis": basis,
        "measured_at": measured_at,
        "sample": sample,
        "sample_ref": ref,
        "source": source,
        "derived_from": derived_from,
        "expires_at": _expiry(measured_at),
        "range": _range(value, low, high),
    }


def cost_envelope(values, unit: str, measured_at: str | None, sample: str,
                  source: str, ref: str | None = None) -> dict:
    """The median of a set of ok runs, with the range it came from."""

    ordered = sorted(values)
    median = ordered[len(ordered) // 2] if ordered else None
    low, high = (ordered[0], ordered[-1]) if ordered else (None, None)
    return measured(median, unit, measured_at, sample, source, low=low,
                    high=high, ref=ref)


TOLERANCE_FLOOR = 0.5


def _tolerance(values, unit: str, measured_at: str | None, sample: str,
               source: str) -> dict:
    """How far the number moves: half the spread, floored so it is never zero.

    Three runs back to back measure repeatability inside one second, so the
    spread they see can be zero while the number still moves across minutes
    and across load. A floor of half the median keeps a run that differs at all
    from being called outside range, and still fires on a machine ten times
    slower.
    """

    if not values:
        return derived(None, unit, "half of the spread of an empty sample set",
                       measured_at, sample, source)
    low, high = min(values), max(values)
    spread = (high - low) / 2
    median = sorted(values)[len(values) // 2]
    floor = abs(median) * TOLERANCE_FLOOR
    value = round(max(spread, floor), 6)
    basis = ("half the spread" if spread >= floor
             else f"half the median, {floor:g}, because the spread was smaller")
    return derived(value, unit,
                   f"{basis}; spread {low}..{high} of the same sample set",
                   measured_at, sample, source)


def expired(envelope: dict, now: str | None = None) -> bool:
    """Whether a measurement has passed the date it stops being true."""

    expires_at = (envelope or {}).get("expires_at")
    if not expires_at:
        return False
    return expires_at <= (now or _now())


def stale(envelope: dict) -> dict:
    """An expired measurement, with its value withheld.

    An expired cost is never handed out as a number: the reader re-measures
    with `Engine.measure_cost()`, or treats the cost as unknown.
    """

    withheld = dict(envelope or {})
    withheld["value"] = None
    withheld["range"] = {"low": None, "high": None}
    return withheld


def outside_range(envelope: dict, value, tolerance=None) -> bool:
    """Whether a measured run falls outside the range widened by the tolerance.

    The tolerance is the one published beside the number, not a fresh guess: a
    capability that advertises a tolerance and a run that judges by another are
    two different answers to the same question, and the reader only sees one.
    """

    spread = (envelope or {}).get("range") or {}
    low, high = spread.get("low"), spread.get("high")
    if value is None or low is None or high is None:
        return False
    if tolerance is None:
        candidate = (envelope or {}).get("tolerance")
        tolerance = candidate.get("value") if isinstance(candidate, dict) else None
    if not isinstance(tolerance, (int, float)):
        tolerance = max(high - low, 0) * TOLERANCE_FRACTION
    return not (low - tolerance <= value <= high + tolerance)


def not_applicable(field: str, reason: str) -> dict:
    return {"field": field, "reason": reason}


def state_paths(state_dir: str) -> dict:
    """Where this engine keeps its measured tables in the shared store.

    One store, keyed by engine id: the app decides where it lives, and no
    engine writes a configuration file of its own. Every path is absolute and
    resolves inside the directory the app gave, so the app can find its own
    state and nothing lands beside the code.
    """

    root = os.path.join(os.path.abspath(state_dir), ENGINE_ID)
    return {
        "capability": os.path.join(root, "capability.json"),
        "audit": os.path.join(root, "audit.json"),
        "measurements": os.path.join(root, "measurements.json"),
        "report": os.path.join(root, "capability-report.md"),
        "csv": os.path.join(root, "audit.csv"),
    }


def _audit_rows(audit: dict | None) -> list[dict]:
    return [row for row in (audit or {}).get("results", [])
            if row.get("status") == "verified"]


OUTPUT_KIND_BY_INTENT = {"audio": "audio", "video": "video",
                         "subtitle": "subtitles"}


def _produces(catalog: Catalog, rows: list[dict]) -> list[dict]:
    """The file kinds this engine writes, and the extensions measured for each."""

    by_kind: dict[str, set[str]] = {}
    for row in rows:
        kind = OUTPUT_KIND_BY_INTENT.get(row.get("intent"))
        if kind and row.get("extension"):
            by_kind.setdefault(kind, set()).add(row["extension"])
    produced = [{"kind": kind, "formats": sorted(formats)}
                for kind, formats in sorted(by_kind.items())]
    produced.append({"kind": "report", "formats": ["json"]})
    return produced


def manifest(catalog: Catalog, audit: dict | None) -> dict:
    """What this engine is, generated from the code and the measured table."""

    audit = audit or {}
    generated_at = audit.get("recorded_at")
    rows = _audit_rows(audit)
    largest = max((row.get("output_bytes") or 0 for row in rows), default=0)
    # The audit writes its samples in 0.4 s of media; the disk a real file
    # needs scales with its length, which is what this states.
    disk_per_minute = round(largest / 0.4 * 60 / 1_000_000, 3) if largest else None
    sample = "verified audit rows, 0.4 s synthetic sources"
    return {
        "contract_version": CONTRACT_VERSION,
        "id": ENGINE_ID,
        "name": engine_name(),
        "version": __version__,
        # What this package is, not what it can do: the digest of the tree the
        # app reads to know which bytes it has. The audit's `build.identity`
        # answers a different question - which FFmpeg build the numbers
        # describe - and the two are not meant to agree.
        "build": tree_build(),
        # The set `build` was computed over, so a consumer can recompute it
        # rather than walking a directory and getting a different set.
        "shipped_paths": list(SHIPPED_PATHS),
        "live_volatile": list(LIVE_VOLATILE),
        "kind": ENGINE_KIND,
        "operations": [
            {"id": "probe", "accepts": ["media"], "produces": ["decision"]},
            # One file per (kind, language) slot. The decision document is not
            # a file: it travels inside the run result, so it is not a kind.
            # The kinds a conversion writes are file kinds, not the input kind:
            # an audio conversion produces an audio file, a video one a video
            # file, a subtitle one a subtitles file.
            {"id": "convert", "accepts": ["media"],
             "produces": ["audio", "video", "subtitles"]},
        ],
        "accepts": [
            {
                "kind": "media",
                "formats": sorted(catalog.read_extensions),
                # This engine reads no text, so there are no character
                # encodings to name. What it accepts is stream kinds, and a
                # null codec means the kind is accepted without pinning one
                # codec: which codecs work is measured per format in the audit
                # table, not declared here.
                "encodings": None,
                "codecs": {"video": None, "audio": None, "subtitle": None},
                "text_languages": None,
            }
        ],
        # The kinds a conversion actually writes, each with the extensions
        # the table measured for it. A manifest that declares one kind while
        # the run result carries another is a document behind the engine: a
        # caller that reads it refuses a file the engine just produced.
        "produces": _produces(catalog, rows),
        # This engine handles no text at all: it answers with codes and a
        # developer detail string, and the app owns every word a person reads.
        "languages": None,
        "resources": {
            "cpu_cores": None,
            "ram_mb": None,
            # Not published. Output size follows the source bitrate, so a
            # figure scaled up from a 0.4 s synthetic tone is not a figure for
            # a minute of anyone's video.
            "disk_mb_per_minute": None,
            "network": False,
            # This engine requires no GPU of its own. A build that lists only a
            # hardware encoder for a codec can still need one, which is a
            # property of the build, not of the engine: the run result warns
            # and names the encoder when that happens.
            "gpu": False,
            "external_binaries": ["ffmpeg", "ffprobe"],
        },
        # The package ships no licence file; the owner decides and fills this in.
        "licence": {"id": "proprietary", "path": "LICENSE"},
        "providers": None,
        "limits": {
            "max_concurrent_jobs": None,
            "max_input_bytes": None,
            "max_duration_seconds": None,
            # A caller's obligation, not a limit of the engine: the part file a
            # job writes is named from its job id, so two jobs running at once
            # must not share one, and an id that sanitises to the same string
            # counts as shared.
            "job_id_required": True,
        },
        "cost_rule": COST_RULE,
        "expiry_rule": EXPIRY_RULE,
        "verification_rule": VERIFICATION_RULE,
        "tolerance_rule": TOLERANCE_RULE,
        # A sentence is easy to write vaguely and impossible to check; a list
        # is not. Whoever knows the engine best has to write the negative.
        "does_not_establish": DOES_NOT_ESTABLISH,
        "min_samples": derived(
            MIN_SAMPLES, "runs",
            "policy: one reading is not a measurement of a variable cost, so "
            "three ok runs are required before a cost is called current",
            None, "contract", "contract", basis="policy",
        ),
        "not_applicable": [item for item in [
            not_applicable("accepts[0].encodings",
                           "this engine reads no text, so it has no character "
                           "encodings to declare; accepts[0].codecs names the "
                           "stream kinds it takes"),
            not_applicable("accepts[0].codecs.video",
                           "video is accepted without pinning one codec; which "
                           "codecs decode is measured per format in the audit"),
            not_applicable("accepts[0].codecs.audio",
                           "audio is accepted without pinning one codec; which "
                           "codecs decode is measured per format in the audit"),
            not_applicable("accepts[0].codecs.subtitle",
                           "subtitle is accepted without pinning one codec; "
                           "which codecs decode is measured per format in the "
                           "audit"),
            not_applicable("accepts[0].text_languages",
                           TEXT_LANGUAGES_REASON),
            not_applicable("languages", TEXT_LANGUAGES_REASON),
            not_applicable("resources.cpu_cores",
                           "FFmpeg chooses its own thread count per job; this "
                           "engine does not measure cores"),
            not_applicable("resources.ram_mb",
                           "memory use is FFmpeg's, per codec and input; this "
                           "engine does not measure it"),
            not_applicable("resources.disk_mb_per_minute",
                           "output size follows the source bitrate, so a "
                           "per-minute figure scaled from the audit's 0.4 s "
                           "synthetic source would not describe a minute of real "
                           "video; each audit row carries the output_bytes it "
                           "measured for the source it used"),
            not_applicable("providers",
                           "this engine has no provider accounts; it measures "
                           "one local FFmpeg build"),
            not_applicable("limits.max_concurrent_jobs",
                           "the engine enforces no concurrency limit; the caller "
                           "decides how many jobs to run"),
            not_applicable("limits.max_input_bytes",
                           "the engine enforces no size limit; the filesystem "
                           "does. Memory is not the constraint either: a "
                           "conversion streams through FFmpeg and the readback "
                           "digest is computed in 1 MiB chunks "
                           "(api.READBACK_CHUNK_BYTES), so the engine's own "
                           "memory does not grow with the input"),
            not_applicable("limits.max_duration_seconds",
                           "the engine enforces no duration limit; the caller's "
                           "timeout does"),
        ] if item is not None],
        "entry": {"module": "formats_engine.api", "factory": "Engine.load"},
    }


def _costs_not_measured(rows: list) -> list:
    """Every supported operation with no measured cost, and why."""

    measured_intents = {row.get("intent") for row in rows}
    missing = [{
        "operation": "probe",
        "format": None,
        "intent": None,
        "reason": "the audit measures conversions, not probes: a probe reads a "
                  "file and writes none, so nothing here has timed one",
    }]
    for intent in INTENTS:
        if intent in measured_intents:
            continue
        missing.append({
            "operation": "convert",
            "format": None,
            "intent": intent,
            "reason": f"no verified audit row for the {intent} intent, so no "
                      "cost has been measured for it",
        })
    return missing


def _cost_state(entry: dict) -> dict:
    """expired / usable / cost_state / note for one cost entry."""

    envelope = entry.get("cost") or {}
    is_expired = expired(envelope)
    runs = (entry.get("samples") or {}).get("value") or 0
    if is_expired:
        state, usable = "unknown", False
        note = ("the measurement has expired, so the cost is unknown until it is "
                "re-measured")
    elif not (entry.get("tolerance") or {}).get("value"):
        state, usable = "unknown", False
        note = ("the spread of this cost came out as zero, so how far the number "
                "moves is unknown; re-measure it across a wider interval")
    elif runs < MIN_SAMPLES:
        state, usable = "unknown", False
        note = (f"only {runs} ok run{'s' if runs != 1 else ''} behind this cost and "
                f"{MIN_SAMPLES} are needed, so the cost is unknown; re-measure it")
    else:
        state, usable = "current", True
        low = envelope["range"]["low"]
        high = envelope["range"]["high"]
        note = (f"median {envelope['value']}{envelope['unit']} over {runs} ok runs, "
                f"range {low}-{high}{envelope['unit']}")
    return {"expired": is_expired, "usable": usable, "cost_state": state,
            "note": note}


def _median(values):
    if not values:
        return None
    ordered = sorted(values)
    return ordered[len(ordered) // 2]


def _cost(row: dict, generated_at: str | None, runs: list | None = None) -> dict:
    """What one row costs, in the R5 shape.

    `cost` is the wall clock, in seconds: the one number a router compares
    across engines. `secondary_costs` carries the other dimensions, and
    `tolerance` and `samples` sit beside the envelope rather than inside it.
    """

    if runs is None:
        if row.get("samples_s"):
            runs = [{"elapsed_s": seconds, "output_bytes": size}
                    for seconds, size in zip(row["samples_s"],
                                             row.get("samples_bytes") or [])]
        else:
            runs = [row] if row.get("elapsed_s") is not None else []
    if row.get("muxer") and row.get("intent"):
        sample = f"audit row {row['muxer']}/{row['intent']}, 0.4 s synthetic source"
        ref = ("file:measurements.json#records."
               f"audit-{row['muxer']}-{row['intent']}")
    else:
        sample = "no measured row: this plan has no cost"
        ref = None
    seconds = [run["elapsed_s"] for run in runs
               if run.get("elapsed_s") is not None]
    sizes = [run["output_bytes"] for run in runs
             if run.get("output_bytes") is not None]
    count = min(len(seconds), len(sizes))
    median_seconds, median_size = _median(seconds), _median(sizes)
    secondary = [
        cost_envelope(sizes, "bytes", generated_at, sample, "audit", ref),
    ]
    if median_seconds and median_size:
        secondary.append(derived(
            round(median_seconds / (median_size / 1_000_000), 6), "s/MB",
            "median cost / (median output size / 1000000) of the same sample set",
            generated_at, sample, "audit", ref=ref))
    return {
        "cost": cost_envelope(seconds, "s", generated_at, sample, "audit", ref),
        "secondary_costs": secondary,
        "tolerance": _tolerance(seconds, "s", generated_at, sample, "audit"),
        # The gate recomputes the median and the range from these values, so
        # the sample set itself is carried, not just its size.
        "samples": {**measured(count, "runs", generated_at, sample, "audit",
                               ref=ref), "values": seconds},
    }


def _checked(document: dict, name: str) -> dict:
    """Assert the shape now, on the object the caller is about to receive."""

    assert_document(document, name)
    return document


NOT_MEASURED_HERE = (
    "not_measured_here: this build has published no cost. The table it was "
    "given was measured on another build, so its numbers describe that build "
    "and are not published as costs for this one; the first conversion of a "
    "format measures that row here")


def _unmeasured_rows(declared: list, catalog: Catalog) -> list:
    """One row per pair the table declares, with nothing measured on this build.

    A row's format, intent and codecs are the operation's identity - what this
    engine can produce - and they survive the table being foreign. Cost,
    tolerance, samples and secondary_costs are measurements of another machine:
    they are empty and explained, never inherited. A row that kept them would
    carry the measuring machine's numbers, which is the defect this shape
    exists to remove.
    """

    published = []
    for row in declared:
        entry = {
            "operation": "convert",
            "format": row.get("extension") or None,
            "intent": row.get("intent"),
            "codecs": _row_codecs(row),
            "cost": None,
            "secondary_costs": [],
            "expired": False,
            "usable": False,
            "cost_state": "not_measured_here",
            "note": NOT_MEASURED_HERE,
            "tolerance": None,
            "samples": None,
        }
        if not entry["format"] or not entry["intent"]:
            continue
        if not catalog.muxers_for(entry["format"]):
            continue
        if len(row.get("samples_s") or []) < MIN_SAMPLES:
            continue
        published.append({key: entry[key] for key in COST_ROW_KEYS})
    return published


def _row_codecs(row: dict) -> dict:
    """The codecs this conversion carries, and nothing for the kinds it does not.

    A kind the row does not carry is left out rather than published as null, so
    the answer has no null that needs a document-level explanation. Readers
    already treat a missing kind as absent: `codecs.get(kind)`.
    """

    return {kind: value for kind, value in (
        ("video", (row.get("params") or {}).get("video_codec")
         or (row.get("codecs") or {}).get("video")),
        ("audio", (row.get("params") or {}).get("audio_codec")
         or (row.get("codecs") or {}).get("audio")),
        ("subtitle", (row.get("params") or {}).get("subtitle_codec")
         or (row.get("codecs") or {}).get("subtitle")),
    ) if value}


def capabilities(catalog: Catalog, audit: dict | None, store: str | None = None) -> dict:
    """What this engine can do, and what each answer costs when measured."""

    audit = audit or {}
    generated_at = audit.get("recorded_at")
    rows = _audit_rows(audit)
    build = audit.get("build") or {}
    costs = []
    unmeasured = []
    unreachable: list[dict] = []
    writers = [name for name in getattr(catalog.inventory, "muxers", [])
               if catalog.encoder_candidates(name, "audio", limit=1)
               or catalog.encoder_candidates(name, "video", limit=1)
               or catalog.encoder_candidates(name, "subtitle", limit=1)]
    convertible = bool(writers)
    convert_reason = None if convertible else (
        "this build lists no muxer that has an encoder for any intent, so no "
        "conversion can be written at all")
    for row in rows:
        entry = {
            "operation": "convert",
            "format": row.get("extension") or None,
            "intent": row["intent"],
            "codecs": _row_codecs(row),
        }
        entry.update(_cost(row, generated_at))
        entry.update(_cost_state(entry))
        codecs = entry.get("codecs") or {}
        if any(codecs.get(kind) is None for kind in ("video", "audio",
                                                     "subtitle")):
            # A null codec is a statement about this conversion, not about the
            # engine: that stream is not part of it. It belongs on the entry
            # the reader is looking at, not in a document-level list of fields
            # that do not apply - such a list has to be true on every machine,
            # and on a machine that measured nothing there are no entries to
            # say it about.
            entry["note"] = (entry.get("note") or CODEC_ABSENT_REASON).strip()
        if not catalog.muxers_for(entry["format"] or ""):
            # A cost is a promise that the entry point can reach this target.
            # A row whose extension no muxer in this build answers to is a
            # number nobody can follow, so it is named, not published.
            unreachable.append(entry)
            continue
        if (entry["samples"]["value"] or 0) < MIN_SAMPLES:
            # A median of one observation is not a median. The row is named as
            # unmeasured, with the row's own words, rather than published as a
            # measured cost.
            unmeasured.append({
                "operation": "convert",
                "format": row.get("extension") or None,
                "intent": row["intent"],
                "reason": (row.get("detail") or
                           f"only {entry['samples']['value'] or 0} ok run(s) of "
                           f"{MIN_SAMPLES} needed, so no cost is published"),
            })
            continue
        # Same key order on every engine, so a reader finds a field where it
        # was last time.
        costs.append({key: entry[key] for key in COST_ROW_KEYS})
    # Rows whose extension no muxer in this build answers to are dropped from
    # the published table rather than named: the target is not supported here,
    # so it is not an operation whose cost is missing, it is not an operation
    # at all. The audit keeps the row; capabilities does not promise a number
    # the entry point cannot reach.
    # An expired cost is never handed out as a number. This engine can measure
    # again cheaply, so the answer withholds the value and says how to refresh.
    withheld = 0
    for entry in costs:
        if expired(entry["cost"]):
            entry["cost"] = stale(entry["cost"])
            withheld += 1
        entry["secondary_costs"] = [
            stale(envelope) if expired(envelope) else envelope
            for envelope in entry["secondary_costs"]]
        entry.update(_cost_state(entry))
    slowest = max((row.get("elapsed_s") or 0 for row in rows), default=0)
    # Nothing measured here is not nothing to report. A build whose table came
    # from another machine still knows what it can produce: the declared pairs
    # are the operation's identity, and each is published with its measurement
    # fields empty and explained rather than with another machine's numbers.
    declared = audit.get("declared_rows") or []
    # The measured rows and the declared pairs are MERGED, not chosen between.
    # A build that has measured one row has published a cost for that row and
    # still knows nothing about the other 128 pairs; dropping them because the
    # list is no longer empty deletes the declaration the moment it is used.
    # Keyed on the codecs as well: a declared pair can have more than one codec
    # variant - mxf declares video/mpeg2video+pcm, audio/pcm and video/dnxhd -
    # so a key of (format, intent) alone lets one measured variant delete the
    # others, which are working capabilities. It also collapses the vob/dvd
    # duplicates, which are the same choice declared twice.
    def _pair(row):
        return (row.get("format"), row.get("intent"),
                tuple(sorted((row.get("codecs") or {}).items())))

    measured_pairs = {_pair(row) for row in costs}
    declared_rows = [row for row in _unmeasured_rows(declared, catalog)
                     if _pair(row) not in measured_pairs]
    published = costs + declared_rows
    unmeasured_here = bool(declared_rows)
    return {
        "contract_version": CONTRACT_VERSION,
        "engine": ENGINE_ID,
        "version": __version__,
        # No timestamp at the top of this document. The measurement's time is
        # in the audit table and in every envelope's measured_at, where it
        # belongs to the number it dates; a clock at the root of the answer
        # cannot be told from a slow clock by a stability check, so it is
        # refused by name rather than judged case by case.
        # `live` says the volatile facts in this answer were refreshed from a
        # live source at call time. This engine declares no volatile facts -
        # live_volatile is empty - so there is nothing for the flag to be true
        # about and it is false on every call, whatever the caller asks for.
        "live": False,
        # available is about whether this build can do the operation at all,
        # not about whether a number has been measured for it yet: an engine
        # that says "cannot convert" because its table is empty sends the
        # reader looking for a missing binary that is right there. reason is
        # always present, and is null only when available is true.
        "operations": [
            {"id": "probe", "available": True, "reason": None},
            {"id": "convert", "available": convertible,
             "reason": convert_reason},
        ],
        "languages": None,
        "costs": published,
        # A list of measured rows has to name what is missing from it, or the
        # reader has to notice a gap by counting.
        "costs_not_measured": _costs_not_measured(rows) + unmeasured,
        "limits": {
            "max_concurrent_jobs": None,
            "max_input_bytes": None,
            "max_duration_seconds": None,
            # A caller's obligation, not a limit of the engine: the part file a
            # job writes is named from its job id, so two jobs running at once
            # must not share one, and an id that sanitises to the same string
            # counts as shared.
            "job_id_required": True,
        },
        "state": {
            "store": os.path.abspath(store) if store else None,
            "key": ENGINE_ID,
            "files": (
                {name: path for name, path in state_paths(store).items()
                 if name in ("capability", "audit", "measurements")}
                if store else {}
            ),
        },
        # This engine streams nothing while it works: a job writes one file and
        # reports progress, and a person waits for the file.
        "streaming": False,
        # It never translates: it carries a subtitle stream as it is, and a
        # language it cannot carry is refused, not translated.
        "translates": False,
        "cancellation": {
            "granularity": "job",
            "worst_case_ms": derived(
                int(CANCEL_GRACE_SECONDS * 1000), "ms",
                "the run loop sends terminate, waits up to "
                f"{CANCEL_GRACE_SECONDS:g} s for the process to exit, then kills "
                "it and reaps it, each wait bounded by the same grace, so the "
                "longest a cancellation can take is twice the grace before the "
                "run returns. The job writes to a part file and renames only on "
                "success, so a stopped run leaves a part file and never a "
                "truncated result under the target name. On Windows terminate "
                "is TerminateProcess, which a child cannot ignore, so the "
                "graceful phase does not exist there and the process is killed "
                "outright",
                generated_at or _now(), "one cancelled job", "run",
            ),
        },
        "remeasure": {
            "supported": True,
            # A code, not a sentence: contract 1.4 closes the list of fields
            # that may carry prose, and this one is not on it. The explanation
            # a person reads lives in the field that is on the list.
            "method": "audit",
            "note": "write one 0.4 s sample file of that format and kind with "
                    "the audited command and read it back, repeated "
                    "min_samples times because one reading is not a "
                    "measurement of a variable cost; Engine.measure_cost() "
                    "returns the median, range and sample count, and how long "
                    "the measurement took",
            "price_ms": derived(
                round(slowest * 1000 * MIN_SAMPLES, 3), "ms",
                f"{MIN_SAMPLES} times the slowest audit row: a re-measurement "
                "repeats one row's attempt min_samples times",
                generated_at, "one row", "audit",
            ),
        },
        "cost_rule": COST_RULE,
        "expiry_rule": EXPIRY_RULE,
        "verification_rule": VERIFICATION_RULE,
        "tolerance_rule": TOLERANCE_RULE,
        # A sentence is easy to write vaguely and impossible to check; a list
        # is not. Whoever knows the engine best has to write the negative.
        "does_not_establish": DOES_NOT_ESTABLISH,
        "min_samples": derived(
            MIN_SAMPLES, "runs",
            "policy: one reading is not a measurement of a variable cost, so "
            "three ok runs are required before a cost is called current",
            None, "contract", "contract", basis="policy",
        ),
        "refresh_after": derived(
            REFRESH_AFTER_DAYS, "days",
            "policy: a measured table describes one build at one time, so it is "
            "re-measured on each build and at most this old",
            None, "this build", "contract", basis="policy",
        ),
        "scope_excluded": [
            {"field": "costs.probe",
             "reason": "a probe writes no file, so it has no measured cost; it is "
                       "named in costs_not_measured with the reason"},
        ],
        "not_applicable": [
            *([not_applicable("costs[].cost",
                              "this build has published no cost: the table it "
                              "was given was measured on another build, so its "
                              "numbers describe that build; the first conversion "
                              "of a format measures that row here"),
               not_applicable("costs[].tolerance",
                              "a tolerance bounds the spread of a sample set "
                              "measured here, and nothing in these rows was"),
               not_applicable("costs[].samples",
                              "no sample was taken on this build, so these rows "
                              "carry no sample set")]
              if unmeasured_here else []),
            not_applicable("languages", TEXT_LANGUAGES_REASON),
            not_applicable("operations[].reason",
                           "a null reason means the operation is available; a "
                           "reason is carried only when it is not"),
            not_applicable("costs_not_measured[].format",
                           "a probe has no output format, so there is no format "
                           "to name"),
            # The path names the row that is actually null. The list holds the
            # probe first and then one row per unmeasured intent, and those carry
            # a real intent, so `[].intent` spoke for rows that publish a value -
            # which is the defect c24 reports ("the document publishes a value for
            # it in 3 of 4 rows"). The probe is always the first row: it is the
            # entry _costs_not_measured starts the list with.
            not_applicable("costs_not_measured[0].intent",
                           "the first row of costs_not_measured is the probe, and a "
                           "probe has no intent: it reads a file and writes none, so "
                           "there is no target intent to name"),
            *([not_applicable(
                "costs[].cost",
                f"{withheld} expired cost envelopes are reported as null, not as "
                "numbers; call Engine.measure_cost() to re-measure one row, "
                "which writes one sample file")]
              if withheld else []),
            not_applicable("limits.max_concurrent_jobs",
                           "the engine enforces no concurrency limit"),
            not_applicable("limits.max_input_bytes",
                           "the engine enforces no size limit"),
            not_applicable("limits.max_duration_seconds",
                           "the engine enforces no duration limit"),
        ],
    }


def routing(engine_id: str, eligible: bool, basis: str, cost: dict) -> dict:
    """Why a dispatcher may or may not route a job here, in its own words."""

    return {
        "engine_id": engine_id,
        "eligible": eligible,
        "basis": basis,
        "cost": cost,
    }


def routing_for(decision: dict, audit: dict | None, row: dict | None,
                rows_are_local: bool = True) -> dict:
    """The routing block for one decision, built from the row that backs it."""

    generated_at = (audit or {}).get("recorded_at")
    if not decision.get("ok"):
        return routing(ENGINE_ID, False, f"refused: {decision.get('refusal')}",
                       _cost({}, None))
    if row is None:
        return routing(ENGINE_ID, False, "no measured row backs this plan",
                       _cost({}, None))
    if not rows_are_local:
        return routing(
            ENGINE_ID, False,
            "the measured table came from a different build of this engine, so "
            "its rows do not describe the binary in use", _cost(row, generated_at))
    return routing(
        ENGINE_ID, True,
        f"audit row {row['muxer']}/{row['intent']} verified at {generated_at}",
        _cost(row, generated_at),
    )


def run_result(job: dict, decision: dict, routing_block: dict) -> dict:
    """The run result before anything happens: every key present."""

    return {
        "contract_version": CONTRACT_VERSION,
        "job_id": job.get("job_id"),
        "engine": ENGINE_ID,
        "operation": job.get("operation"),
        "status": "failed",
        "outputs": [],
        "metrics": {
            "wall_clock_seconds": None,
            "media_seconds": None,
            "speed": None,
            # Null unless this job paid to measure a row the table did not
            # already carry, which is the one cost a caller can be charged for
            # without asking.
            "measurement_seconds": None,
        },
        "warnings": [],
        "errors": [],
        "report": {"decision": decision},
        "not_applicable": [],
        "routing": routing_block,
    }


# The pinned version-1 decision document travels inside a run result. It is
# not walked with the contract's rules: it has its own schema and its own
# validation, and the walker delegates to that validation instead of trusting
# it. A new nested document has to be registered here deliberately, with its
# validator, or the walker rejects it.
DECISION_TOP_KEYS = ("schema", "ok", "intent", "input", "target", "command",
                     "codecs", "refusal", "detail", "warnings", "measured",
                     "engine")
DECISION_INPUT_KEYS = ("path", "usable", "status", "reason", "container",
                       "duration", "decoded_duration", "size_bytes", "detail",
                       "streams")
DECISION_STREAM_KINDS = ("audio", "video", "subtitle")
DECISION_AUDIO_KEYS = ("codec", "channels", "sample_rate", "language")
DECISION_VIDEO_KEYS = ("codec", "width", "height")
DECISION_SUBTITLE_KEYS = ("codec", "language")
DECISION_TARGET_KEYS = ("path", "extension", "containers")
DECISION_CODECS_KEYS = ("video", "audio", "subtitle")
DECISION_ENGINE_KEYS = ("build", "capability_generated_at", "audit_generated_at")


def validate_decision(document: dict) -> list[str]:
    """Check a version-1 decision document against its own pinned shape."""

    problems: list[str] = []
    if not isinstance(document, dict):
        return ["a decision is a dictionary"]
    if tuple(document) != DECISION_TOP_KEYS:
        problems.append(f"top-level keys are {tuple(document)}")
    if document.get("schema") != _decision_schema():
        problems.append(f"schema is {document.get('schema')!r}")
    input_block = document.get("input") or {}
    if tuple(input_block) != DECISION_INPUT_KEYS:
        problems.append(f"input keys are {tuple(input_block)}")
    streams = input_block.get("streams") or {}
    if tuple(streams) != DECISION_STREAM_KINDS:
        problems.append(f"stream kinds are {tuple(streams)}")
    for kind, expected in (("audio", DECISION_AUDIO_KEYS),
                           ("video", DECISION_VIDEO_KEYS),
                           ("subtitle", DECISION_SUBTITLE_KEYS)):
        block = streams.get(kind)
        if block is not None and tuple(block) != expected:
            problems.append(f"streams.{kind} keys are {tuple(block)}")
    if tuple(document.get("target") or {}) != DECISION_TARGET_KEYS:
        problems.append("target keys differ")
    if tuple(document.get("codecs") or {}) != DECISION_CODECS_KEYS:
        problems.append("codecs keys differ")
    if tuple(document.get("engine") or {}) != DECISION_ENGINE_KEYS:
        problems.append("engine keys differ")
    if document.get("ok") is False and not document.get("refusal"):
        problems.append("ok: false without a refusal")
    return problems


# The only paths allowed to carry a schema of their own. A schema-bearing dict
# anywhere else is a failure, not an exemption: otherwise any field could opt
# out of the contract by naming a schema.
EXEMPT_PATHS = ("report.decision",)

NESTED_SCHEMAS = {
    "formats-engine/decision/1": validate_decision,
}


def _decision_schema() -> str:
    """The pinned version-1 decision schema, read from where it is defined."""

    from .api import DECISION_SCHEMA

    return DECISION_SCHEMA


def progress_event(job_id: str | None, stage: str, done_us: int | None,
                   total_us: int | None, detail: str = "") -> dict:
    """One progress event, with every number in an envelope."""

    fraction = None
    if done_us is not None and total_us:
        fraction = round(min(1.0, done_us / total_us), 4)
    stamp = _now()
    return {
        "job_id": job_id,
        "stage": stage,
        "done": measured(done_us, "us", stamp, "one run", "FFmpeg progress"),
        "total": measured(total_us, "us", stamp, "one run", "probe duration"),
        "fraction": (
            derived(fraction, "ratio", "done / total of this run", stamp,
                    "one run", "FFmpeg progress")
            if fraction is not None else None
        ),
        "detail": detail,
    }
