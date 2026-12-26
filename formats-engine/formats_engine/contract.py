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

CONTRACT_VERSION = "1.0"
ENGINE_ID = "formats-engine"
ENGINE_NAME = "Formats compatibility engine"
ENGINE_KIND = "formats"

# Measurements go stale: a table describes one build at one time. The app is
# told when to re-measure rather than left to guess.
REFRESH_AFTER_DAYS = 30

# The key sets. A conformance test can check any engine's documents against
# these lists instead of each reader inventing its own.
ENVELOPE_KEYS = ("value", "unit", "basis", "measured_at", "sample", "source",
                 "derived_from", "expires_at")
MANIFEST_KEYS = ("contract_version", "id", "name", "version", "kind",
                 "operations", "accepts", "produces", "languages", "resources",
                 "licence", "providers", "limits", "not_applicable", "entry")
OPERATION_KEYS = ("id", "accepts", "produces")
ACCEPT_KEYS = ("kind", "formats", "encodings", "text_languages")
PRODUCE_KEYS = ("kind", "formats")
RESOURCE_KEYS = ("cpu_cores", "ram_mb", "disk_mb_per_minute", "network", "gpu",
                 "external_binaries")
LICENCE_KEYS = ("id", "path")
ENTRY_KEYS = ("module", "factory")
CAPABILITY_KEYS = ("contract_version", "engine", "version", "generated_at",
                   "live", "operations", "languages", "costs", "limits", "state",
                   "streaming", "translates", "cancellation", "refresh_after",
                   "not_applicable")
CAPABILITY_OPERATION_KEYS = ("id", "available")
COST_ROW_KEYS = ("operation", "format", "intent", "encodings", "cost")
COST_KEYS = ("wall_clock_seconds", "output_bytes", "seconds_per_megabyte")
STATE_KEYS = ("store", "key", "files")
CANCELLATION_KEYS = ("granularity", "worst_case_ms")
RUN_JOB_KEYS = ("job_id", "engine", "operation", "inputs", "options", "outputs_dir")
RUN_INPUT_KEYS = ("kind", "path")
RUN_OPTION_KEYS = ("intent", "target_format", "target_path", "deep")
RUN_KEYS = ("contract_version", "job_id", "engine", "operation", "status",
            "outputs", "metrics", "warnings", "errors", "report",
            "not_applicable", "routing")
OUTPUT_KEYS = ("kind", "path", "bytes", "format", "language", "verified")
METRIC_KEYS = ("wall_clock_seconds", "media_seconds", "speed")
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


def measured(value, unit: str, measured_at: str | None, sample: str,
             source: str) -> dict:
    """A number this build measured: what, on what sample, where, and until when."""

    return {
        "value": value,
        "unit": unit,
        "basis": "measured",
        "measured_at": measured_at,
        "sample": sample,
        "source": source,
        "derived_from": None,
        "expires_at": _expiry(measured_at),
    }


def derived(value, unit: str, derived_from: str, measured_at: str | None,
            sample: str, source: str) -> dict:
    """A number computed from measured numbers, naming them and their date."""

    return {
        "value": value,
        "unit": unit,
        "basis": "derived",
        "measured_at": measured_at,
        "sample": sample,
        "source": source,
        "derived_from": derived_from,
        "expires_at": _expiry(measured_at),
    }


def not_applicable(field: str, reason: str) -> dict:
    return {"field": field, "reason": reason}


def state_paths(state_dir: str) -> dict:
    """Where this engine keeps its measured tables in the shared store.

    One store, keyed by engine id: the app decides where it lives, and no
    engine writes a configuration file of its own.
    """

    root = os.path.join(state_dir, ENGINE_ID)
    return {
        "capability": os.path.join(root, "capability.json"),
        "audit": os.path.join(root, "audit.json"),
        "report": os.path.join(root, "capability-report.md"),
        "csv": os.path.join(root, "audit.csv"),
    }


