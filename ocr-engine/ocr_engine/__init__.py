"""OCR engine: text out of pictures, behind the shared engine contract.

The documents here are generated from `const.py` and the measurements shipped in
`measurements.json`; nothing is written by hand. One path is real: a single image in
Arabic is read into two files, and each file is read back and parsed before it is
called verified. PDF, video and the other languages answer with a named error
rather than pretending.
"""
from .const import ID, KIND, NAME, OPERATIONS, VERSION
from .engine import OcrEngine, create_engine
from . import docs

__all__ = ["ID", "NAME", "VERSION", "KIND", "OPERATIONS", "OcrEngine",
           "create_engine", "docs"]
__version__ = VERSION
