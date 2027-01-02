"""CLI: probe / formats. Exit 0 ok, 2 named refusal. — سراج

``probe`` needs ``--ffprobe <path>``: an explicit path into the
host program's FFmpeg. The engine has no FFmpeg of its own and
never searches PATH; without the option the refusal is the named
``probe_missing``.
"""
from __future__ import annotations

import json
import sys

from .contract import run
from .player import PlayerError
from .probe import probe_file

USAGE = ("usage: python -m media_player_engine "
         "probe <file> --ffprobe <path> | formats")


def _parse_probe_args(rest):
    file, ffprobe, index = None, None, 0
    while index < len(rest):
        arg = rest[index]
        if arg == "--ffprobe" and index + 1 < len(rest):
            ffprobe = rest[index + 1]
            index += 2
        elif arg.startswith("--ffprobe="):
            ffprobe = arg.split("=", 1)[1]
            index += 1
        elif not arg.startswith("-") and file is None:
            file = arg
            index += 1
        else:
            return None, None
    return file, ffprobe


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:
            pass
    if not argv:
        print(USAGE, file=sys.stderr)
        return 2
    command, rest = argv[0], argv[1:]
    try:
        if command == "probe":
            file, ffprobe = _parse_probe_args(rest)
            if file is None:
                print(USAGE, file=sys.stderr)
                return 2
            if not ffprobe:
                raise PlayerError(
                    "probe_missing",
                    "--ffprobe <path> is required: pass the host "
                    "program's ffprobe explicitly; no PATH lookup")
            print(json.dumps(probe_file(file, ffprobe=ffprobe),
                             indent=1, ensure_ascii=False))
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
