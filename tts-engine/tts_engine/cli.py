"""Command line entry point: python -m tts_engine ..."""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys

from . import audio, subtitles
from .dub import DubOptions, dub_file
from .mux import mux_dub
from .providers import get_provider
from .sync import SyncOptions
from .verify import verify_dir


async def _voices(args) -> int:
    provider = get_provider(args.provider)
    voices = await provider.list_voices()
    lang = (args.lang or "").lower()
    rows = [v for v in voices if (not lang or v.locale.lower().startswith(lang))]
    if args.gender:
        rows = [v for v in rows if v.gender.lower() == args.gender.lower()]
    rows = rows[: args.limit]
    if args.json:
        print(json.dumps([v.to_dict() for v in rows], ensure_ascii=False, indent=2))
    else:
        for v in rows:
            print(f"{v.short_name:34s} {v.locale:8s} {v.gender:7s} {v.display_name[:60]}")
        print(f"{len(rows)} voice(s) from {provider.name}")
    return 0


async def _dub(args) -> int:
    provider = get_provider(args.provider)
    opts = DubOptions(
        voice=args.voice,
        out_dir=args.out,
        provider=provider.name,
        fmt=args.fmt,
        max_parallel=args.max_parallel,
        strip_markup=not args.keep_markup,
        total_ms=args.total_ms,
        sync=SyncOptions(max_speed=args.max_speed, min_gap_ms=args.min_gap,
                         start_mode=args.start_mode, overflow_policy=args.overflow_policy),
    )
    report = await dub_file(args.srt, opts, provider)
    t = report["totals"]
    print(f"cues {t['cues']} | spoken {t['spoken']} | compressed {t['compressed']} | "
          f"overflow {t['overflow']} | max {t['max_rate']}x | {t['total_ms'] / 1000:.2f}s")
    for key, path in report["files"].items():
        print(f"  {key:12s} {path}")
    if report["warnings"]:
        print("warnings:")
        for w in report["warnings"]:
            print("  -", w)
    if args.video:
        video_out = args.video_out or os.path.join(args.out, "dub.mp4")
        mux_dub(args.video, report["files"].get("mp3") or report["files"]["wav"], video_out,
                mode=args.mux_mode, original_gain_db=args.original_gain_db)
        print(f"  video        {video_out}")
    if args.verify:
        result = verify_dir(args.out)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["ok"] else 1
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="tts_engine", description="Voices and subtitle synchronisation")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("voices", help="list available voices")
    p.add_argument("--provider", default="edge")
    p.add_argument("--lang", default="")
    p.add_argument("--gender", default="")
    p.add_argument("--limit", type=int, default=50)
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("dub", help="synthesize a subtitle file into a synchronized track")
    p.add_argument("--srt", required=True)
    p.add_argument("--voice", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--provider", default="edge")
    p.add_argument("--fmt", default="mp3", choices=["mp3", "wav"])
    p.add_argument("--max-speed", type=float, default=1.6)
    p.add_argument("--min-gap", type=int, default=40)
    p.add_argument("--start-mode", default="cue_start", choices=["cue_start", "center"])
    p.add_argument("--overflow-policy", default="report", choices=["report", "shift"])
    p.add_argument("--total-ms", type=int, default=None)
    p.add_argument("--max-parallel", type=int, default=4)
    p.add_argument("--keep-markup", action="store_true")
    p.add_argument("--video", default=None, help="source video to carry the dub")
    p.add_argument("--video-out", default=None)
    p.add_argument("--mux-mode", default="replace", choices=["replace", "mix"])
    p.add_argument("--original-gain-db", type=float, default=-12.0)
    p.add_argument("--verify", action="store_true")

    p = sub.add_parser("verify", help="check a finished dub directory")
    p.add_argument("--dir", required=True)

    args = parser.parse_args(argv)
    if args.cmd == "voices":
        return asyncio.run(_voices(args))
    if args.cmd == "dub":
        return asyncio.run(_dub(args))
    if args.cmd == "verify":
        result = verify_dir(args.dir)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["ok"] else 1
    return 2
