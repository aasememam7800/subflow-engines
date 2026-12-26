"""Where a measurement came from, recorded beside the numbers it produced.

A measurement is evidence about one machine on one day. `measurements.json` used to
carry the numbers and the date and nothing else, so a record copied from another
machine read exactly like a record taken here - and a package that says nothing about
where its numbers came from implies they are universal. This module answers the
question the file could not: measured where, on what, with which runtime.

The provenance is written by the measuring tools, not typed by hand, so it cannot
drift from the machine that actually ran them.
"""
from __future__ import annotations

import datetime
import os
import platform
import socket

from .dub import VERSION as ENGINE_VERSION


def runtime_version() -> str:
    """The Python that took the measurement, and where it came from."""
    implementation = platform.python_implementation()
    return f"{implementation} {platform.python_version()}"


def runtime_source() -> str:
    """The interpreter's own path, which is the part a reader can check."""
    return os.path.realpath(os.sys.executable)


def measurement_provenance() -> dict:
    """Everything a reader needs to know whether these numbers apply to them."""
    uname = platform.uname()
    return {
        "machine": socket.gethostname(),
        "os": f"{uname.system} {uname.release}",
        "os_version": platform.version(),
        "cpu": platform.processor() or uname.machine,
        "arch": uname.machine,
        "runtime": runtime_version(),
        "runtime_source": runtime_source(),
        "engine_version": ENGINE_VERSION,
        "measured_on": datetime.date.today().isoformat(),
    }


PROVENANCE_KEYS = ("machine", "os", "os_version", "cpu", "arch", "runtime",
                   "runtime_source", "engine_version", "measured_on")


def missing_provenance(record: dict) -> list:
    """The provenance fields a record does not carry, in the order they are required."""
    block = (record or {}).get("provenance") or {}
    return [key for key in PROVENANCE_KEYS if not block.get(key)]
