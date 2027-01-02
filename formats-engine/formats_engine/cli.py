"""Command line for the formats engine."""

from __future__ import annotations

import argparse
import json
import os
import sys

from .audit import load_audit, run_audit, write_results
from . import __version__, contract
from .api import Engine
from .catalog import build_catalog, catalog_from_dict
from .ffmpeg import FFmpegError, locate
from .plan import audit_index, plan_transcode
from .probe import probe_file
from . import contract
from .report import merge_audits, merge_runs, write_audit_csv, write_report

DEFAULT_CAPABILITY = "data/capability.json"
DEFAULT_AUDIT = "data/audit.json"
DEFAULT_REPORT = "reports/capability-report.md"
DEFAULT_CSV = "reports/audit.csv"


def _binaries(args) -> object:
    return locate(getattr(args, "ffmpeg", None), getattr(args, "ffprobe", None))


def _catalog(args):
    if getattr(args, "rebuild", False) or not os.path.exists(
        getattr(args, "capability", DEFAULT_CAPABILITY)
    ):
        return build_catalog(_binaries(args))
    path = getattr(args, "capability", DEFAULT_CAPABILITY)
    with open(path, "r", encoding="utf-8") as handle:
        payload = json.load(handle)
    return catalog_from_dict(payload, _binaries(args))


def cmd_catalog(args) -> int:
    catalog = build_catalog(_binaries(args), with_help=not args.fast)
    payload = catalog.to_dict()
    os.makedirs(os.path.dirname(args.json) or ".", exist_ok=True)
    with open(args.json, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=1, ensure_ascii=False)
    counts = payload["counts"]
    print(f"build: {payload['build']['version']} ({payload['build']['ffmpeg']})")
    for key in ("demuxers", "muxers", "read_extensions", "write_extensions",
                "audio_decoders", "audio_encoders", "subtitle_encoders"):
        print(f"  {key:18} {counts[key]}")
    print(f"wrote {args.json}")
    return 0


def cmd_probe(args) -> int:
    catalog = _catalog(args)
    info = probe_file(args.path, catalog.binaries, catalog, deep=args.deep)
    if args.json:
        print(json.dumps(info.as_dict(), indent=2, ensure_ascii=False))
    else:
        print(f"{info.status} ({info.reason}) {info.path}")
        if info.container:
            print(f"  container: {', '.join(info.container)}")
        for stream in info.streams:
            print(f"  #{stream.index} {stream.kind} {stream.codec_name}")
        if info.detail:
            print(f"  {info.detail}")
    return 0 if info.ok else 1


def cmd_plan(args) -> int:
    catalog = _catalog(args)
    info = probe_file(args.path, catalog.binaries, catalog, deep=args.deep) if args.probe else None
    audit = None
    if os.path.exists(args.audit):
        audit = audit_index(load_audit(args.audit)["results"])
    plan = plan_transcode(
        catalog, args.path, args.to, intent=args.intent, info=info,
        audit=audit, strict=not args.no_strict,
    )
    if args.json:
        print(json.dumps(plan.as_dict(), indent=2, ensure_ascii=False))
    else:
        if plan.ok:
            print("ok:", plan.detail)
            print(" ", " ".join(plan.argv))
        else:
            print("refused:", plan.refusal, "-", plan.detail)
        for warning in plan.warnings:
            print("  warning:", warning)
    return 0 if plan.ok else 1


def cmd_audit(args) -> int:
    catalog = _catalog(args)
    index, total = (int(part) for part in args.shard.split("/"))
    intents = tuple(args.intents.split(","))
    results = run_audit(
        catalog, args.workdir, intents=intents, timeout=args.timeout,
        only=args.only, shard=(index, total),
    )
    payload = write_results(args.out, catalog, results)
    summary = payload["summary"]
    # A row is a check; an attempt is one encoder tried for that row. The two
    # numbers differ by an order of magnitude and were printed under one label.
    attempts = sum(item.get("attempts", 0) for item in payload.get("results", []))
    print(f"checks {summary['checks']}  attempts {attempts}  "
          f"status {summary['by_status']}")
    print(f"wrote {args.out}")
    return 0


