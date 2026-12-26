"""The settled contract, written once, as data.

Every check reads its field lists from here, so a change to the contract is a
change to one file and the report names the same field the contract names.

Sources: the contract Aasem settled (three engines, one interface), the TTS
CONTRACT.md, and formats-engine docs/CONTRACT.md. Where the three disagree,
the disagreement is a finding the gate reports; the lists below are the
settled contract, not any one engine's reading of it.
"""

CONTRACT_VERSION = "1.2"
GATE_VERSION = "1.2.1"

# --- manifest --------------------------------------------------------------
MANIFEST_REQUIRED = (
    "contract_version", "id", "name", "version", "kind", "operations",
    "accepts", "produces", "languages", "resources", "licence", "providers",
    "limits", "not_applicable", "entry", "expiry_rule", "cost_rule",
    "min_samples",
)
OPERATION_REQUIRED = ("id", "accepts", "produces")
ACCEPT_REQUIRED = ("kind", "formats", "encodings", "text_languages")
PRODUCE_REQUIRED = ("kind", "formats")
RESOURCE_REQUIRED = ("cpu_cores", "ram_mb", "disk_mb_per_minute", "network",
                     "gpu", "external_binaries")
LICENCE_REQUIRED = ("id", "path")
ENTRY_REQUIRED = ("module", "factory")

# --- capabilities ----------------------------------------------------------
CAPABILITY_REQUIRED = (
    "contract_version", "engine", "version", "generated_at", "live",
    "operations", "languages", "costs", "limits", "state", "streaming",
    "translates", "cancellation", "refresh_after", "not_applicable",
    "cost_rule", "min_samples",
)
COST_ROW_REQUIRED = ("operation", "format", "intent", "codecs", "cost",
                     "expired", "usable", "cost_state", "note", "tolerance",
                     "samples")
COST_ENVELOPE_REQUIRED = ("value", "unit", "basis", "measured_at", "sample",
                          "source", "derived_from", "expires_at", "range")
STATE_REQUIRED = ("store", "key", "files")
CANCELLATION_REQUIRED = ("granularity", "worst_case_ms")

# --- run -------------------------------------------------------------------
RUN_REQUIRED = ("contract_version", "job_id", "engine", "operation", "status",
                "outputs", "metrics", "warnings", "errors", "report",
                "not_applicable", "routing")
# R6: size_bytes is a plain integer the gate can check against the file itself;
# a number it cannot check needs an envelope
# contract 1.2: `primary` says which file in a slot the app reads. A slot is
# (kind, language); a second file there is an alternate format of the primary.
OUTPUT_REQUIRED = ("kind", "path", "size_bytes", "format", "language", "verified",
                   "primary")
ERROR_REQUIRED = ("code", "detail")
STATUSES = ("ok", "failed", "cancelled")

# contract v1.2 R6/R7: outputs[] are files. These are the produced kinds that are
# files; anything else (a decision, a report document) travels inside the result.
# A kind outside this tuple is not a file output at all, whatever the manifest
# declares: an app handed a file it has no renderer for is the defect.
FILE_KINDS = ("text", "structured", "audio", "video", "subtitles", "image")

# --- envelopes -------------------------------------------------------------
ENVELOPE_REQUIRED = ("value", "unit", "basis", "measured_at", "sample",
                     "source", "derived_from")
# contract v1.2 R1: a policy number names its rule in derived_from, exactly as a
# derived one names its inputs
BASIS_ALLOWED = ("measured", "derived", "policy")
# a measured envelope must say what was measured and where; a derived one must
# name the measured numbers it came from (formats CONTRACT rule 1)
MEASURED_REQUIRES = ("sample", "source")
DERIVED_REQUIRES = ("derived_from",)

# --- cost rule -------------------------------------------------------------
TOLERANCE_FRACTION = 0.5
DEFAULT_MIN_SAMPLES = 3
TOLERANCE_ABS_TOLERANCE = 0.051  # rounding: engines round to 1 decimal

# --- the job a harness sends ----------------------------------------------
# contract v1.2: one shape, a list of {kind, path}. A mapping is not the
# declared shape, and an engine must refuse it by name rather than guess.
INPUT_SHAPE = "list of {kind, path}"
INPUT_REQUIRED = ("kind", "path")

# --- registered nested schemas --------------------------------------------
# A nested document that carries its own schema is exempt from the envelope
# walk only if it appears here, and then it is validated against this entry
# rather than trusted. Keys are the exact schema strings an engine may use.
REGISTERED_SCHEMAS = {
    "formats-engine/decision/1": {
        "owner": "formats-engine",
        "version": "1",
        "doc": "the engine's own measured answer, described in docs/API.md",
        # the run result wraps it: report = {schema, decision}
        "at": "decision",
        "required": ["schema", "ok", "intent", "input", "target", "command",
                     "codecs", "refusal", "detail", "warnings", "measured",
                     "engine"],
        "types": {"schema": str, "ok": bool, "warnings": list, "measured": bool},
    },
    "conformance-fixture/decision/1": {
        "owner": "conformance fixture engine",
        "version": "1",
        "doc": "the reference fixture's decision document, used to prove the "
               "exemption path works and is validated",
        "required": ["schema", "ok", "detail"],
        "types": {"schema": str, "ok": bool, "detail": str},
    },
}

# keys whose value is an identifier rather than a measurement: a version string
# or number is not a figure the contract measures, so the envelope walk skips it
# (check 2 still requires it present and identical across the engines)
IDENTIFIER_KEYS = ("contract_version",)
