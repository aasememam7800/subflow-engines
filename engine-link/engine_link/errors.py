"""The error vocabulary of the link layer.

Every failure the app can see is an `EngineLinkError` with a stable `code`, so
the app branches on the code and renders the sentence from its own table. No
engine exception reaches the app: an engine that raises is a failed load or a
failed job, with the engine's own words kept in `detail` as evidence.
"""

from __future__ import annotations


class EngineLinkError(RuntimeError):
    """A failure with a code the app can branch on."""

    code = "engine_link_error"

    def __init__(self, detail: str, code: str | None = None, **fields):
        super().__init__(detail)
        self.detail = detail
        if code:
            self.code = code
        self.fields = dict(fields)

    def as_error(self) -> dict:
        return {"code": self.code, "detail": self.detail, **self.fields}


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
STATE_LOCKED = "state_locked"

# -- capability ------------------------------------------------------------
CAPABILITY_FAILED = "capability_failed"
CAPABILITY_MISMATCH = "capability_mismatch"

# -- routing ---------------------------------------------------------------
NO_ENGINE = "no_engine"
ENGINE_INELIGIBLE = "engine_ineligible"

# -- jobs ------------------------------------------------------------------
WORKSPACE_EXISTS = "workspace_exists"
RUN_RAISED = "run_raised"
RUN_TIMED_OUT = "run_timed_out"
RUN_CANCELLED = "run_cancelled"
RUN_DIED = "run_died"
ENGINE_CHANGED = "engine_changed"
RESULT_INVALID = "result_invalid"
RESULT_DOCUMENT_MISSING = "result_document_missing"
OUTPUT_MISSING = "output_missing"
OUTPUT_OUTSIDE_WORKSPACE = "output_outside_workspace"
OUTPUT_KIND_UNKNOWN = "output_kind_unknown"
OUTPUT_NO_READBACK = "output_no_readback"
OUTPUT_CONTENT = "output_content_unreadable"
OUTPUT_SIZE_MISMATCH = "output_size_mismatch"
EMPTY_RESULT = "empty_result"
