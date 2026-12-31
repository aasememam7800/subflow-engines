"""A small runner: five jobs, three real engines, one layer.

It exercises the layer the way the app will: load every engine from a directory,
ask what it can do, choose an engine and its options by measurement, run one job,
and report what came back. Nothing in it knows an engine's id.

    python -m engine_link.runner --engines ../ocr ../tts ../formats \\
        --state /tmp/link-state --out /tmp/link-out --make-media

Each job prints the chosen engine, the reason it was chosen and what lost, the
outputs with the engine's own verification, and where the state was written. At
the end it proves that the only files written are under the state directory and
the output directory, by digesting the engine packages before and after.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time

from . import errors, state
from .brand import Brand
from .errors import EngineLinkError
from .link import EngineLink
from .model import Quantity
from .router import Request, RouteRefused

PRODUCT = "Sardoon"

# How far the runner looks for files an engine wrote where it should not, and
# how many it will hold in a snapshot. A check that silently stops looking is
# the thing this section exists to avoid, so a truncated snapshot says so.
WATCH_DEPTH = 4
WATCH_LIMIT = 5000


def watched_roots() -> list[str]:
    """The places a stray write would land: the app's cwd, the home, the temp dir."""

    out = []
    for candidate in (os.getcwd(), os.path.expanduser("~"), tempfile.gettempdir()):
        if candidate and os.path.isdir(candidate):
            out.append(os.path.abspath(candidate))
    return out


def snapshot(roots, allowed=()) -> tuple[dict, bool]:
    """Every file under `roots` outside `allowed`, with its size and mtime.

    This is what makes "nothing was written outside the two directories" a check
    that can fail: it is a comparison of two states of the disk, not a filter
    applied to a list that was already only under the state root.
    """

    keep_out = [os.path.abspath(str(path)) for path in allowed if path]
    seen: dict[str, tuple] = {}
    for root in roots:
        root = os.path.abspath(str(root))
        base_depth = root.rstrip(os.sep).count(os.sep)
        for base, dirs, files in os.walk(root):
            if base.count(os.sep) - base_depth >= WATCH_DEPTH:
                dirs[:] = []
            dirs[:] = sorted(name for name in dirs
                             if not any(_under(os.path.join(base, name), other)
                                        for other in keep_out))
            for name in files:
                full = os.path.join(base, name)
                if any(_under(full, other) for other in keep_out):
                    continue
                try:
                    info = os.stat(full)
                except OSError:
                    continue
                seen[full] = (info.st_size, info.st_mtime_ns)
                if len(seen) > WATCH_LIMIT:
                    return seen, True
    return seen, False


def new_files(before: dict, after: dict) -> list[str]:
    """The files that were not there before."""

    return sorted(path for path in after if path not in before)


def outside_the_state(capability, root: str) -> list[str]:
    """The state files an engine declared that are not under the app's root."""

    base = os.path.abspath(root)
    return sorted(path for path in (capability.state.files or [])
                  if not os.path.abspath(path).startswith(base + os.sep))


def _under(path: str, root: str) -> bool:
    path, root = os.path.abspath(path), os.path.abspath(root)
    return path == root or path.startswith(root + os.sep)


# ---------------------------------------------------------------------------
# media
# ---------------------------------------------------------------------------

