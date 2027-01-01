"""OCR engine: text out of pictures, behind the shared engine contract.

The documents here are generated from `const.py` and the measurements shipped in
`measurements.json`; nothing is written by hand. One path is real: a single image in
Arabic is read into two files, and each file is read back and parsed before it is
called verified. PDF, video and the other languages answer with a named error
rather than pretending.

The heavy names (OcrEngine, create_engine, docs) load lazily: importing the
package must not import numpy/Pillow, or `python -m ocr_engine` on a machine
missing them dies with a traceback inside this file before the CLI's
dependency_missing guard can name the package (device trial, 2027-01-01).
— سراج
"""
from .const import ID, KIND, NAME, OPERATIONS, VERSION

__all__ = ["ID", "NAME", "VERSION", "KIND", "OPERATIONS", "OcrEngine",
           "create_engine", "docs"]
__version__ = VERSION


def __getattr__(name: str):
    if name in ("OcrEngine", "create_engine"):
        from .engine import OcrEngine, create_engine

        value = {"OcrEngine": OcrEngine, "create_engine": create_engine}[name]
    elif name == "docs":
        # import_module, not `from . import docs`: the from-import checks the
        # package attribute first and recurses into this __getattr__.
        import importlib

        value = importlib.import_module(".docs", __package__)
    else:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(__all__ + ["__version__"])
