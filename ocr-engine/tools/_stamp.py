"""What every report says about where its numbers came from.

A report is an artefact: it is the only thing a rebuild reads, so it has to carry
the two facts the rebuild must not invent - when the numbers were taken, and on which
installation. The date is the clock of the run that took them, which is the one place
a clock is the right answer; the installation is the digest a reader can recompute.
"""
from __future__ import annotations

import datetime
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def stamp() -> dict:
    from ocr_engine import const
    from ocr_engine.identity import identity
    return {
        "measured_at": datetime.datetime.now().astimezone().strftime("%Y-%m-%dT%H:%M:%S%z"),
        # the build that measured, from the tree that ran: a rebuild reading
        # const.VERSION would stamp every row with the rebuilder's version
        "engine_version": const.VERSION,
        # the installation that measured, as a reader can recompute it
        "measured_on": identity(),
    }
