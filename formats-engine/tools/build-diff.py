"""Diff two audit row sets: what one ffmpeg build does that another does not.

    python3 build-diff.py mine.json theirs.json [--json out.json]

One row per (container, intent), with the outcome in each build and a status:

    same               both builds reached the same outcome
    builder-only-fail  the builder's build failed a row the other build reached
    other-only-fail    the other build failed a row the builder's build reached
    absent-either-side the row exists in one audit and not the other

"Builder" is the first file, "other" the second, so a run on the runner's gyan
answers "which of the 94 are the code and which are the build" in one table.
"""
import argparse
import json
import sys

STATES = ("verified", "failed", "written_unreadable", "excluded")

# What a failed row's own words say about why it failed. The audit records the
# status and the detail, not a cause, so this is a reading of the detail rather
# than a field: a way to sort a pile of failures into a handful of questions,
# not a verdict.
BUCKETS = (
    ("no_encoder", ("no encoder", "encoder not found", "unknown encoder",
                    "requested output format", "encoder (codec")),
    ("muxer_refused", ("nothing was written", "nothing was encoded",
                       "could not open encoder", "invalid argument")),
    ("readback_failed", ("does not decode", "does not probe", "does not "
                         "read back", "has streams", "no streams")),
    ("truncated_or_damaged", ("truncated", "damaged", "premature")),
    ("codec_unavailable", ("undecodable", "no decoder", "not supported",
                           "unsupported codec")),
)


def classify(row):
    """A bucket for a row that is not verified, from its own detail text."""

    if row is None:
        return None
    if row.get("status") == "verified":
        return None
    if row.get("status") == "excluded":
        return "excluded_by_policy"
    text = ((row.get("detail") or "") + " " + (row.get("reason") or "")).lower()
    for name, needles in BUCKETS:
        if any(needle in text for needle in needles):
            return name
    return "unclassified"


def load(path):
    with open(path, "r", encoding="utf-8") as handle:
        payload = json.load(handle)
    build = payload.get("build") or {}
    rows = {}
    for row in payload.get("results", []):
        rows[(row.get("muxer"), row.get("intent"))] = row
    return build, rows


def status_of(mine, theirs):
    if mine is None or theirs is None:
        return "absent-either-side"
    if mine.get("status") == theirs.get("status"):
        return "same"
    if mine.get("status") == "verified":
        return "other-only-fail"
    if theirs.get("status") == "verified":
        return "builder-only-fail"
    return "same"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mine")
    parser.add_argument("theirs")
    parser.add_argument("--json", default=None)
    args = parser.parse_args(argv)

    my_build, mine = load(args.mine)
    their_build, theirs = load(args.theirs)
    keys = sorted(set(mine) | set(theirs), key=lambda key: (key[0] or "", key[1] or ""))
    rows = []
    for key in keys:
        a, b = mine.get(key), theirs.get(key)
        rows.append({
            "container": key[0],
            "intent": key[1],
            "builder": (a or {}).get("status"),
            "other": (b or {}).get("status"),
            "status": status_of(a, b),
            "builder_reason": (a or {}).get("reason") or (a or {}).get("detail") or "",
            "other_reason": (b or {}).get("reason") or (b or {}).get("detail") or "",
        })

    counts = {}
    for row in rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    print("builder: %s %s identity %s" % (my_build.get("version"), my_build.get("ffmpeg"),
                                          my_build.get("identity")))
    print("other:   %s %s identity %s" % (their_build.get("version"),
                                          their_build.get("ffmpeg"),
                                          their_build.get("identity")))
    print("%d rows: %s" % (len(rows), ", ".join("%s %d" % item
                                                for item in sorted(counts.items()))))
    failures = {}
    for key in keys:
        row = theirs.get(key) or mine.get(key)
        bucket = classify(row)
        if bucket:
            failures[bucket] = failures.get(bucket, 0) + 1
    if failures:
        print("non-verified rows by what their detail says: "
              + ", ".join("%s %d" % item for item in sorted(failures.items())))
    print()
    for row in rows:
        if row["status"] in ("same",) and row["builder"] != "verified":
            continue
        print("%-10s %-8s %-18s %-16s %-16s %s"
              % (row["container"], row["intent"], row["status"],
                 row["builder"] or "-", row["other"] or "-",
                 (row["other_reason"] if row["status"] == "builder-only-fail"
                  else row["builder_reason"])[:60]))
    if args.json:
        with open(args.json, "w", encoding="utf-8") as handle:
            json.dump({"builder": my_build, "other": their_build,
                       "counts": counts, "rows": rows}, handle, indent=1)
        print()
        print("wrote %s" % args.json)
    return 0


if __name__ == "__main__":
    sys.exit(main())
