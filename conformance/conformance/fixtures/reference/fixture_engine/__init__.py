"""The reference engine the gate is proved against.

It is deliberately small and deliberately conformant: every document here is
generated from the constants in const.py, so the gate's "generated from code"
check has something real to perturb. The fixture directories next to it are
copies of this package with one mutation each; see fixtures/build.py.
"""
from .const import ID, KIND, NAME, OPERATIONS, VERSION
from .engine import Engine, engine

__all__ = ["Engine", "engine", "ID", "VERSION", "NAME", "KIND", "OPERATIONS"]
__version__ = VERSION
