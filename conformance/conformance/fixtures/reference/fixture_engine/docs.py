"""The two documents, generated from the code and the measured sample set."""
from __future__ import annotations

import copy
import datetime
import hashlib
import os

from . import const, spec

NOT_APPLICABLE_MANIFEST = [
    {"field": "providers", "reason": "this engine calls no external provider"},
    {"field": "accepts[0].codecs",
     "reason": "this engine reads text, not media streams, so it accepts no codecs"},
    {"field": "limits.max_minutes",
     "reason": "the fixture does not limit input length; the caller does"},
]
NOT_APPLICABLE_CAPABILITIES = [
    {"field": "costs[0].codecs",
     "reason": "this row converts text, so no media stream is involved"},
    {"field": "limits.max_minutes",
     "reason": "the fixture does not limit input length; the caller does"},
]

# contract v1.3: cost_rule is the sentence a person reads. The numbers behind it
# are sibling envelopes at the top level, never inside it.
COST_RULE = ("value is the median of the ok runs in the sample set, range is their "
             "min and max, tolerance is half that spread, an expired envelope is "
             "never used as a number")
MIN_SAMPLES = spec.derived(spec.MIN_SAMPLES, "ok runs",
                           ["a range is not established from fewer ok runs"])


def _sample_values(state: dict) -> list:
    row = ((state.get("costs") or {}).get("transform") or {}).get("txt") or {}
    return list(row.get("values") or [])


def _root() -> str:
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _shipped_paths() -> list:
    """The files this package ships, as CONTRACT-1.4.md section 4 defines the set."""
    root = _root()
    found = []
    for base, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs
                         if d not in ("__pycache__", ".git", ".cache"))
        for name in sorted(files):
            if name.endswith(".pyc") or name == "manifest.json":
                continue
            found.append(os.path.relpath(os.path.join(base, name), root)
                         .replace(os.sep, "/"))
    return sorted(found)


def _tree_build(version: str) -> str:
    """<version>+<12 hex> over this engine's tree, as CONTRACT-1.4.md section 4 says."""
    root = _root()
    lines = []
    for rel in _shipped_paths():
        with open(os.path.join(root, rel), "rb") as handle:
            lines.append((rel, hashlib.sha256(handle.read()).hexdigest()))
    lines.sort(key=lambda row: row[0])
    # every line ends with \n including the last, and the sha256 is over those bytes
    blob = "".join(f"{digest}  {rel}\n" for rel, digest in lines)
    return f"{version}+{hashlib.sha256(blob.encode('utf-8')).hexdigest()[:12]}"


def manifest() -> dict:
    doc = {
        "contract_version": "1.4",
        "live_volatile": [],
        "build": _tree_build(spec.version()),
        "shipped_paths": _shipped_paths(),
        "id": const.ID,
        "name": const.NAME,
        "version": spec.version(),
        "kind": const.KIND,
        "operations": [{"id": "transform", "accepts": ["text"], "produces": ["text"]}],
        "accepts": [{"kind": "text", "formats": ["txt"],
                     "encodings": ["utf-8", "utf-16"],
                     "codecs": None, "text_languages": ["en"]}],
        "produces": [{"kind": "text", "formats": ["txt"]}],
        "languages": [{"tag": "en", "name": "English", "proven": True}],
        "resources": {
            "cpu_cores": spec.policy(
                1, "cores", ["synthesis and rendering run sequentially in one "
                             "process, so one core is the ceiling by rule"]),
            "ram_mb": spec.measured(40, "MB", "one 2 kB text job, peak RSS",
                                    "file:measurements.json#ram-mb"),
            "disk_mb_per_minute": spec.measured(0.5, "MB/min", "one job's output",
                                                "file:measurements.json#disk-per-minute"),
            "network": False,
            "gpu": False,
            "external_binaries": [],
        },
        "licence": {"id": "proprietary", "path": "LICENSE"},
        "providers": None,
        "limits": {"max_parallel": spec.measured(1, "concurrent jobs", "one process",
                                                "file:measurements.json#max-parallel"),
                   "max_minutes": None},
        "cancellation": {"granularity": "between_units",
                         "worst_case_ms": spec.derived(
                             200, "ms", ["cancel is checked between units"])},
        "expiry_rule": "90 days or an engine version change, whichever comes first",
        "cost_rule": COST_RULE,
        "min_samples": MIN_SAMPLES,
        "not_applicable": copy.deepcopy(NOT_APPLICABLE_MANIFEST),
        "scope_excluded": [{"field": "images",
                            "reason": "this engine handles text only; it has no "
                                      "concept of an image"}],
        "entry": {"module": "fixture_engine", "factory": "engine"},
        "verification_rule": ("verified is true when the file read back carries the "
                              "digest and the byte count of the bytes written, "
                              "recomputed from the file on disk"),
        "does_not_establish": [
            "that the transformation was right: a file that reads back is a file that "
            "was written, not a file that was written correctly",
            "that the output is the one the caller wanted: the gate's job is not this "
            "engine's input",
        ],
        "streaming": False,
        "translates": False,
    }
    return doc


