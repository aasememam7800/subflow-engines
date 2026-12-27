"""The error vocabulary of the link layer.

Every failure the app can see is an `EngineLinkError` with a stable `code`, so
the app branches on the code and renders the sentence from its own table. No
engine exception reaches the app: an engine that raises is a failed load or a
failed job, with the engine's own words kept in `detail` as evidence.
"""

from __future__ import annotations


class EngineLinkError(RuntimeError):
    """A failure with a code the app can branch on.

    `source` says whose words `detail` is: `layer` for the layer's own account,
    `engine` when it is the engine's message (its exception, its import error).
    An app that shows the detail has to attribute it, so the distinction travels
    with the error instead of being guessed at the sentence.
    """

    code = "engine_link_error"

    def __init__(self, detail: str, code: str | None = None, source: str = "layer",
                 **fields):
        super().__init__(detail)
        self.detail = detail
        self.source = source
        if code:
            self.code = code
        self.fields = dict(fields)

    def as_error(self) -> dict:
        return {"code": self.code, "detail": self.detail, "source": self.source,
                **self.fields}


# -- loading ---------------------------------------------------------------
MISSING_DIRECTORY = "engine_missing"
NO_MANIFEST = "manifest_missing"
MANIFEST_UNREADABLE = "manifest_unreadable"
MANIFEST_INVALID = "manifest_invalid"
ENTRY_MISSING = "entry_missing"
ENTRY_UNIMPORTABLE = "entry_unimportable"
FACTORY_FAILED = "factory_failed"
MANIFEST_DISAGREES = "manifest_disagrees"
CONTRACT_VERSION = "contract_version_unsupported"

# -- state -----------------------------------------------------------------
STATE_ROOT_MISSING = "state_root_missing"
STATE_NOT_WRITABLE = "state_not_writable"
STATE_INSIDE_ENGINE = "state_inside_engine"
# A state root inside the layer's own package: writing beside the layer's code
# is the same mistake as writing beside an engine's, with a smaller blast radius,
# and it puts run state where a commit can pick it up.
STATE_INSIDE_PACKAGE = "state_inside_package"
STATE_LOCKED = "state_locked"

# -- capability ------------------------------------------------------------
CAPABILITY_FAILED = "capability_failed"
CAPABILITY_MISMATCH = "capability_mismatch"

# -- routing ---------------------------------------------------------------
NO_ENGINE = "no_engine"
ENGINE_INELIGIBLE = "engine_ineligible"

# -- jobs ------------------------------------------------------------------
PLAN_INVALID = "plan_invalid"
# A request-level problem, not a malformed Plan: two inputs that resolve to one
# kind, which the contract cannot name.
INPUTS_COLLIDE = "inputs_collide"
WORKSPACE_EXISTS = "workspace_exists"
# A caller-supplied job id that is not a plain name. The id travels to the engine,
# where it can become a filename, so a path separator or a leading dot is refused
# here rather than trusted to the engine to refuse.
JOB_ID_UNSAFE = "job_id_unsafe"
RUN_RAISED = "run_raised"
RUN_TIMED_OUT = "run_timed_out"
RUN_TIMEOUT_INVALID = "run_timeout_invalid"
RUN_CANCELLED = "run_cancelled"
RUN_DIED = "run_died"
ENGINE_CHANGED = "engine_changed"
RESULT_INVALID = "result_invalid"
RESULT_DOCUMENT_MISSING = "result_document_missing"
OUTPUT_MISSING = "output_missing"
OUTPUT_OUTSIDE_WORKSPACE = "output_outside_workspace"
OUTPUT_KIND_UNKNOWN = "output_kind_unknown"
OUTPUT_KIND_MISSING = "output_kind_missing"
OUTPUT_NOT_REGULAR = "output_not_regular_file"
# Four conditions that used to share one code and one sentence, so a log could
# not say which had happened and four measurements could not settle it:
OUTPUT_SIZE_CHANGED = "output_size_changed"          # the bytes read are not the size at the name
OUTPUT_IDENTITY_CHANGED = "output_identity_changed"  # the name now points at another file
OUTPUT_DIGEST_CHANGED = "output_digest_changed"      # no index to compare; the second read differs
OUTPUT_NAME_UNCHECKED = "output_name_unchecked"      # the name could not be checked again
OUTPUT_NEVER_SETTLED = "output_never_settled"        # it changed on every bounded re-read
# The name could not be read a second time, so the layer cannot say whether the
# file is the one it read. Not the same finding as a replacement it detected, and
# not the same thing to a person: one is a file that changed, the other is a file
# the layer was kept out of - a scanner holding it, a permission, a lock.
OUTPUT_NAME_UNREADABLE = "output_name_unreadable"
OUTPUT_NO_READBACK = "output_no_readback"
OUTPUT_VERIFIED_NOT_BOOLEAN = "output_verified_not_boolean"
OUTPUT_CONTENT = "output_content_unreadable"
SLOT_NO_PRIMARY = "slot_no_primary"
SLOT_TWO_PRIMARIES = "slot_two_primaries"
SLOT_DUPLICATE_FORMAT = "slot_duplicate_format"
SLOT_PRIMARY_TYPE = "slot_primary_not_boolean"
# A file output whose kind is not one of contract 1.2's six. Named for the case
# that found it, kept as the same code for the whole family.
OUTPUT_KIND_NOT_A_FILE_KIND = "output_kind_not_a_file_kind"
REPORT_AS_FILE = OUTPUT_KIND_NOT_A_FILE_KIND
OUTPUT_SIZE_MISMATCH = "output_size_mismatch"
EMPTY_RESULT = "empty_result"


def shown_path(value: object) -> str:
    """A path as a person reads it: quoted, and without repr's escapes.

    `repr` doubles every backslash on Windows, so a sentence built with it showed
    `'C:\\Users\\aasem\\state'` to someone who had typed that path and knew it
    had one backslash in each place. The quoting is worth keeping - a path with
    spaces is unreadable bare - so this quotes without escaping backslashes.

    Three rules, and nothing else changes the value:

    - the quote character is the one that does not occur in the path, preferring
      the single quote; when both occur, single quotes are used and every single
      quote inside is doubled;
    - control characters are escaped (`\\n`, `\\t`, `\\r`, and `\\xNN` for the rest of
      C0), because a newline inside a sentence makes the sentence lie about its own
      shape and must not arrive raw;
    - backslashes are never touched. Doubling one was the defect this function
      exists to fix, and it must not come back under another name.
    """

    text = "".join(_escape_control(character) for character in str(value))
    if "'" not in text:
        return "'" + text + "'"
    if '"' not in text:
        return '"' + text + '"'
    return "'" + text.replace("'", "''") + "'"


CONTROL_ESCAPES = {"\n": "\\n", "\t": "\\t", "\r": "\\r"}


def _escape_control(character: str) -> str:
    """One character, escaped if it is a control character and left alone otherwise."""

    if character in CONTROL_ESCAPES:
        return CONTROL_ESCAPES[character]
    if ord(character) < 0x20 or ord(character) == 0x7F:
        return f"\\x{ord(character):02x}"
    return character