def cmd_merge(args) -> int:
    payload = merge_audits(args.parts)
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=1, ensure_ascii=False)
    print(f"merged {len(args.parts)} parts, {payload['summary']}")
    return 0


def cmd_manifest(args) -> int:
    """Write the manifest the app reads, so a stale copy cannot go unnoticed."""

    engine = Engine.load(
        args.capability or (None if args.state_dir else "data/capability.json"),
        args.audit or (None if args.state_dir else "data/audit.json"),
        state_dir=args.state_dir)
    payload = engine.manifest()
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    # newline="\n": this repository is `* -text`, so a manifest written in
    # text mode on Windows is committed with CRLF and then reads as a
    # whole-file change against every earlier cut.
    with open(args.out, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(payload, handle, indent=1, ensure_ascii=False)
    print(f"wrote {args.out}: {payload['id']} {payload['version']}")
    return 0


def cmd_measurements(args) -> int:
    """Write the measurements file that ships beside the manifest."""

    with open(args.audit, "r", encoding="utf-8") as handle:
        audit = json.load(handle)
    payload = contract.measurements_doc(audit)
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=1, ensure_ascii=False)
    print(f"wrote {args.out}: {len(payload['records'])} records")
    return 0


def cmd_merge_runs(args) -> int:
    """Merge whole audit passes, one sample per pass for each row."""

    payload = merge_runs(args.passes)
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=1, ensure_ascii=False)
    print(f"merged {len(args.passes)} passes, {payload['summary']}")
    return 0


def cmd_contract(args) -> int:
    """Print the shared-contract document this engine publishes."""

    engine = Engine.load(
        args.capability or (None if args.state_dir else "data/capability.json"),
        args.audit or (None if args.state_dir else "data/audit.json"),
        state_dir=args.state_dir)
    if args.what == "manifest":
        payload = engine.manifest()
    elif args.what == "capabilities":
        payload = engine.capabilities(store=args.state_dir)
    else:
        job = {
            "job_id": args.job_id or "cli",
            "operation": args.operation,
            "inputs": [{"kind": "media", "path": args.input}],
            "options": {"intent": args.intent, "target_format": args.to,
                        "deep": args.deep},
            "outputs_dir": args.outputs_dir,
        }
        payload = engine.run(job)
    print(json.dumps(payload, indent=1, ensure_ascii=False))
    return 0


