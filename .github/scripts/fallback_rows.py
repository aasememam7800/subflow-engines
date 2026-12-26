"""Print the audit rows whose encoder name came from the run's own log.

The audit only asks the catalog for an encoder name. When the catalog's pick for
a muxer equals the name that muxer declares, the build has no encoder under that
name, the command carries the codec name, ffmpeg chooses the encoder itself, and
the name in the row is the one the encode log printed. Those rows are the
fallback, and they are not rare: a muxer whose default is a codec name rather
than an encoder name (h264, vp9, theora, mp3) lands here on every build.

Reads data/audit.json, and the engine's own package for the catalog, so it must
run from the engine's directory. Prints one line per row and a count, and exits
0 whether or not there are any: this is a reading, not a gate.

Usage: fallback_rows.py [data/audit.json]
"""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.getcwd())

from formats_engine.catalog import build_catalog
from formats_engine.ffmpeg import locate

INTENTS = ("audio", "video", "subtitle")


def main(argv: list[str]) -> int:
    path = argv[1] if len(argv) > 1 else os.path.join("data", "audit.json")
    with open(path, encoding="utf-8") as handle:
        audit = json.load(handle)
    catalog = build_catalog(locate())

    rows = []
    same_name = 0
    for row in audit.get("results", []):
        muxer = row.get("muxer") or ""
        defaults = catalog.muxer_defaults(muxer) or {}
        for intent in INTENTS:
            declared = defaults.get(intent)
            if not declared:
                continue
            pick = getattr(catalog.pick_encoder(muxer, intent), "name", None)
            # The fallback only has a job when the catalog could not put an
            # encoder name in the command: the pick is the declared name itself.
            if pick != declared or catalog.encoder_available(declared, intent):
                continue
            recorded = (row.get("codecs") or {}).get(intent)
            if not recorded or recorded == "-":
                continue
            if recorded == declared:
                same_name += 1
                continue
            rows.append((muxer, intent, declared, recorded, row.get("status", "")))

    print(f"rows whose encoder name came from the log: {len(rows)}")
    for muxer, intent, declared, recorded, status in rows:
        print(f"  {muxer:<20} {intent:<9} declared={declared:<18} "
              f"recorded={recorded:<24} status={status}")
    print(f"rows the fallback looked at but the log agreed with the declared "
          f"name: {same_name}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
