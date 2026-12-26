"""Compose the human report from a capability table and an audit."""

from __future__ import annotations

import csv
import datetime as _dt
import json
import os

from .audit import EXCLUDED_MUXERS, FAILED, VERIFIED, WRITTEN_UNREADABLE


def _table(headers: list[str], rows: list[list[object]]) -> str:
    lines = ["| " + " | ".join(headers) + " |",
             "| " + " | ".join("---" for _ in headers) + " |"]
    for row in rows:
        lines.append("| " + " | ".join(str(cell).replace("|", "\\|") for cell in row) + " |")
    return "\n".join(lines)


def build_report(capability: dict, audit: dict | None) -> str:
    counts = capability["counts"]
    build = capability["build"]
    generated = capability.get("generated_at", "")
    out: list[str] = []
    out.append("# Formats engine: measured capability report")
    out.append("")
    out.append(
        "Everything below was read out of the FFmpeg build named here, and the "
        "verified column was produced by writing real files and reading them "
        "back. No format is listed as supported because a document says so."
    )
    out.append("")
    out.append("## The build that was measured")
    out.append("")
    out.append(_table(
        ["item", "value"],
        [
            ["ffmpeg", f"`{build['ffmpeg']}`"],
            ["version", build["version"]],
            ["generated", generated],
        ],
    ))
    libraries = [
        name for name in (
            "libx264", "libx265", "libaom", "libdav1d", "libmp3lame", "libopus",
            "libvorbis", "libvpx", "libwebp", "libass", "libfreetype", "libfribidi",
            "libharfbuzz", "libmp3lame",
        )
        if f"enable-{name}" in build.get("configuration", "")
    ]
    out.append("")
    out.append("Libraries enabled in this build that matter for media: "
               + (", ".join(sorted(set(libraries))) or "none of the expected ones")
               + ".")
    out.append("")
    out.append("## What the build declares")
    out.append("")
    out.append(_table(
        ["measure", "count"],
        [
            ["demuxers (read)", counts["demuxers"]],
            ["muxers (write)", counts["muxers"]],
            ["formats that both read and write", counts["formats_both"]],
            ["file extensions it declares readable", counts["read_extensions"]],
            ["file extensions it declares writable", counts["write_extensions"]],
            ["extensions both readable and writable", counts["read_and_write_extensions"]],
            ["audio decoders", counts["audio_decoders"]],
            ["audio encoders", counts["audio_encoders"]],
            ["video decoders", counts["video_decoders"]],
            ["video encoders", counts["video_encoders"]],
            ["subtitle decoders", counts["subtitle_decoders"]],
            ["subtitle encoders", counts["subtitle_encoders"]],
        ],
    ))
    out.append("")

    if audit:
        summary = audit.get("summary", {})
        results = audit.get("results", [])
        verified = [item for item in results if item["status"] == VERIFIED]
        failed = [item for item in results if item["status"] == FAILED]
        unreadable = [item for item in results if item["status"] == WRITTEN_UNREADABLE]
        excluded = [item for item in results if item["status"] == "excluded"]
        out.append("## What the engine verified by writing and reading back")
        out.append("")
        out.append(
            f"{summary.get('attempts', 0)} attempts across "
            f"{summary.get('muxers_attempted', 0)} containers: "
            f"{len(verified)} verified, {len(failed)} could not be written, "
            f"{len(unreadable)} written but not readable back, "
            f"{len(excluded)} excluded."
        )
        out.append("")
        rows = []
        for intent in ("audio", "video", "subtitle"):
            bucket = summary.get("by_intent", {}).get(intent, {})
            if not bucket:
                continue
            rows.append([
                intent,
                bucket.get(VERIFIED, 0),
                bucket.get(WRITTEN_UNREADABLE, 0),
                bucket.get(FAILED, 0),
                bucket.get("excluded", 0),
            ])
        out.append(_table(
            ["intent", "verified", "written not readable", "failed", "excluded"], rows
        ))
        out.append("")
        muxers_all = summary.get("muxers_attempted", 0)
        out.append(
            f"At least one stream written and read back: "
            f"{summary.get('muxers_verified', 0)} of {muxers_all} containers attempted."
        )
        out.append("")

        if unreadable:
            out.append("### Written, but this build cannot read it back")
            out.append("")
            out.append(
                "The muxer produced a file and the build's own tools then "
                "refused it. Writing works; reading does not, so an exported "
                "file of this kind could not be checked by the app itself."
            )
            out.append("")
            rows = [
                [item["muxer"], item["intent"], item["extension"],
                 (item["detail"] or "").replace("\n", " ")[:160]]
                for item in sorted(unreadable, key=lambda item: item["muxer"])
            ]
            out.append(_table(["container", "intent", "ext", "reason"], rows))
            out.append("")

        if failed:
            out.append("### Containers that could not be written")
            out.append("")
            out.append(
                "The build refused, or produced nothing, with the parameters "
                "the engine tried. The reason is the tool's own message. A "
                "failure can mean a missing encoder in this build, or "
                "parameters this audit did not find; it does not prove the "
                "container is unusable in another build."
            )
            out.append("")
            rows = [
                [item["muxer"], item["intent"], item["extension"],
                 (item["detail"] or "").replace("\n", " ")[:160]]
                for item in sorted(failed, key=lambda item: (item["intent"], item["muxer"]))
            ]
            out.append(_table(["container", "intent", "ext", "reason"], rows[:60]))
            if len(rows) > 60:
                out.append("")
                out.append(f"{len(rows) - 60} more failures are in `data/audit.json`.")
            out.append("")

        if excluded:
            out.append("### Excluded on purpose")
            out.append("")
            out.append(
                "Not attempted, with the reason. Network endpoints, pipes, "
                "checksum sinks and segmenters cannot be proven by writing one "
                "local file; an audio container whose declared video codec is "
                "cover art was not given a video stream."
            )
            out.append("")
            seen: dict[str, str] = {}
            for item in sorted(excluded, key=lambda item: item["muxer"]):
                reason = EXCLUDED_MUXERS.get(item["muxer"]) or item.get("detail", "")
                seen.setdefault(item["muxer"], reason)
            rows = [[name, reason] for name, reason in seen.items()]
            out.append(_table(["container", "reason"], rows))
            out.append("")

        proven_extensions = sorted({
            item["extension"] for item in verified if item.get("extension")
        })
        out.append(
            f"Extensions proven by a file this engine wrote and read back: "
            f"{len(proven_extensions)}."
        )
        out.append("")

    proven = set()
    if audit:
        proven = {
            item["extension"] for item in audit.get("results", [])
            if item["status"] == VERIFIED and item.get("extension")
        }
    out.append("## What this lets the app claim")
    out.append("")
    out.append(
        f"- **Reading: {counts['read_extensions']} declared file extensions.** "
        "That is the build's own list. At runtime the engine probes the actual "
        "file, so a file whose extension is missing from the list still opens "
        "when its content is recognised - the extension list is a fast check, "
        "not the gate."
    )
    out.append(
        f"- **Writing: {counts['write_extensions']} declared extensions, "
        f"{len(proven)} of them proven** by writing a file and reading it back "
        "in this build."
    )
    if audit:
        out.append(
            "- **\"300 formats\" is defensible as a reading claim and not as a "
            "writing claim.** The number that can be stood behind for writing is "
            f"{len(proven)} extensions, or "
            f"{audit.get('summary', {}).get('muxers_verified', 0)} containers if "
            "the claim is about containers rather than extensions."
        )
    else:
        out.append(
            "- **A format count needs the audit.** Run it before quoting any number."
        )
    out.append("")
    out.append("## What this does not cover")
    out.append("")
    out.append(
        "- **A different FFmpeg build.** The table belongs to the binary above. "
        "The Windows build the app ships is a different binary: run the same "
        "commands there and its own table is produced."
    )
    out.append(
        "- **Hardware encoders** (NVENC, QSV, AMF). They are absent from this "
        "build and are a runtime property of the machine, not of the format."
    )
    out.append(
        "- **Encrypted or DRM media**, and anything a demuxer rejects by content "
        "even when the extension looks familiar."
    )
    out.append(
        "- **Quality and speed.** This engine says whether a conversion is "
        "possible, not how good or how fast it is."
    )
    out.append(
        "- **Subtitle-only containers carrying video tracks** are tested; "
        "subtitle styling, fonts and burn-in are not part of this piece."
    )
    out.append("")
    out.append("## Reproducing it")
    out.append("")
    out.append("```")
    out.append("python3 -m formats_engine.cli catalog")
    out.append("python3 -m formats_engine.cli audit --shard 0/8   # repeat 1/8 .. 7/8")
    out.append("python3 -m formats_engine.cli merge-audit data/audit-part-*.json")
    out.append("python3 -m formats_engine.cli report")
    out.append("python3 -m unittest discover -s tests -v")
    out.append("```")
    out.append("")
    return "\n".join(out)


