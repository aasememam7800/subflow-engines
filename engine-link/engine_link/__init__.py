"""The app side of the shared engine contract.

Three engines - OCR, TTS and formats - sit behind one interface. This package is
the consumer: it loads an engine from a directory, asks what it can do, chooses
between engines and options by measured cost, runs one job, and treats the
result the engine returned as the only truth. It never imports an engine, never
reaches into one, and never carries a product name of its own: the app injects
that, and every sentence a person reads comes from `brand.py`.

    from engine_link import Brand, EngineLink, Request

    link = EngineLink(engine_dirs=["engines/ocr", "engines/tts", "engines/formats"],
                      state_root="C:/Users/me/AppData/Local/App/engines",
                      brand=Brand("YourApp"))   # the app passes its own name
    link.discover()
    plan = link.route(Request("read", {"image": "page.png"}, {"lang": "en"}))
    outcome = link.run(plan)
"""

from .brand import Brand, DEFAULT_SENTENCES
from .contract import IMPLEMENTED_CONTRACT_VERSION, SUPPORTED_CONTRACT_VERSIONS
from .errors import EngineLinkError
from .link import EngineLink
from .loader import EngineHandle
from .model import (Alternative, Capability, Cost, Decision, EngineErrorRow,
                    EngineInfo, Output, Plan, Quantity, ReportDoc, RunOutcome)
from .router import Request, RouteRefused

__all__ = [
    "Brand", "DEFAULT_SENTENCES", "EngineLink", "EngineHandle", "EngineLinkError",
    "IMPLEMENTED_CONTRACT_VERSION", "SUPPORTED_CONTRACT_VERSIONS",
    "Request", "RouteRefused", "Plan", "RunOutcome", "Capability", "Cost",
    "Quantity", "Decision", "Alternative",
    # The contract dots into these four, so they are part of what it names:
    # a result's outputs, the engine's own document, what a handle reports, and
    # one error row with whose words its detail is.
    "Output", "ReportDoc", "EngineInfo", "EngineErrorRow",
]

__version__ = "1.3.46"
