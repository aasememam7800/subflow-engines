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
    generated = capability.get("recorded_at", "")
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
            # The shipped report names the program, not the packer's path: a
            # record that says where it ran is true only on the machine that
            # ran it. The real path is printed to the console instead.
            ["ffmpeg", "`<ffmpeg>`"],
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
            f"{summary.get('checks', len(results))} checks over "
            f"{summary.get('containers_attempted', 0)} containers: "
            f"{len(verified)} verified, {summary.get('failed_declared', 0)} could "
            f"not be written on a kind the container claims, "
            f"{summary.get('failed_probed', 0)} on a kind it never claimed, "
            f"{len(unreadable)} written but not readable back, "
            f"{len(excluded)} excluded. Rows and containers are different counts: "
            f"one container can hold several kinds of stream."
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
        containers = summary.get("containers_attempted", 0)
        out.append(
            f"Containers with at least one stream written and read back: "
            f"{summary.get('containers_verified', 0)} of {containers}. "
            f"{summary.get('containers_written_unreadable_only', 0)} more were "
            "written but never read back, so they count in the denominator and "
            "not in the verified number."
        )
        headerless = summary.get("headerless_verified", 0)
        if headerless:
            out.append("")
            out.append(
                f"{headerless} of the verified rows are headerless formats (raw "
                "PCM and the like). Their files carry no header, so the read-back "
                "named the format explicitly: those rows prove the muxer wrote "
                "bytes that decode as that raw format, not that the file "
                "identifies itself."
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
            declared_failures = [item for item in failed if item.get("declared", True)]
            probed_failures = [item for item in failed if not item.get("declared", True)]
            rows = [
                [item["muxer"], item["intent"], item["extension"],
                 (item["detail"] or "").replace("\n", " ")[:140]]
                for item in sorted(declared_failures,
                                   key=lambda item: (item["intent"], item["muxer"]))
            ]
            out.append(_table(["container", "intent", "ext", "reason"], rows[:60]))
            if len(rows) > 60:
                out.append("")
                out.append(f"{len(rows) - 60} more failures are in `data/audit.json`.")
            if probed_failures:
                out.append("")
                out.append(
                    f"{len(probed_failures)} more failures were on kinds the "
                    "container never claimed to take (for example a subtitle "
                    "track in an audio container). They are recorded, and they "
                    "are the reason plan refuses those targets, but they are not "
                    "a fault in the build."
                )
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
            f"Extensions with a file this engine wrote and read back: "
            f"{len(proven_extensions)}. For the {headerless} headerless rows the "
            "read-back named the format, so those extensions prove the muxer "
            "wrote bytes, not that the file identifies itself."
            if headerless else
            f"Extensions with a file this engine wrote and read back: "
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
    sources = capability.get("extension_sources", {})
    demuxer_declared = len(sources.get("demuxer_declared", []))
    muxer_only = len(sources.get("muxer_declared_only", []))
    out.append(
        f"- **Reading: {counts['read_extensions']} declared file extensions** "
        f"({demuxer_declared} named by a demuxer, {muxer_only} named only by the "
        "matching muxer). At runtime the engine probes the actual file, so a file "
        "whose extension is missing from the list still opens when its content is "
        "recognised - the extension list is a fast check, not the gate."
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
            f"{audit.get('summary', {}).get('containers_verified', 0)} containers if "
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
    fields = ["muxer", "intent", "status", "extension", "declared", "audio_codec",
              "video_codec", "subtitle_codec", "params", "identified",
              "output_bytes", "elapsed_s", "readback", "detail"]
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
                "declared": item.get("declared", True),
                "params": json.dumps(item.get("params", {}), sort_keys=True),
                "identified": ",".join(item.get("identified", [])),
                "audio_codec": codecs.get("audio", ""),
                "video_codec": codecs.get("video", ""),
                "subtitle_codec": codecs.get("subtitle", ""),
                "output_bytes": item.get("output_bytes", 0),
                "elapsed_s": item.get("elapsed_s", 0),
                "readback": item.get("readback", ""),
                "detail": (item.get("detail") or "").replace("\n", " "),
            })


