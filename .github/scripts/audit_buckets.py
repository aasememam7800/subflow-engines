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

Usage: audit_buckets.py data/audit.json [--examples N]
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
    for name, _count in counts.most_common():
        print(f"-- examples for {name}")
        for row in samples[name]:
            reason = reason_of(row)[:220].replace("\n", " ")
            print(f"   {row.get('muxer')!r} {row.get('intent')!r} "
                  f"{row.get('status')!r}: {reason!r}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
