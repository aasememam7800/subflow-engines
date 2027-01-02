"""Named failures. Nothing the contract covers escapes as a library exception."""


class OcrEngineError(RuntimeError):
    """Every failure this engine raises carries a code the app can branch on."""

    code = "engine_error"

    def __init__(self, detail: str):
        super().__init__(detail)
        self.detail = detail

    def as_error(self) -> dict:
        return {"code": self.code, "detail": self.detail}


class BadJob(OcrEngineError):
    """The job itself is malformed: a named failure, never a raise out of run()."""

    code = "bad_job"


class MissingStateError(OcrEngineError):
    """Raised when nobody says where state lives: a location is never invented."""

    code = "missing_state"


class StateUnwritableError(OcrEngineError):
    """The state store cannot be written, so nothing can be recorded."""

    code = "state_unwritable"


class InputDamagedError(OcrEngineError):
    """The bytes are not a readable image: truncated, corrupt, or not what the name
    claims. A fact about the file, not a fault in this engine."""

    code = "input_damaged"


class ImageTooLargeError(OcrEngineError):
    """An input image is past the pixel cap this engine states and enforces."""

    code = "image_too_large"


class UnsupportedInputError(OcrEngineError):
    """An input kind or format the engine does not read."""

    code = "unsupported_input"


class UnsupportedLanguageError(OcrEngineError):
    """A declared language this engine does not offer, asked for by name.

    Declared-but-unoffered rows (proven false, offered_for empty) stay visible
    in the manifest with their pinned download and reason; the read path
    refuses them even when the model file is present."""

    code = "unsupported_language"


# NotImplementedYet was here and was raised nowhere: a code in the vocabulary that
# no line can produce is a promise the manifest makes on the engine's behalf. An
# operation the engine does not implement is refused with bad_job, which is declared.


class Cancelled(OcrEngineError):
    """The caller asked the read to stop and it stopped.

    A cancel that arrives while a recogniser is working kills the process, so it
    arrives as this and not as a TesseractError: a stopped read is not a broken
    read, and the job has to say cancelled rather than failed."""

    code = "cancelled"