def cmd_report(args) -> int:
    with open(args.capability, "r", encoding="utf-8") as handle:
        capability = json.load(handle)
    audit = None
    if os.path.exists(args.audit):
        audit = load_audit(args.audit)
    write_report(args.md, capability, audit)
    if audit:
        write_audit_csv(args.csv, audit)
    print(f"wrote {args.md}")
    if audit:
        print(f"wrote {args.csv}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="formats_engine", description=__doc__)
    parser.add_argument("--version", action="version",
                        version=f"%(prog)s {__version__}")
    parser.add_argument("--ffmpeg", help="path to the ffmpeg binary to measure")
    parser.add_argument("--ffprobe", help="path to the ffprobe binary")
    parser.add_argument("--state-dir",
                        help="shared state store; this engine keeps its tables "
                             "under <state-dir>/formats-engine")
    sub = parser.add_subparsers(dest="command", required=True)

    catalog = sub.add_parser("catalog", help="measure the build and write capability.json")
    catalog.add_argument("--json", default=DEFAULT_CAPABILITY)
    catalog.add_argument("--fast", action="store_true",
                         help="skip per-format help, so extensions are not read")
    catalog.set_defaults(func=cmd_catalog)

    probe = sub.add_parser("probe", help="decide whether one file can be processed")
    probe.add_argument("path")
    probe.add_argument("--json", action="store_true")
    probe.add_argument("--deep", action="store_true",
                       help="decode the whole file and compare with its header")
    probe.add_argument("--capability", default=DEFAULT_CAPABILITY)
    probe.add_argument("--rebuild", action="store_true")
    probe.set_defaults(func=cmd_probe)

    plan = sub.add_parser("plan", help="plan a conversion, or say why it is impossible")
    plan.add_argument("path")
    plan.add_argument("--to", required=True, help="target path or extension")
    plan.add_argument("--intent", default="audio",
                      choices=["audio", "video", "subtitle"])
    plan.add_argument("--probe", action="store_true", help="probe the input first")
    plan.add_argument("--no-strict", action="store_true",
                      help="ignore measured audit failures")
    plan.add_argument("--json", action="store_true")
    plan.add_argument("--deep", action="store_true",
                      help="probe the input with a full decode")
    plan.add_argument("--capability", default=DEFAULT_CAPABILITY)
    plan.add_argument("--audit", default=DEFAULT_AUDIT)
    plan.add_argument("--rebuild", action="store_true")
    plan.set_defaults(func=cmd_plan)

    audit = sub.add_parser("audit", help="write and read back every container")
    audit.add_argument("--shard", default="0/1", help="i/n to split the work")
    audit.add_argument("--out", default=DEFAULT_AUDIT)
    audit.add_argument("--workdir", default="work")
    audit.add_argument("--timeout", type=float, default=20.0)
    audit.add_argument("--only", help="one container name")
    audit.add_argument("--intents", default="audio,video,subtitle")
    audit.add_argument("--capability", default=DEFAULT_CAPABILITY)
    audit.add_argument("--rebuild", action="store_true")
    audit.set_defaults(func=cmd_audit)

    merge = sub.add_parser("merge-audit", help="combine shard results")
    merge.add_argument("parts", nargs="+")
    merge.add_argument("--out", default=DEFAULT_AUDIT)
    merge.set_defaults(func=cmd_merge)

    merge_runs_parser = sub.add_parser(
        "merge-runs", help="merge whole audit passes into one table")
    merge_runs_parser.add_argument("passes", nargs="+")
    merge_runs_parser.add_argument("--out", default=DEFAULT_AUDIT)
    merge_runs_parser.set_defaults(func=cmd_merge_runs)

    manifest = sub.add_parser("manifest", help="write the manifest the app reads")
    manifest.add_argument("--capability", default=None)
    manifest.add_argument("--audit", default=None)
    manifest.add_argument("--state-dir", default=None)
    manifest.add_argument("--out", default="manifest.json")
    manifest.set_defaults(func=cmd_manifest)

    measurements = sub.add_parser(
        "measurements", help="write the measurements file beside the manifest")
    measurements.add_argument("--audit", default=DEFAULT_AUDIT)
    measurements.add_argument("--out", default="measurements.json")
    measurements.set_defaults(func=cmd_measurements)

    report = sub.add_parser("report", help="compose the markdown report")
    report.add_argument("--capability", default=DEFAULT_CAPABILITY)
    report.add_argument("--audit", default=DEFAULT_AUDIT)
    report.add_argument("--md", default=DEFAULT_REPORT)
    report.add_argument("--csv", default=DEFAULT_CSV)
    report.set_defaults(func=cmd_report)

    shared = sub.add_parser(
        "contract", help="print the shared manifest, capabilities or a run result")
    shared.add_argument("what", choices=["manifest", "capabilities", "run"])
    shared.add_argument("--capability", default=None)
    shared.add_argument("--audit", default=None)
    shared.add_argument("--state-dir", default=None)
    shared.add_argument("--job-id", default="cli")
    shared.add_argument("--operation", default="probe", choices=["probe", "convert"])
    shared.add_argument("--input", default=None)
    shared.add_argument("--to", default=None, help="target format for a convert job")
    shared.add_argument("--intent", default=None, choices=["audio", "video", "subtitle"])
    shared.add_argument("--deep", action="store_true")
    shared.add_argument("--outputs-dir", default=".")
    shared.set_defaults(func=cmd_contract)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if getattr(args, "state_dir", None):
        # One store keyed by engine id: nothing is written beside the code.
        paths = contract.state_paths(args.state_dir)
        for attribute, key in (("capability", "capability"), ("json", "capability"),
                               ("audit", "audit"), ("out", "audit"),
                               ("md", "report"), ("csv", "csv")):
            if hasattr(args, attribute) and getattr(args, attribute) in (
                None, DEFAULT_CAPABILITY, DEFAULT_AUDIT, DEFAULT_REPORT, DEFAULT_CSV
            ):
                setattr(args, attribute, paths[key])
    try:
        return args.func(args)
    except FFmpegError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