def write_report(path: str, capability: dict, audit: dict | None) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(build_report(capability, audit))


def write_audit_csv(path: str, audit: dict) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    fields = ["muxer", "intent", "status", "extension", "audio_codec", "video_codec",
              "subtitle_codec", "output_bytes", "elapsed_s", "readback", "detail"]
    with open(path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for item in audit.get("results", []):
            codecs = item.get("codecs", {})
            writer.writerow({
                "muxer": item["muxer"],
                "intent": item["intent"],
                "status": item["status"],
                "extension": item.get("extension", ""),
                "audio_codec": codecs.get("audio", ""),
                "video_codec": codecs.get("video", ""),
                "subtitle_codec": codecs.get("subtitle", ""),
                "output_bytes": item.get("output_bytes", 0),
                "elapsed_s": item.get("elapsed_s", 0),
                "readback": item.get("readback", ""),
                "detail": (item.get("detail") or "").replace("\n", " "),
            })


def merge_audits(paths: list[str]) -> dict:
    results: list[dict] = []
    build = {}
    for path in paths:
        with open(path, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
        build = payload.get("build", build)
        results.extend(payload.get("results", []))
    from .audit import AuditResult, summarise

    objects = [
        AuditResult(
            muxer=item["muxer"],
            intent=item["intent"],
            status=item["status"],
            extension=item.get("extension", ""),
            codecs=item.get("codecs", {}),
            output_bytes=item.get("output_bytes", 0),
            elapsed_s=item.get("elapsed_s", 0.0),
            readback=item.get("readback", ""),
            detail=item.get("detail", ""),
        )
        for item in results
    ]
    return {
        "schema": "formats-engine/audit/1",
        "generated_at": _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat(),
        "build": build,
        "summary": summarise(objects),
        "results": [item.as_dict() for item in objects],
    }
