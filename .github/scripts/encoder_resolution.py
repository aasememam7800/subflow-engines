"""Print how this FFmpeg build resolves a container's audio codec to an encoder.

A muxer declares a codec name (3gp declares `amr_nb`). Whether this build can
turn that name into an encoder it actually has is a property of the build, and
it is the thing that differs between builds: a build that can encode it needs no
fallback, a build that cannot falls through to another codec or to the encoder
named in the run's own log.

`picked` is what the catalog would put in the command before anything runs. When
it equals the declared name, the catalog could not resolve it and the audit's
log fallback is what supplies the real encoder name afterwards.
"""
from __future__ import annotations

import os
import sys

# Run from the engine's own directory: the package is next to the caller, not
# next to this script.
sys.path.insert(0, os.getcwd())

from formats_engine.catalog import build_catalog
from formats_engine.ffmpeg import locate

DEFAULT_MUXERS = ("matroska", "nut", "ogg", "ogv", "3gp", "3g2")


def main(argv: list[str]) -> int:
    muxers = argv[1:] or list(DEFAULT_MUXERS)
    catalog = build_catalog(locate())
    for muxer in muxers:
        declared = (catalog.muxer_defaults(muxer) or {}).get("audio") or ""
        choice = catalog.pick_encoder(muxer, "audio")
        picked = getattr(choice, "name", None)
        available = catalog.encoder_available(declared, "audio") if declared else False
        print(f"{muxer:<10} declared_audio={declared or '-':<14} "
              f"declared_is_an_encoder_name={available!s:<5} picked={picked}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
