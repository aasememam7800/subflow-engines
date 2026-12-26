"""Print what an audit measured, name every container that did not verify, and
show a chosen set of containers whether or not they verified.

The audit writes one row per attempt. The counts alone say a build failed
somewhere; the row's own `detail` says where. This prints both, so a surprising
audit can be read straight out of the job log instead of out of an artifact
download.

`--show` exists for the containers a change was made for. A container that
verifies prints nothing in the failure list, so without it a run cannot say
whether the thing that was fixed is still fixed on that build.

It exits 0 even when containers failed: which containers a given FFmpeg build
can write is data the engine exists to measure, not a test result. The test
suite is what decides whether a run passes.
"""
from __future__ import annotations

import argparse
import json
import sys


def _matches(video: str, wanted: list[str]) -> bool:
    """True when a recorded video encoder or codec is one of `wanted`.

    The recorded value is an encoder name (libx264, h264_qsv), so matching the
    codec name alone misses every row it was asked about.
    """
    value = video.lower()
    for codec in wanted:
        codec = codec.lower()
        if codec in value:
            return True
        digits = codec.lstrip("h")
        if digits.isdigit() and digits in value:
            return True
        if codec in ("h265", "hevc") and "hevc" in value:
            return True
    return False


def row_line(row: dict) -> str:
    codecs = row.get("codecs") or {}
    audio = codecs.get("audio") or "-"
    video = codecs.get("video") or "-"
    detail = " ".join(str(row.get("detail") or "").split())[:160]
    return (f"  {str(row.get('status')):<18} {str(row.get('muxer')):<16} "
            f"{str(row.get('intent')):<8} audio={audio:<12} video={video:<12} {detail}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", nargs="?", default="data/audit.json")
    parser.add_argument("--show", default="",
                        help="comma-separated muxers to print whether or not they verified")
    parser.add_argument("--show-codecs", default="",
                        help="comma-separated video codecs to print every row for, verified or not")
    parser.add_argument("--require-runner", action="store_true",
                        help="refuse to print an audit file that a different FFmpeg build measured")
    args = parser.parse_args()

    with open(args.path, encoding="utf-8") as fh:
        doc = json.load(fh)
    rows = doc.get("results", [])
    build = doc.get("build") or {}
    print(f"build: {build.get('version') or build}")
    print(f"checks: {len(rows)}  summary: {doc.get('summary')}")

    if args.require_runner:
        # The repository ships an audit file measured somewhere else. Printing
        # that one as this run's measurement is worse than printing nothing.
        import subprocess
        line = subprocess.run(["ffmpeg", "-version"], capture_output=True, text=True).stdout.splitlines()[0]
        version = str(build.get("version") or "")
        if version and version not in line:
            print(f"refusing: this audit file was measured by {version}, "
                  f"not by the FFmpeg on this runner ({line.strip()})")
            return 2

    codecs = [c.strip() for c in args.show_codecs.split(",") if c.strip()]
    if codecs:
        print(f"rows whose recorded video encoder or codec contains one of {', '.join(codecs)}:")
        for row in rows:
            params = row.get("params") or {}
            video = params.get("video_codec") or (row.get("codecs") or {}).get("video") or ""
            if _matches(video, codecs):
                print(row_line(row))

    watched = [m.strip() for m in args.show.split(",") if m.strip()]
    if watched:
        print(f"watched containers ({', '.join(watched)}):")
        for row in rows:
            if row.get("muxer") in watched:
                print(row_line(row))

    bad = [r for r in rows if r.get("status") != "verified"]
    if not bad:
        print("every attempt verified")
        return 0
    print(f"{len(bad)} row(s) did not verify:")
    for row in sorted(bad, key=lambda r: (str(r.get("status")), str(r.get("muxer")))):
        print(row_line(row))
    return 0


if __name__ == "__main__":
    sys.exit(main())
