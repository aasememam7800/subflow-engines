"""The settled contract, written once, as data.

Every check reads its field lists from here, so a change to the contract is a
change to one file and the report names the same field the contract names.

Sources: the contract Aasem settled (three engines, one interface), the TTS
CONTRACT.md, and formats-engine docs/CONTRACT.md. Where the three disagree,
the disagreement is a finding the gate reports; the lists below are the
settled contract, not any one engine's reading of it.

Contract 1.3, the floor: a document may carry fields the contract does not name.
The gate validates the fields it names, and it does not reject a name it does not
know - a gate that did would make the gate the contract, and an engine could not
describe itself without a gate release. The envelope and not_applicable rules
apply to every number and every null in the manifest and the capability answer,
wherever it sits, including inside a field the contract never named.

The run result is not walked the same way: nothing there inspects an extra field.
So a number an app is meant to read must live in a field the contract names. An
unnamed number is unreadable by definition, and a cost hidden in an extra field
is a cost nobody can act on.
"""

# the contract versions this gate knows how to judge. It is never used to judge an
# engine: the set is resolved from the layer or from --contract-versions, and this
# tuple is only what the gate itself implements, so a runtime ahead of it is a gate
# error (conformance/contract.py).
SUPPORTED_CONTRACT_VERSIONS = ("1.3", "1.4")
CONTRACT_VERSION = SUPPORTED_CONTRACT_VERSIONS[-1]
GATE_VERSION = "1.4.19"

# --- manifest --------------------------------------------------------------
MANIFEST_REQUIRED = (
    "contract_version", "id", "name", "version", "build", "shipped_paths",
    "live_volatile",
    "kind", "operations",
    "accepts", "produces", "languages", "resources", "licence", "providers",
    "limits", "not_applicable", "entry", "expiry_rule", "cost_rule",
    "min_samples", "verification_rule", "does_not_establish",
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
# contract 1.3: `primary` says which file in a slot the app reads. A slot is
# (kind, language); a second file there is an alternate format of the primary.
OUTPUT_REQUIRED = ("kind", "path", "size_bytes", "format", "language", "verified",
                   "primary", "checks")
# contract 1.3: optional on an output, and judged when present. It names the path
# of the primary of the same slot, so an app holding the alternate can find the
# file to read without reconstructing the slot.
OUTPUT_OPTIONAL = ("alternate_of",)
ERROR_REQUIRED = ("code", "detail")
STATUSES = ("ok", "failed", "cancelled")

# contract v1.3 R6/R7: outputs[] are files. These are the produced kinds that are
# files; anything else (a decision, a report document) travels inside the result.
# A kind outside this tuple is not a file output at all, whatever the manifest
# declares: an app handed a file it has no renderer for is the defect.
FILE_KINDS = ("text", "structured", "audio", "video", "subtitles", "image")

# --- envelopes -------------------------------------------------------------
ENVELOPE_REQUIRED = ("value", "unit", "basis", "measured_at", "sample",
                     "source", "derived_from")
# contract v1.3 R1: a policy number names its rule in derived_from, exactly as a
# derived one names its inputs
BASIS_ALLOWED = ("measured", "derived", "policy")
# a measured envelope must say what was measured and where; a derived one must
# name the measured numbers it came from (formats CONTRACT rule 1)
MEASURED_REQUIRES = ("sample", "source")
DERIVED_REQUIRES = ("derived_from",)

# --- cost rule -------------------------------------------------------------
TOLERANCE_FRACTION = 0.5
# contract 1.3.3: a tolerance may be larger than half the spread only with a rule,
# and never more than this many times the spread: the samples would be the problem.
TOLERANCE_CAP_FACTOR = 10
DEFAULT_MIN_SAMPLES = 3
# contract 1.3: the floor is the contract's, not the engine's. An engine may
# declare a higher min_samples; it may not lower the floor under a measured cost.
MIN_SAMPLES_FLOOR = 3
TOLERANCE_ABS_TOLERANCE = 0.051  # rounding: engines round to 1 decimal

# --- the job a harness sends ----------------------------------------------
# contract v1.3: one shape, a list of {kind, path}. A mapping is not the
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


# --- contract 1.4 ----------------------------------------------------------
# `name` is an identifier the app keys its own words on. Grammar, length, case and
# reserved words are the whole specification; see CONTRACT-1.4.md section 1.
NAME_PATTERN = r"^[a-z][a-z0-9]*(-[a-z0-9]+)*$"
NAME_MIN, NAME_MAX = 2, 40
NAME_RESERVED = ("engine", "unknown", "none", "null", "true", "false", "default",
                 "conformance", "fixture")
# `build` is <version>+<12 hex> over the packed tree; see CONTRACT-1.4.md section 4.
BUILD_PATTERN = r"^(?P<version>.+)\+(?P<digest>[0-9a-f]{12})$"
# Excluded by directory name at any depth: tooling artefacts, never shipped files.
# `.cache` stays here in 1.4.18. Taking it out makes it a hash entry, and two existing
# mutation cases (c08-writes-beside-code, c08-writes-at-import) then fail c21 as well as
# c08 - a cache written during a run would move the build id. Whether its PRESENCE is a
# finding is a separate question, recorded in GATE-ARCHIVE.txt as open.
BUILD_EXCLUDED_DIRS = ("__pycache__", ".git", ".cache")
# Excluded by PATH RELATIVE TO THE PACKAGE ROOT, not by bare name. 1.4.17 compared the
# basename, so any manifest.json at any depth vanished from the hash; 1.4.18 keeps the
# exclusion for the package's own manifest and hashes every other file that ships.
BUILD_EXCLUDED_FILES = ("manifest.json",)
# the closed free-text list; see CONTRACT-1.4.md section 3.
FREE_TEXT_FILE = "free_text.json"
FREE_TEXT_MIN_WORDS = 3
