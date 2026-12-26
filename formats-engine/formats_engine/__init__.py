"""Formats compatibility engine.

A standalone piece: it measures what the FFmpeg build it is pointed at can
actually read and write, answers whether a given file can be processed, and
plans conversions it can back with a measured audit.

It is deliberately independent of any application. Nothing here imports the
SubFlow tree and nothing here is required by it.
"""

# Defined before the imports below so a submodule can read it while the
# package is still loading.
__version__ = "1.3.2"

from .ffmpeg import Binaries, FFmpegError, locate, run
from .inventory import FormatEntry, CodecEntry, Inventory, read_inventory
from .catalog import Catalog, build_catalog
from .probe import MediaInfo, probe_file, decide
from .plan import Plan, plan_transcode
from .audit import AuditResult, run_audit, load_audit

__all__ = [
    "Binaries", "FFmpegError", "locate", "run",
    "FormatEntry", "CodecEntry", "Inventory", "read_inventory",
    "Catalog", "build_catalog",
    "MediaInfo", "probe_file", "decide",
    "Plan", "plan_transcode",
    "AuditResult", "run_audit", "load_audit",
    "__version__",
]