def make_media(directory: str) -> dict:
    """Sample media for the five jobs, made with what is on the machine."""

    os.makedirs(directory, exist_ok=True)
    made: dict[str, str] = {}
    image = os.path.join(directory, "page-one.png")
    page_two = os.path.join(directory, "page-two.png")
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:  # pragma: no cover - the runner says so instead of failing
        return made

    def draw(path: str, lines: list[str]) -> None:
        canvas = Image.new("RGB", (960, 320), "white")
        pen = ImageDraw.Draw(canvas)
        try:
            font = ImageFont.truetype(
                "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 44)
        except OSError:
            font = ImageFont.load_default()
        y = 40
        for line in lines:
            pen.text((40, y), line, fill="black", font=font)
            y += 70
        canvas.save(path)

    draw(image, ["The engine contract", "reads this line of text",
                 "and this third line"])
    draw(page_two, ["Page two of the document", "says hello as well"])
    made["image"] = image
    pdf = os.path.join(directory, "two-pages.pdf")
    first, second = Image.open(image), Image.open(page_two)
    first.save(pdf, save_all=True, append_images=[second], resolution=150)
    made["pdf"] = pdf

    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        video = os.path.join(directory, "burned-in.mp4")
        font = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
        filters = []
        if os.path.exists(font):
            filters = [
                f"drawtext=fontfile={font}:text='TEXT AT THE TOP':x=60:y=40:"
                f"fontsize=34:fontcolor=white:box=1:boxcolor=black",
                f"drawtext=fontfile={font}:text='BURNED IN SUBTITLE':x=60:y=h-90:"
                f"fontsize=34:fontcolor=white:box=1:boxcolor=black",
            ]
        command = [ffmpeg, "-y", "-f", "lavfi", "-i",
                   "color=c=0x203040:size=640x360:rate=15:duration=4"]
        if filters:
            command += ["-vf", ",".join(filters)]
        command += ["-c:v", "libx264", "-pix_fmt", "yuv420p", video]
        try:
            subprocess.run(command, check=True, capture_output=True)
            made["video"] = video
        except (subprocess.CalledProcessError, OSError):
            pass
        clip = os.path.join(directory, "clip.mp4")
        try:
            subprocess.run(
                [ffmpeg, "-y", "-f", "lavfi", "-i",
                 "testsrc=size=320x240:rate=15:duration=2",
                 "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
                 "-shortest", clip], check=True, capture_output=True)
            made["clip"] = clip
        except (subprocess.CalledProcessError, OSError):
            pass

    subtitles = os.path.join(directory, "demo.srt")
    with open(subtitles, "w", encoding="utf-8") as handle:
        handle.write(
            "1\n00:00:00,000 --> 00:00:02,000\nHello from the engine contract.\n\n"
            "2\n00:00:02,200 --> 00:00:04,500\nThis is the second line of speech.\n")
    made["subtitles"] = subtitles
    arabic = os.path.join(directory, "demo-ar.srt")
    with open(arabic, "w", encoding="utf-8") as handle:
        handle.write(
            "1\n00:00:00,000 --> 00:00:02,400\nأهلاً بيك في التطبيق.\n\n"
            "2\n00:00:02,600 --> 00:00:05,000\nدي التجربة التانية للصوت.\n")
    made["subtitles_ar"] = arabic
    return made


def subtitle_seconds(path: str) -> float | None:
    """The last cue's end, so a dub's cost can be estimated before it runs."""

    last = None
    try:
        with open(path, "r", encoding="utf-8") as handle:
            for line in handle:
                if "-->" not in line:
                    continue
                end = line.split("-->")[1].strip().split(" ")[0]
                hours, minutes, rest = end.replace(",", ".").split(":")
                last = int(hours) * 3600 + int(minutes) * 60 + float(rest)
    except (OSError, ValueError, IndexError):
        return None
    return last


# ---------------------------------------------------------------------------
# the five jobs
# ---------------------------------------------------------------------------

def jobs_for(media: dict) -> list[dict]:
    out = []
    if media.get("image"):
        out.append({"name": "image read", "operation": "read",
                    "inputs": {"image": media["image"]},
                    "options": {"lang": "en"},
                    "quantity": Quantity(images=1)})
    if media.get("pdf"):
        out.append({"name": "PDF read", "operation": "read",
                    "inputs": {"pdf": media["pdf"]},
                    "options": {"lang": "en"},
                    "quantity": Quantity(pages=2)})
    if media.get("video"):
        out.append({"name": "video read", "operation": "read",
                    "inputs": {"video": media["video"]},
                    "options": {"lang": "en"}, "measure": media["video"]})
    if media.get("subtitles"):
        seconds = subtitle_seconds(media["subtitles"])
        out.append({"name": "dub", "operation": "dub",
                    "inputs": {"subtitles": media["subtitles"]},
                    "options": {"languages": [{"tag": "en"}], "format": "mp3"},
                    "quantity": Quantity(audio_seconds=seconds)})
    if media.get("clip"):
        out.append({"name": "media conversion", "operation": "convert",
                    "inputs": {"media": media["clip"]},
                    "options": {"intent": "video", "target_format": "mkv"},
                    "quantity": None})
    return out


def online_provider(link: EngineLink) -> str:
    """The provider an engine in this fleet declares as online, if any.

    Contract 1.5: a dub names its provider and affirms consent, because the app
    has to ask before subtitle text leaves the machine. The layer names the
    provider the package itself says is online; it does not pick one for an
    engine that never declared one.
    """
    for handle in link.handles:
        try:
            with open(os.path.join(handle.directory, "manifest.json"),
                      encoding="utf-8") as opened:
                document = json.load(opened)
        except (OSError, ValueError):
            continue
        for row in document.get("providers") or []:
            if isinstance(row, dict) and row.get("id") and row.get("network") is True:
                return str(row["id"])
    return ""


def run_jobs(link: EngineLink, jobs: list[dict], output_base: str,
             brand: Brand, echo=print) -> list[dict]:
    records = []
    for job in jobs:
        quantity = job.get("quantity")
        options = dict(job.get("options") or {})
        if job["operation"] == "dub" and not options.get("provider"):
            provider = online_provider(link)
            if provider:
                options["provider"] = provider
                options["online_consent"] = True
        if job.get("measure"):
            # The duration comes from the engine whose operation is to read
            # media, not from the layer guessing at a container.
            quantity = link.measure_media(job["measure"])
            echo(f"\n{job['name']}: the media is "
                 f"{quantity.media_seconds or 'an unknown number of'} seconds "
                 f"(from the probe engine)")
        request = Request(operation=job["operation"], inputs=job["inputs"],
                          options=options,
                          output_base=os.path.join(output_base, job["name"].replace(" ", "-")),
                          quantity=quantity)
        record = {"name": job["name"], "operation": job["operation"]}
        echo("")
        echo("=" * 78)
        echo(job["name"].upper())
        echo("=" * 78)
        try:
            plan = link.route(request)
        except RouteRefused as exc:
            record.update({"routed": False, "sentence": exc.sentence,
                           "reasons": [a.__dict__ for a in exc.reasons]})
            echo("REFUSED: " + exc.sentence)
            records.append(record)
            continue
        echo("engine:  " + plan.engine_id + f" ({plan.engine_kind})")
        echo("reason:  " + plan.reason)
        for decision in plan.decisions:
            echo(f"  - {decision.dimension}: {decision.chosen!r} ({decision.reason})")
        for alternative in plan.alternatives[:6]:
            where = alternative.engine_id or "-"
            echo(f"  x {where} {alternative.option or ''} "
                 f"{alternative.value if alternative.value is not None else ''}: "
                 f"{alternative.reason}")
        if len(plan.alternatives) > 6:
            echo(f"  x ... and {len(plan.alternatives) - 6} more, all kept in the record")
        echo("cost:    " + plan.cost_reason)
        if plan.estimate_ms is not None:
            echo(f"estimate {plan.estimate_ms} ms for this job")
        record.update({"routed": True, "plan": plan.as_dict(),
                       "plan_sentence": link.plan_sentence(plan)})

        progress_seen = []

        def progress(event):
            progress_seen.append(event)
            if len(progress_seen) % 25 == 0 or event.fraction in (0.0, 1.0):
                echo(f"    progress {event.stage}: "
                     f"{event.done}/{event.total} ({event.fraction})")

        outcome = link.run(plan, progress=progress)
        record.update({"outcome": outcome.as_dict(),
                       "sentence": link.outcome_sentence(outcome),
                       "file_sentences": link.file_sentences(outcome),
                       "verified": outcome.verified,
                       "progress_events": len(progress_seen)})
        echo("status:  " + outcome.status + f"  ({outcome.duration_ms:.0f} ms)")
        echo("says:    " + link.outcome_sentence(outcome))
        if not outcome.conforming:
            for line in link.conformance_sentences(outcome):
                echo("  contract " + line)
        for line in link.file_sentences(outcome):
            echo("  file     " + line)
        for output in outcome.outputs:
            echo(f"  output {output.kind} {output.file_name} "
                 f"{output.actual_size if output.actual_size is not None else '?'} bytes "
                 f"verified={output.verified} :: {output.readback or output.problem or ''}")
        if outcome.report.present:
            kind = outcome.report.kind
            detail = (outcome.report.path if kind == "path" else "in the result")
            echo(f"  report  {kind} {detail}")
        for row in outcome.errors:
            echo(f"  error   {row.code}: {row.detail}")
        for warning in outcome.warnings[:3]:
            echo(f"  warning {warning}")
        echo(f"  workspace {outcome.workspace}")
        records.append(record)
    return records


# ---------------------------------------------------------------------------

def expand_engines(paths: list[str]) -> list[str]:
    """Engine directories: the paths given, or the engine packages inside them."""

    found: list[str] = []
    for path in paths:
        path = os.path.abspath(os.path.expanduser(path))
        if os.path.exists(os.path.join(path, "manifest.json")):
            found.append(path)
            continue
        children = []
        if os.path.isdir(path):
            for name in sorted(os.listdir(path)):
                child = os.path.join(path, name)
                if not os.path.isdir(child):
                    continue
                if os.path.exists(os.path.join(child, "manifest.json")):
                    children.append(child)
                elif any(os.path.exists(os.path.join(child, sub, "__init__.py"))
                         for sub in os.listdir(child) if os.path.isdir(os.path.join(child, sub))):
                    children.append(child)
        found.extend(children or [path])
    return found


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engines", nargs="+", required=True,
                        help="engine package directories, or directories holding them")
    parser.add_argument("--state", required=True, help="the app's engine state directory")
    parser.add_argument("--out", required=True, help="where job output may be written")
    parser.add_argument("--media", default=None, help="a directory of sample media")
    parser.add_argument("--make-media", action="store_true",
                        help="make the sample media with PIL and ffmpeg")
    parser.add_argument("--product", default=PRODUCT)
    parser.add_argument("--live", action="store_true",
                        help="ask the engines for a live capability answer")
    parser.add_argument("--json", action="store_true", help="print the record as JSON")
    parser.add_argument("--report", default=None, help="write a markdown report here")
    parser.add_argument("--show-choices", action="store_true",
                        help="print every option each engine offers, with its cost")
    args = parser.parse_args(argv)

    brand = Brand(args.product)
    directories = expand_engines(args.engines)
    media_dir = os.path.abspath(args.media or os.path.join(args.out, "media"))
    media = make_media(media_dir) if args.make_media or not args.media else {}
    if args.media and not args.make_media:
        media = {"image": os.path.join(args.media, "page-one.png"),
                 "pdf": os.path.join(args.media, "two-pages.pdf"),
                 "video": os.path.join(args.media, "burned-in.mp4"),
                 "subtitles": os.path.join(args.media, "demo.srt"),
                 "clip": os.path.join(args.media, "clip.mp4")}
        media = {k: v for k, v in media.items() if os.path.exists(v)}

    # `--json` is a stream, so it carries the record and nothing else: the human
    # rendering is what the default does. A flag that prints both is a stream
    # nothing can parse.
    say = (lambda *a, **k: None) if args.json else print
    before = {path: state.tree_digest(path) for path in directories}
    allowed = [args.state, args.out]
    watched = watched_roots()
    disk_before, truncated_before = snapshot(watched, allowed)
    started = time.time()
    link = EngineLink(engine_dirs=directories, state_root=args.state, brand=brand,
                      live=args.live)
    handles = link.discover()
    say(f"{brand.product}: {len(handles)} engine(s) loaded from {len(directories)} "
          f"director(ies)")
    for handle in link.handles:
        say("  " + link.load_sentence(handle) +
              (f"  [manifest from {handle.info.manifest_source}]" if
               handle.info.manifest_source != "file" else ""))
        for note in handle.notes:
            say("    note: " + note)
        capability = handle.capability(live=args.live)
        current = [c for c in capability.costs if c.state == "current"]
        under = capability.state.under(link.state_root)
        say(f"    operations {[o.id for o in capability.operations]} "
              f"costs {len(capability.costs)} ({len(current)} current) "
              f"languages {len(capability.languages or [])}")
        say(f"    state directory given: {handle.state_dir}; the engine's own "
              f"files: {len(capability.state.files)}, all under the app's root: {under}")
    for failure in link.failures:
        say(f"  FAILED {failure.code}: {failure.detail}")

    if args.show_choices and not args.json:
        print_choices(link)
    if not media:
        print("no sample media: pass --make-media or --media", file=sys.stderr)
        return 2
    records = run_jobs(link, jobs_for(media), args.out, brand, echo=say)

    after = {path: state.tree_digest(path) for path in directories}
    changed = [path for path in before if before[path] != after[path]]
    disk_after, truncated_after = snapshot(watched, allowed)
    strays = new_files(disk_before, disk_after)
    truncated = truncated_before or truncated_after
    root = os.path.abspath(args.state)
    out_root = os.path.abspath(args.out)
    declared_outside = {handle.engine_id: outside_the_state(handle.capability(live=False),
                                                            root)
                        for handle in link.handles}
    say("")
    say("=" * 78)
    say("WHAT THE RUN PROVED")
    say("=" * 78)
    say(f"engine packages unchanged: {'yes' if not changed else 'NO: ' + str(changed)}")
    say(f"state files under {root}: {len(link.state_files())}")
    if truncated:
        say(f"files created outside {root} and {out_root}: not fully checked — the "
              f"snapshot of {', '.join(watched)} hit its {WATCH_LIMIT}-file limit")
    else:
        say(f"files created outside {root} and {out_root} while the jobs ran: "
              f"{len(strays)}" + (f" {strays[:5]}" if strays else ""))
    say("engine-declared state files outside the root: "
          + (", ".join(f"{engine} {len(paths)}"
                       for engine, paths in declared_outside.items() if paths)
             or "none"))
    say(f"outputs under {out_root}")
    ok = [r for r in records if r.get("routed") and r.get("outcome", {}).get("status") == "ok"]
    say(f"jobs routed and ok: {len(ok)} of {len(records)}")
    findings: dict[str, int] = {}
    for record in records:
        outcome = record.get("outcome") or {}
        for row in outcome.get("conformance") or []:
            findings[(record.get("plan") or {}).get("engine", "?")] = \
                findings.get((record.get("plan") or {}).get("engine", "?"), 0) + 1
    if findings:
        say("contract findings by engine: " + ", ".join(
            f"{engine} {count}" for engine, count in sorted(findings.items())))
    for record in records:
        status = (record.get("outcome") or {}).get("status", "refused")
        say(f"  {record['name']:16s} {status:10s} "
              f"{(record.get('plan') or {}).get('engine', '-')}")
    say(f"took {time.time() - started:.1f} s")

    if args.report:
        write_report(args.report, brand, link, records, changed, strays, before, after,
                     declared_outside=declared_outside, truncated=truncated,
                     watched=watched, allowed=allowed)
        say("report: " + args.report)
    if args.json:
        print(json.dumps({"engines": [h.engine_id for h in link.handles],
                          "failures": [f.as_error() for f in link.failures],
                          "jobs": records,
                          "engine_packages_changed": changed,
                          "files_outside_the_two_directories": strays,
                          "snapshot_truncated": truncated,
                          "engine_state_outside_root": {
                              engine: paths
                              for engine, paths in declared_outside.items() if paths}},
                         default=str, indent=1))
    problems = [r for r in records if not r.get("routed")
                or r.get("outcome", {}).get("status") != "ok"]
    outside = strays or any(declared_outside.values())
    return 0 if not problems and not changed and not outside and not truncated else 1


