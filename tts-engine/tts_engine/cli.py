"""Command line entry point: python -m tts_engine ..."""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys

from .dub import DubOptions, dub_file, dub_targets, RunCancelled
from .state import BUILD_ENV_VAR, NO_PATH, STATE_VAR
from .mux import mux_dub
from .providers import get_provider
from .sync import SyncOptions
from .targets import Target, language_of, resolve_target
from .verify import verify_dir


def _safe_console() -> None:
    """A legacy Windows code page cannot print Arabic; never crash on a name."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def _state_path(args) -> str:
    """Where a consent record may live: the app-owned state file, or nowhere.

    The CLI invents no directory of its own. With no --state-dir and no
    environment path, consent is affirmed for this run only and asked
    again next run.
    """
    state_dir = getattr(args, "state_dir", None)
    if state_dir:
        return os.path.join(state_dir, "engine-state.json")
    return os.environ.get(STATE_VAR) or os.environ.get(BUILD_ENV_VAR) or ""


def _consent(provider, args) -> None:
    """The privacy gate, before any catalogue request or subtitle text.

    An online provider (edge) refuses with privacy_consent_required
    unless this run affirms the notice (--online-consent) or a consent
    record for this provider already sits in the state file. Offline
    providers pass untouched. There is no silent switch to another
    provider when consent is missing.
    """
    from .privacy import require_consent
    require_consent(provider, state_path=_state_path(args),
                    affirmed_this_run=bool(getattr(args, "online_consent", False)))


def _add_provider_args(p) -> None:
    p.add_argument("--provider", required=True,
                   help="voice provider, chosen explicitly (edge = online Edge service)")
    p.add_argument("--online-consent", action="store_true",
                   help="affirm the privacy notice for an online provider: the text "
                        "of every subtitle line is sent to the service over the "
                        "internet (required for edge unless consent is already "
                        "recorded in the state file; see --state-dir)")
    p.add_argument("--state-dir", default=None,
                   help=f"directory holding engine-state.json, where a consent "
                        f"record persists (or set {STATE_VAR})")


async def _voices(args) -> int:
    provider = get_provider(args.provider)
    _consent(provider, args)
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
    _consent(provider, args)
    opts = DubOptions(
        voice=args.voice or "",
        out_dir=args.out,
        provider=provider.name,
        fmt=args.fmt,
        max_parallel=args.max_parallel,
        strip_markup=not args.keep_markup,
        total_ms=args.total_ms,
        keep_clips=args.keep_clips,
        allow_script_mismatch=args.allow_script_mismatch,
        encoding=args.encoding or "",
        sync=SyncOptions(max_speed=args.max_speed, min_gap_ms=args.min_gap,
                         start_mode=args.start_mode, overflow_policy=args.overflow_policy,
                         max_shift_ms=args.max_shift),
    )

    if args.lang:
        targets = []
        for item in args.lang:
            lang, _, voice = item.partition("=")
            targets.append(Target(lang.strip(), voice.strip()))
        results = await dub_targets(args.srt, targets, opts, provider)
        exit_code = 0
        for label, report in results.items():
            t = report["totals"]
            print(f"[{label}] voice {report['voice']} | cues {t['cues']} | spoken {t['spoken']} | "
                  f"failed {t['failed']} | overflow {t['overflow']} | overlaps {t['overlaps']} | "
                  f"{t['total_ms'] / 1000:.2f}s")
            print(f"  dir          {report['out_dir']}")
            for key in ("mp3", "srt", "words_vtt", "report_json"):
                if key in report["files"]:
                    print(f"  {key:12s} {os.path.join(report['out_dir'], report['files'][key])}")
            if report["warnings"]:
                for w in report["warnings"]:
                    print("  -", w)
            if t["failed"]:
                exit_code = 1
            if args.video:
                stem = os.path.splitext(os.path.basename(report["files"]["wav"]))[0]
                video_out = (args.video_out if args.video_out and len(args.lang) == 1
                             else os.path.join(report["out_dir"], f"{stem}.mp4"))
                mux_dub(args.video, report["files"].get("mp3") or report["files"]["wav"],
                        video_out, mode=args.mux_mode,
                        original_gain_db=args.original_gain_db)
                print(f"  video        {video_out}")
            if args.verify:
                result = verify_dir(report["out_dir"])
                print(f"  verify       ok={result['ok']} {result['reasons']}")
                exit_code = exit_code or (0 if result["ok"] else 1)
        return exit_code

    if not args.voice:
        print("error: give --voice, or --lang to choose a voice by language", file=sys.stderr)
        return 2
    voices = await provider.list_voices()
    chosen = next((v for v in voices if v.short_name == args.voice), None)
    if chosen is None:
        raise ValueError(f"unknown voice {args.voice!r}")
    opts.voice = args.voice
    opts.language = language_of(chosen)
    report = await dub_file(args.srt, opts, provider)
    t = report["totals"]
    print(f"cues {t['cues']} | spoken {t['spoken']} | failed {t['failed']} | "
          f"compressed {t['compressed']} | overflow {t['overflow']} | overlaps {t['overlaps']} | "
          f"max {t['max_rate']}x | {t['total_ms'] / 1000:.2f}s")
    for key, path in report["files"].items():
        print(f"  {key:12s} {os.path.join(report['out_dir'], path)}")
    if report["warnings"]:
        print("warnings:")
        for w in report["warnings"]:
            print("  -", w)
    if args.video:
        video_out = args.video_out or os.path.join(args.out, "dub.mp4")
        mux_dub(args.video, report["files"].get("mp3") or report["files"]["wav"], video_out,
                mode=args.mux_mode, original_gain_db=args.original_gain_db)
        print(f"  video        {video_out}")
    failed = t["failed"] > 0
    if args.verify:
        result = verify_dir(report["out_dir"])
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if (result["ok"] and not failed) else 1
    return 1 if failed else 0


def main(argv=None) -> int:
    _safe_console()
    # No product name here: the contract retires engine display names, and this is
    # the one place a person is shown words about the engine rather than about the
    # job. A description says what the tool does; `prog` stays the executable name.
    parser = argparse.ArgumentParser(
        prog="tts_engine",
        description="reads a subtitle file and writes the spoken track, subtitles and video")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("voices", help="list available voices")
    _add_provider_args(p)
    p.add_argument("--lang", default="")
    p.add_argument("--gender", default="")
    p.add_argument("--limit", type=int, default=50)
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("dub", help="synthesize a subtitle file into a synchronized track")
    p.add_argument("--srt", required=True)
    p.add_argument("--voice", default=None)
    p.add_argument("--lang", action="append", default=None,
                   help="language or language=voice, repeatable: --lang ar=ar-EG-SalmaNeural --lang en")
    p.add_argument("--out", required=True)
    _add_provider_args(p)
    p.add_argument("--fmt", default="mp3", choices=["mp3", "wav"])
    p.add_argument("--max-speed", type=float, default=1.6)
    p.add_argument("--min-gap", type=int, default=40)
    p.add_argument("--max-shift", type=int, default=1500)
    p.add_argument("--start-mode", default="cue_start", choices=["cue_start", "center"])
    p.add_argument("--overflow-policy", default="report", choices=["report", "shift"])
    p.add_argument("--total-ms", type=int, default=None)
    p.add_argument("--max-parallel", type=int, default=4)
    p.add_argument("--keep-markup", action="store_true")
    p.add_argument("--keep-clips", dest="keep_clips", action="store_true",
                   help="keep the per-cue clips (about 4.5 MiB per minute of film, "
                        "per language); dropped by default, verify does not need them")
    # Deprecated alias, accepted so old scripts keep working with the new
    # meaning already in force: clips are dropped unless --keep-clips.
    p.add_argument("--drop-clips", dest="keep_clips", action="store_false",
                   help="deprecated: clips are dropped by default")
    p.add_argument("--allow-script-mismatch", action="store_true",
                   help="speak text whose script differs from the voice (the engine does not translate)")
    p.add_argument("--encoding", default=None,
                   help="force the subtitle file's encoding instead of detecting it "
                        "(utf-8, cp1256, cp1252, utf-16)")
    p.add_argument("--video", default=None, help="source video to carry the dub")
    p.add_argument("--video-out", default=None)
    p.add_argument("--mux-mode", default="replace", choices=["replace", "mix"])
    p.add_argument("--original-gain-db", type=float, default=-12.0)
    p.add_argument("--verify", action="store_true")

    p = sub.add_parser("capabilities",
                       help="print the capability answer (needs a state path)")
    _add_provider_args(p)
    p.add_argument("--live", action="store_true",
                   help="query the provider instead of the snapshot (an online "
                        "provider needs --online-consent or a recorded consent)")

    p = sub.add_parser("manifest", help="print the manifest")

    p = sub.add_parser("verify", help="check a finished dub directory")
    p.add_argument("--dir", required=True)

    args = parser.parse_args(argv)
    try:
        if args.cmd == "voices":
            return asyncio.run(_voices(args))
        if args.cmd == "dub":
            return asyncio.run(_dub(args))
        if args.cmd == "capabilities":
            from .contract import Engine
            if args.state_dir:
                path = os.path.join(args.state_dir, "engine-state.json")
            else:
                path = (os.environ.get(STATE_VAR) or os.environ.get(BUILD_ENV_VAR) or "")
            if not path:
                raise RuntimeError(NO_PATH)
            engine = Engine(state_path=path, provider_name=args.provider)
            print(json.dumps(engine.capabilities(live=args.live,
                                                 online_consent=args.online_consent),
                             ensure_ascii=False, indent=2))
            return 0
        if args.cmd == "manifest":
            from .contract import Engine
            print(json.dumps(Engine().manifest(), ensure_ascii=False, indent=2))
            return 0
        if args.cmd == "verify":
            result = verify_dir(args.dir)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0 if result["ok"] else 1
    except RunCancelled as exc:
        # A cancelled run is an outcome, not a crash and never a success: exit 3,
        # say where it stopped, and leave no report that could be verified.
        print(f"cancelled: {exc}", file=sys.stderr)
        return 3
    except (ValueError, RuntimeError, FileNotFoundError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        notice = getattr(exc, "notice", None)
        if notice:
            # The refusal carries the notice the user must see before any
            # send; show it, and name the flag that affirms it. Nothing
            # was sent, and no other provider was substituted.
            print(notice, file=sys.stderr)
            print("Re-run with --online-consent to affirm, or record consent "
                  "once with --online-consent --state-dir DIR.", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    sys.exit(main())