def _audit_rows(audit: dict | None) -> list[dict]:
    return [row for row in (audit or {}).get("results", [])
            if row.get("status") == "verified"]


def manifest(catalog: Catalog, audit: dict | None) -> dict:
    """What this engine is, generated from the code and the measured table."""

    audit = audit or {}
    generated_at = audit.get("generated_at")
    rows = _audit_rows(audit)
    largest = max((row.get("output_bytes") or 0 for row in rows), default=0)
    # The audit writes its samples in 0.4 s of media; the disk a real file
    # needs scales with its length, which is what this states.
    disk_per_minute = round(largest / 0.4 * 60 / 1_000_000, 3) if largest else None
    sample = "verified audit rows, 0.4 s synthetic sources"
    return {
        "contract_version": CONTRACT_VERSION,
        "id": ENGINE_ID,
        "name": ENGINE_NAME,
        "version": __version__,
        "kind": ENGINE_KIND,
        "operations": [
            {"id": "probe", "accepts": ["media"], "produces": ["decision"]},
            {"id": "convert", "accepts": ["media"], "produces": ["media", "report"]},
        ],
        "accepts": [
            {
                "kind": "media",
                "formats": sorted(catalog.read_extensions),
                "encodings": sorted(catalog.inventory.decoder_names("audio")
                                    | catalog.inventory.decoder_names("video")),
                "text_languages": None,
            }
        ],
        "produces": [
            {"kind": "media", "formats": sorted(catalog.write_extensions)},
            {"kind": "report", "formats": ["json"]},
        ],
        # This engine handles no text at all: it answers with codes and a
        # developer detail string, and the app owns every word a person reads.
        "languages": None,
        "resources": {
            "cpu_cores": None,
            "ram_mb": None,
            "disk_mb_per_minute": (
                derived(disk_per_minute, "MB/minute",
                        f"largest verified row: output_bytes / 0.4 s * 60 over "
                        f"{len(rows)} rows",
                        generated_at, sample, "audit rows")
                if disk_per_minute is not None else None
            ),
            "network": False,
            "gpu": False,
            "external_binaries": ["ffmpeg", "ffprobe"],
        },
        # The package ships no licence file; the owner decides and fills this in.
        "licence": {"id": "none-declared", "path": None},
        "providers": None,
        "limits": {
            "max_concurrent_jobs": None,
            "max_input_bytes": None,
            "max_duration_seconds": None,
        },
        "not_applicable": [item for item in [
            not_applicable("accepts[0].text_languages",
                           "this engine takes media streams, not text"),
            not_applicable("languages",
                           "the engine ships no user-facing strings; it answers "
                           "with codes, and the app renders every sentence"),
            not_applicable("resources.cpu_cores",
                           "FFmpeg chooses its own thread count per job; this "
                           "engine does not measure cores"),
            not_applicable("resources.ram_mb",
                           "memory use is FFmpeg's, per codec and input; this "
                           "engine does not measure it"),
            not_applicable("resources.disk_mb_per_minute",
                           "no verified audit row, so nothing to derive it from")
            if disk_per_minute is None else None,
            not_applicable("licence.path",
                           "the package ships no licence file"),
            not_applicable("providers",
                           "this engine has no provider accounts; it measures "
                           "one local FFmpeg build"),
            not_applicable("limits.max_concurrent_jobs",
                           "the engine enforces no concurrency limit; the caller "
                           "decides how many jobs to run"),
            not_applicable("limits.max_input_bytes",
                           "the engine enforces no size limit; the filesystem does"),
            not_applicable("limits.max_duration_seconds",
                           "the engine enforces no duration limit; the caller's "
                           "timeout does"),
        ] if item is not None],
        "entry": {"module": "formats_engine.api", "factory": "Engine.load"},
    }