def print_choices(link: EngineLink) -> None:
    """Every option each engine offers, with the cost the engine itself states."""

    for handle in link.handles:
        print("")
        print(f"CHOICES FROM {handle.engine_id}")
        for operation in [row.id for row in handle.info.operations]:
            offered = link.choices(operation, engine_id=handle.engine_id)
            groups: dict[str, list] = {}
            for choice in offered:
                groups.setdefault(choice.dimension, []).append(choice)
            for dimension, rows in groups.items():
                print(f"  {operation}/{dimension}: {len(rows)} offered")
                for row in rows[:4]:
                    print(f"    - {row.value}: {row.label}  [{row.cost_text or 'no cost'}]")
                if len(rows) > 4:
                    print(f"    ... and {len(rows) - 4} more")


def write_report(path: str, brand: Brand, link: EngineLink, records: list[dict],
                 changed: list[str], strays: list[str], before: dict, after: dict,
                 declared_outside: dict | None = None, truncated: bool = False,
                 watched: list[str] | None = None, allowed: list[str] | None = None) -> None:
    lines = [f"# {brand.product}: the engine layer against three real engines", ""]
    lines.append("Run at " + time.strftime("%Y-%m-%d %H:%M:%S"))
    lines.append("")
    lines.append("## Engines loaded")
    for handle in link.handles:
        info = handle.info
        lines.append(f"- **{info.engine_id}** {info.version} "
                     f"({info.kind or 'no kind declared'}), manifest "
                     f"from {info.manifest_source}, state at `{handle.state_dir}`")
    for failure in link.failures:
        lines.append(f"- FAILED `{failure.code}`: {failure.detail}")
    lines.append("")
    lines.append("## Jobs")
    for record in records:
        lines.append("")
        lines.append(f"### {record['name']}")
        if not record.get("routed"):
            lines.append("Refused: " + record.get("sentence", ""))
            continue
        plan = record["plan"]
        lines.append(f"- engine: `{plan['engine']}` ({plan['engine_kind']})")
        lines.append(f"- reason: {plan['reason']}")
        for decision in plan["decisions"]:
            lines.append(f"- chose {decision['dimension']} = `{decision['chosen']}` "
                         f"({decision['reason']})")
        for alternative in plan["alternatives"]:
            where = alternative.get("engine_id") or "-"
            option = alternative.get("option") or ""
            value = alternative.get("value")
            label = f" {option} `{value}`" if value is not None else ""
            lines.append(f"- rejected {where}{label}: {alternative['reason']}")
        lines.append(f"- cost: {plan['cost_reason']}")
        outcome = record["outcome"]
        lines.append(f"- status: **{outcome['status']}**, "
                     f"{outcome['duration_ms']:.0f} ms run"
                     + (f", waited {outcome['lock_wait_ms']:.0f} ms for the lock"
                        if outcome.get("lock_wait_ms") else ""))
        lines.append(f"- {record['sentence']}")
        for sentence in record.get("file_sentences") or []:
            lines.append(f"  - {sentence}")
        for output in outcome["outputs"]:
            lines.append(f"  - `{output['kind']}` {os.path.basename(output['path'] or '')} "
                         f"{output['actual_size']} bytes, verified={output['verified']}"
                         + (f" :: the engine read back: {output['readback']}"
                            if output.get("readback") else ""))
        if outcome["report"]["present"]:
            lines.append(f"  - result document: {outcome['report']['kind']} "
                         f"{outcome['report'].get('path') or 'in the result'}")
        for row in outcome["errors"]:
            lines.append(f"  - error `{row['code']}`: {row['detail']}")
    lines.append("")
    lines.append("## Nothing written outside the two directories")
    lines.append(f"- engine packages unchanged: {'yes' if not changed else changed}")
    if truncated:
        lines.append(f"- files created outside {allowed}: **not fully checked** — the "
                     f"snapshot of {watched} hit its {WATCH_LIMIT}-file limit")
    else:
        lines.append(f"- files created outside {allowed} while the jobs ran: "
                     f"{len(strays)}" + (f" — {strays[:5]}" if strays else ""))
    lines.append(f"- engine-declared state files outside the state root: "
                 + (", ".join(f"{engine} {len(paths)}"
                              for engine, paths in (declared_outside or {}).items()
                              if paths) or "none"))
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
