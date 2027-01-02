"""CLI: probe / formats. Exit 0 ok, 2 named refusal. — سراج"""
from __future__ import annotations

import json
import sys

from .contract import run
from .player import PlayerError
from .probe import probe_file


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:
            pass
    if not argv:
        print("usage: python -m media_player_engine "
              "probe <file> | formats", file=sys.stderr)
        return 2
    command, rest = argv[0], argv[1:]
    try:
        if command == "probe" and len(rest) == 1:
            print(json.dumps(probe_file(rest[0]), indent=1,
                             ensure_ascii=False))
            return 0
        if command == "formats" and not rest:
            result = run({"operation": "formats", "inputs": [],
                          "outputs_dir": "."})
            print(json.dumps(result.get("result") or result, indent=1,
                             ensure_ascii=False))
            return 0 if result["ok"] else 2
    except PlayerError as exc:
        print(f"{exc.code}: {exc.detail}", file=sys.stderr)
        return 2
    print(f"unknown_operation: {command}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