def audit_table(state: dict | None = None) -> dict:
    """The table of measurements, saying which machine measured each row.

    Two identities live in this document and neither is the package build: the
    machine rendering it, at build.identity, and the machine that measured a row,
    at measured_on. A row stamped with one and published under the other is the
    state c25 exists to catch, so the conformant fixture has to carry both.
    """
    values = _sample_values(state or {})
    return {
        "schema": "fixture-engine/audit/1",
        "build": {"identity": const.HOST_IDENTITY},
        "recorded_at": spec.BUILD_DAY + "T04:05:00+00:00",
        "results": [
            {"format": "txt",
             "intent": "text",
             "status": "verified",
             "measured_by": "gate fixture",
             "measured_on": const.HOST_IDENTITY,
             "attempts": len(values),
             "elapsed_s": 0.02,
             "recorded_at": spec.BUILD_DAY + "T04:05:00+00:00"},
        ],
    }


def capabilities(state: dict | None = None, store: str | None = None) -> dict:
    state = state or {}
    return {
        "contract_version": "1.4",
        "engine": const.ID,
        "version": spec.version(),
        "live": False,
        "operations": [{"id": "transform", "available": True, "languages": ["en"]}],
        "languages": [{"tag": "en", "name": "English", "proven": True}],
        "costs": [spec.cost_entry(_sample_values(state))],
        "limits": {"max_parallel": spec.measured(1, "concurrent jobs", "one process",
                                                 "file:measurements.json#max-parallel"),
                   "max_minutes": None},
        "state": {"store": store or state.get("store") or "fixture-state",
                  "key": const.ID,
                  # every file this engine keeps, declared: the audit table is a
                  # measurement table, and c25 reads it through this declaration
                  # rather than guessing where an engine keeps its numbers
                  "files": {"state": os.path.join(store or "fixture-state",
                                                  "engine-state.json"),
                            "audit": os.path.join(store or "fixture-state",
                                                  "audit.json")}},
        "streaming": False,
        "translates": False,
        "cancellation": {"granularity": "between_units",
                         "worst_case_ms": spec.derived(
                             200, "ms", ["cancel is checked between units"])},
        # the window its own envelopes carry: a fixture that declares one window
        # and dates its numbers to another is the defect c23 reports
        "refresh_after": spec.derived(spec.ENVELOPE_DAYS, "days",
                                      ["a measured number stays usable for the envelope window"]),
        "not_applicable": copy.deepcopy(NOT_APPLICABLE_CAPABILITIES),
        "scope_excluded": [{"field": "images",
                            "reason": "this engine handles text only; it has no "
                                      "concept of an image"}],
        "cost_rule": COST_RULE,
        "min_samples": MIN_SAMPLES,
    }