def _cost(row: dict, generated_at: str | None) -> dict:
    seconds = row.get("elapsed_s")
    size = row.get("output_bytes")
    if row.get("muxer") and row.get("intent"):
        sample = f"audit row {row['muxer']}/{row['intent']}, 0.4 s synthetic source"
    else:
        sample = "no measured row: this plan has no cost"
    per_megabyte = None
    if seconds and size:
        per_megabyte = round(seconds / (size / 1_000_000), 6)
    return {
        "wall_clock_seconds": measured(seconds, "s", generated_at, sample,
                                       "audit rows"),
        "output_bytes": measured(size, "bytes", generated_at, sample,
                                 "audit rows"),
        "seconds_per_megabyte": (
            derived(per_megabyte, "s/MB",
                    "wall_clock_seconds / (output_bytes / 1000000) of the same row",
                    generated_at, sample, "audit rows")
            if per_megabyte is not None else None
        ),
    }


def capabilities(catalog: Catalog, audit: dict | None, store: str | None = None) -> dict:
    """What this engine can do, and what each answer costs when measured."""

    audit = audit or {}
    generated_at = audit.get("generated_at")
    rows = _audit_rows(audit)
    build = audit.get("build") or {}
    live = bool(build.get("version")) and build.get("version") == catalog.binaries.version
    costs = []
    for row in rows:
        costs.append({
            "operation": "convert",
            "format": row.get("extension") or None,
            "intent": row["intent"],
            "encodings": {
                "video": (row.get("params") or {}).get("video_codec")
                or (row.get("codecs") or {}).get("video"),
                "audio": (row.get("params") or {}).get("audio_codec")
                or (row.get("codecs") or {}).get("audio"),
                "subtitle": (row.get("params") or {}).get("subtitle_codec")
                or (row.get("codecs") or {}).get("subtitle"),
            },
            "cost": _cost(row, generated_at),
        })
    return {
        "contract_version": CONTRACT_VERSION,
        "engine": ENGINE_ID,
        "version": __version__,
        "generated_at": generated_at,
        "live": live,
        "operations": [
            {"id": "probe", "available": True},
            {"id": "convert", "available": bool(rows)},
        ],
        "languages": None,
        "costs": costs,
        "limits": {
            "max_concurrent_jobs": None,
            "max_input_bytes": None,
            "max_duration_seconds": None,
        },
        "state": {
            "store": store or "data",
            "key": ENGINE_ID,
            "files": {
                "capability": f"{store or 'data'}/{ENGINE_ID}/capability.json",
                "audit": f"{store or 'data'}/{ENGINE_ID}/audit.json",
            },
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
                5000, "ms",
                "the run loop terminates FFmpeg and waits up to 5 s for it to "
                "exit before reporting cancelled",
                generated_at or _now(), "one cancelled job", "run loop",
            ),
        },
        "refresh_after": derived(
            REFRESH_AFTER_DAYS, "days",
            "policy: a measured table describes one build at one time, so it is "
            "re-measured on each build and at most this old",
            generated_at, "this build", "contract policy",
        ),
        "not_applicable": [
            not_applicable("languages",
                           "the engine ships no user-facing strings; it answers "
                           "with codes"),
            not_applicable("costs.probe",
                           "the audit measures conversions, not probes; a probe's "
                           "cost is not measured yet"),
            not_applicable("costs[].encodings",
                           "a null encoding means that stream is not part of that "
                           "conversion, not that the engine cannot carry it"),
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


def routing_for(decision: dict, audit: dict | None, row: dict | None) -> dict:
    """The routing block for one decision, built from the row that backs it."""

    generated_at = (audit or {}).get("generated_at")
    if not decision.get("ok"):
        return routing(ENGINE_ID, False, f"refused: {decision.get('refusal')}",
                       _cost({}, None))
    if row is None:
        return routing(ENGINE_ID, False, "no measured row backs this plan",
                       _cost({}, None))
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
        },
        "warnings": [],
        "errors": [],
        "report": {"schema": _decision_schema(), "decision": decision},
        "not_applicable": [],
        "routing": routing_block,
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
