"""Bucket every row the audit did not verify, by the reason ffmpeg gave.

The counts say this build failed somewhere; the buckets say whether it is the
build's codec set or something a user would hit. The names follow the diff tool
the engine's author described, so the two can be compared:

  no_encoder          ffmpeg has no encoder for the codec this row needs
  codec_unavailable   ffmpeg knows the name but cannot use it here
  muxer_refused       the container would not take the stream at all
  readback_failed     a file was written and could not be read back
  truncated_or_damaged  the run produced a file and stopped early
  excluded_by_policy  the engine excluded the row on purpose, with a reason
  unclassified        none of the above, which is the bucket that matters

The no_encoder bucket gets one extra check, because a codec that exists under
another encoder name produces the same "encoder not found" as a codec the build
lacks: for each row in it, the codec the plan asked for is looked up in
`ffmpeg -encoders` and any encoder that could be the same thing under a
different name is listed beside it. A pair that looks like a match is a defect
in name resolution, not a missing capability.

These buckets are this harness's own computation from the audit's detail text.
They are not the engine author's diff tool and must not be reported as it.

Usage: audit_buckets.py data/audit.json [--examples N] [--encoders PATH]
"""
from __future__ import annotations

import collections
import json
import sys

RULES = (
    ("no_encoder", ("error selecting an encoder", "unknown encoder",
                    "encoder not found", "no such encoder")),
    ("codec_unavailable", ("not currently supported", "codec not supported",
                           "decoder not found", "unsupported codec")),
    ("muxer_refused", ("nothing was written into output file",
                       "could not write header", "not supported in container",
                       "does not support", "invalid argument")),
    ("truncated_or_damaged", ("conversion failed", "encoded 0 frames",
                              "error while opening encoder", "partial file")),
)


def reason_of(row: dict) -> str:
    parts = []
    for key in ("detail", "reason", "error", "stderr", "note"):
        value = row.get(key)
        if isinstance(value, str) and value.strip():
            parts.append(value)
    return " | ".join(parts).lower()


def bucket(row: dict) -> str:
    status = str(row.get("status") or "")
    if status == "written_unreadable":
        return "readback_failed"
    if status == "excluded":
        return "excluded_by_policy"
    text = reason_of(row)
    for name, needles in RULES:
        if any(needle in text for needle in needles):
            return name
    return "unclassified"


def asked_codec(row: dict):
    """The codec name the plan asked ffmpeg for, if the audit recorded it."""
    params = row.get("params") or {}
    intent = str(row.get("intent") or "")
    for key in (f"{intent}_codec", "video_codec", "audio_codec", "subtitle_codec"):
        value = params.get(key)
        if isinstance(value, str) and value:
            return value
    codecs = row.get("codecs") or {}
    value = codecs.get(intent)
    return value if isinstance(value, str) and value else None


def encoders_from(path):
    """name -> description, from `ffmpeg -encoders`."""
    found = {}
    with open(path, encoding="utf-8", errors="replace") as handle:
        for line in handle:
            parts = line.split()
            if len(parts) >= 2 and len(parts[0]) == 6 and set(parts[0]) <= set("VASDXBD."):
                found[parts[1]] = " ".join(parts[2:])
    return found


def alias_candidates(asked: str, encoders: dict):
    """Encoders that could be the asked codec under another name."""
    if not asked or not encoders:
        return []
    asked = asked.lower()
    hits = []
    for name, description in encoders.items():
        low = name.lower()
        if low == asked:
            continue
        if asked in low or low in asked or asked in description.lower():
            hits.append(name)
    return hits[:6]


def main(argv) -> int:
    if len(argv) < 2:
        print("usage: audit_buckets.py data/audit.json [--examples N]")
        return 2
    examples = 5
    if "--examples" in argv:
        examples = int(argv[argv.index("--examples") + 1])
    with open(argv[1], encoding="utf-8") as handle:
        audit = json.load(handle)
    rows = audit.get("results") or []
    counts = collections.Counter()
    by_intent = collections.defaultdict(collections.Counter)
    samples = collections.defaultdict(list)
    for row in rows:
        status = str(row.get("status") or "")
        if status not in ("failed", "written_unreadable"):
            continue
        name = bucket(row)
        counts[name] += 1
        by_intent[name][str(row.get("intent") or "?")] += 1
        if len(samples[name]) < examples:
            samples[name].append(row)
    total = sum(counts.values())
    print(f"rows that did not verify: {total} of {len(rows)}")
    for name, count in counts.most_common():
        intents = dict(by_intent[name])
        print(f"  {name}: {count}  by intent {intents}")
    if "no_encoder" in counts:
        encoders = {}
        if "--encoders" in argv:
            encoders = encoders_from(argv[argv.index("--encoders") + 1])
            print(f"encoder list read: {len(encoders)} encoders")
        asked_rows = [(row, asked_codec(row)) for row in rows
                      if str(row.get("status") or "") == "failed"
                      and bucket(row) == "no_encoder"]
        distinct = sorted({codec for _row, codec in asked_rows if codec})
        print(f"no_encoder rows: {len(asked_rows)}, distinct codecs asked for: {len(distinct)}")
        print("  asked: " + ", ".join(distinct))
        if encoders:
            no_alias, with_alias = [], []
            for codec in distinct:
                candidates = alias_candidates(codec, encoders)
                (with_alias if candidates else no_alias).append((codec, candidates))
            print(f"  asked codecs with no encoder under any other name: {len(no_alias)}")
            print(f"  asked codecs with a candidate under another name: {len(with_alias)}")
            for codec, candidates in with_alias:
                print(f"    {codec!r} -> candidates {candidates}")
            for codec, _candidates in no_alias:
                print(f"    {codec!r} -> nothing in ffmpeg -encoders")
        else:
            print("  no encoder list given, so no name-resolution check was made")
    for name, _count in counts.most_common():
        print(f"-- examples for {name}")
        for row in samples[name]:
            reason = reason_of(row)[:220].replace("\n", " ")
            print(f"   {row.get('muxer')!r} {row.get('intent')!r} "
                  f"{row.get('status')!r}: {reason!r}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