def merge_runs(paths: list[str]) -> dict:
    """Merge several whole audit passes into one table, sample per pass.

    Three runs back to back measure repeatability inside one second; the
    variation that matters lives across minutes and across load. So a sample
    is one pass's elapsed time for that row, and the passes are spaced apart.
    """

    from .audit import AuditResult, summarise

    passes = []
    build = {}
    stamps = []
    for path in paths:
        with open(path, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
        build = payload.get("build", build) or build
        stamps.append(payload.get("recorded_at") or "")
        passes.append({(item["muxer"], item["intent"]): item
                       for item in payload.get("results", [])})

    order = []
    for rows in passes:
        for key in rows:
            if key not in order:
                order.append(key)

    results = []
    for key in order:
        seen = [rows[key] for rows in passes if key in rows]
        ok = [item for item in seen if item.get("status") == "verified"]
        base = dict(ok[0] if ok else seen[0])
        if ok:
            base["samples_s"] = [round(item.get("elapsed_s") or 0.0, 3)
                                 for item in ok]
            base["samples_bytes"] = [item.get("output_bytes") or 0 for item in ok]
            base["elapsed_s"] = sorted(base["samples_s"])[len(base["samples_s"]) // 2]
            base["output_bytes"] = sorted(base["samples_bytes"])[
                len(base["samples_bytes"]) // 2]
        results.append(AuditResult(
            muxer=base["muxer"], intent=base["intent"], status=base["status"],
            extension=base.get("extension", ""), codecs=base.get("codecs", {}),
            params=base.get("params", {}),
            output_bytes=base.get("output_bytes", 0),
            elapsed_s=base.get("elapsed_s", 0.0),
            wall_s=base.get("wall_s", 0.0),
            samples_s=base.get("samples_s", []),
            samples_bytes=base.get("samples_bytes", []),
            readback=base.get("readback", ""), detail=base.get("detail", ""),
            attempts=base.get("attempts", 0),
            identified=base.get("identified", []),
            declared=base.get("declared", True),
            headerless=base.get("headerless", False),
            # A merged row keeps the revision that measured it, so the pack
            # check can still tell a row this code produced from one it did not.
            measured_by=base.get("measured_by", ""),
            measured_on=base.get("measured_on", ""),
        ))
    return {"schema": "formats-engine/audit/2",
            "recorded_at": max(stamps) if stamps else "",
            # How many passes this table is the merge of. A reader can count the
            # rows but not the passes: the rows of three passes are one row each,
            # so without this field "three spaced passes" is a claim in a
            # document rather than something the artefact carries.
            "passes": len(passes),
            "build": build, "summary": summarise(results),
            "results": [item.as_dict() for item in results]}


def merge_audits(paths: list[str]) -> dict:
    """Join shard tables into one, keeping what each row says about itself.

    A row's `measured_by` and `measured_on` are part of the row, not decoration
    on the table: dropping them here would leave a table whose rows cannot say
    which code judged them or which build they describe, which is exactly what
    the engine reads before it publishes a cost. Parts measured by different
    builds or by different measuring code are refused rather than joined,
    because the merged table would name one build and hold rows from two.
    """

    results: list[dict] = []
    build = {}
    stamps: list[str] = []
    for path in paths:
        with open(path, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
        if payload.get("recorded_at"):
            stamps.append(payload["recorded_at"])
        part_build = payload.get("build") or {}
        for key in ("identity", "measurement_code"):
            seen = build.get(key)
            if seen and part_build.get(key) and part_build.get(key) != seen:
                raise ValueError(
                    f"merge_audits: {path} was measured by {key} "
                    f"{part_build.get(key)}, the parts before it by {seen}; "
                    "re-measure the shards together")
        build = part_build or build
        results.extend(payload.get("results", []))
    from .audit import AuditResult, summarise

    objects = [
        AuditResult(
            muxer=item["muxer"],
            intent=item["intent"],
            status=item["status"],
            extension=item.get("extension", ""),
            codecs=item.get("codecs", {}),
            params=item.get("params", {}),
            output_bytes=item.get("output_bytes", 0),
            elapsed_s=item.get("elapsed_s", 0.0),
            wall_s=item.get("wall_s", 0.0),
            samples_s=item.get("samples_s", []),
            samples_bytes=item.get("samples_bytes", []),
            readback=item.get("readback", ""),
            detail=item.get("detail", ""),
            attempts=item.get("attempts", 0),
            identified=item.get("identified", []),
            declared=item.get("declared", True),
            headerless=item.get("headerless", False),
            measured_by=item.get("measured_by", ""),
            measured_on=item.get("measured_on", ""),
        )
        for item in results
    ]
    return {
        "schema": "formats-engine/audit/2",
        # When the latest number in this table was measured, which is what the
        # field means everywhere else. A merge measures nothing, so it has no
        # clock of its own to write here; `stamps` holds each part's stamp.
        "recorded_at": max([stamp for stamp in stamps if stamp] or [""]),
        "build": build,
        "summary": summarise(objects),
        "results": [item.as_dict() for item in objects],
    }
