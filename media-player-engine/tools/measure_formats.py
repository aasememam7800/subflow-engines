"""Measure the format matrix with real generated media. — سراج

Every row is a file FFmpeg generated, ffprobe classified, and FFmpeg
decoded end to end. That proves the container/codec pair is real and
readable by the FFmpeg family libmpv embeds; it does not prove mpv
playback on a device — libmpv was absent on the measuring machine,
so playback stays a device-trial item, stated in the output.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from media_player_engine.probe import probe_file  # noqa: E402
from media_player_engine.player import PlayerError  # noqa: E402

VIDEO = ["-f", "lavfi", "-i", "testsrc=size=320x180:rate=15:duration=1"]
AUDIO = ["-f", "lavfi", "-i", "sine=frequency=440:duration=1"]
SHORT = ["-t", "1", "-y"]

CASES = [
    # name, extension, ffmpeg args (inputs + codecs)
    ("mp4-h264-aac", "mp4", VIDEO + AUDIO + ["-c:v", "libx264", "-c:a", "aac"]),
    ("mp4-hevc-aac", "mp4", VIDEO + AUDIO + ["-c:v", "libx265", "-c:a", "aac"]),
    ("mkv-h264-aac", "mkv", VIDEO + AUDIO + ["-c:v", "libx264", "-c:a", "aac"]),
    ("mkv-h264-ac3", "mkv", VIDEO + AUDIO + ["-c:v", "libx264", "-c:a", "ac3"]),
    ("webm-vp9-opus", "webm", VIDEO + AUDIO + ["-c:v", "libvpx-vp9", "-b:v", "200k", "-c:a", "libopus"]),
    ("webm-vp8-vorbis", "webm", VIDEO + AUDIO + ["-c:v", "libvpx", "-b:v", "200k", "-c:a", "libvorbis"]),
    ("mov-h264-aac", "mov", VIDEO + AUDIO + ["-c:v", "libx264", "-c:a", "aac"]),
    ("mov-prores-pcm", "mov", VIDEO + AUDIO + ["-c:v", "prores_ks", "-c:a", "pcm_s16le"]),
    ("avi-mpeg4-mp3", "avi", VIDEO + AUDIO + ["-c:v", "mpeg4", "-c:a", "libmp3lame"]),
    ("ts-h264-aac", "ts", VIDEO + AUDIO + ["-c:v", "libx264", "-c:a", "aac"]),
    ("wmv-wmv2-wmav2", "wmv", VIDEO + AUDIO + ["-c:v", "wmv2", "-c:a", "wmav2"]),
    ("mpg-mpeg2-mp2", "mpg", VIDEO + AUDIO + ["-c:v", "mpeg2video", "-c:a", "mp2"]),
    ("3gp-h264-aac", "3gp", VIDEO + AUDIO + ["-c:v", "libx264", "-c:a", "aac"]),
    ("ogv-theora-vorbis", "ogv", VIDEO + AUDIO + ["-c:v", "libtheora", "-c:a", "libvorbis"]),
    ("flv-h264-aac", "flv", VIDEO + AUDIO + ["-c:v", "libx264", "-c:a", "aac"]),
    ("mp3", "mp3", AUDIO + ["-c:a", "libmp3lame"]),
    ("m4a-aac", "m4a", AUDIO + ["-c:a", "aac"]),
    ("m4a-alac", "m4a", AUDIO + ["-c:a", "alac"]),
    ("flac", "flac", AUDIO + ["-c:a", "flac"]),
    ("ogg-vorbis", "ogg", AUDIO + ["-c:a", "libvorbis"]),
    ("opus", "opus", AUDIO + ["-c:a", "libopus"]),
    ("wav-pcm", "wav", AUDIO + ["-c:a", "pcm_s16le"]),
    ("aiff-pcm", "aiff", AUDIO + ["-c:a", "pcm_s16be"]),
    ("mka-aac", "mka", AUDIO + ["-c:a", "aac"]),
    ("wma-wmav2", "wma", AUDIO + ["-c:a", "wmav2"]),
]


def run_case(name, ext, args, workdir):
    target = workdir / f"{name}.{ext}"
    gen = subprocess.run(["ffmpeg", "-v", "error"] + args + SHORT
                         + [str(target)],
                         capture_output=True, text=True, timeout=120)
    if gen.returncode != 0 or not target.is_file():
        tail = (gen.stderr or "").strip().splitlines()[-1:] or [""]
        return {"case": name, "generated": False, "error": tail[0]}
    row = {"case": name, "generated": True,
           "size_bytes": target.stat().st_size}
    try:
        # The measuring host resolves ffprobe and passes it
        # explicitly; the engine never searches PATH.
        probed = probe_file(target, ffprobe=shutil.which("ffprobe"))
    except PlayerError as exc:
        row.update(probed=False, error=exc.code)
        return row
    row["probed"] = True
    row["container"] = probed["container"]
    row["duration_seconds"] = probed["duration_seconds"]
    row["codecs"] = sorted({t["codec"] for t in probed["tracks"]})
    row["track_kinds"] = sorted({t["kind"] for t in probed["tracks"]})
    dec = subprocess.run(["ffmpeg", "-v", "error", "-i", str(target),
                          "-f", "null", "-"],
                         capture_output=True, text=True, timeout=120)
    row["decoded"] = dec.returncode == 0
    if dec.returncode != 0:
        tail = (dec.stderr or "").strip().splitlines()[-1:] or [""]
        row["decode_error"] = tail[0]
    return row


def main():
    started = time.time()
    with tempfile.TemporaryDirectory() as tmp:
        rows = [run_case(name, ext, args, Path(tmp))
                for name, ext, args in CASES]
    ok = [r for r in rows if r.get("decoded")]
    payload = {
        "measured_at": "2027-01-02",
        "method": "ffmpeg-generated 1s files, ffprobe classification, "
                  "ffmpeg full decode; libmpv absent on the measuring "
                  "machine, so mpv playback is a device-trial item, "
                  "not claimed here",
        "ffmpeg": subprocess.run(["ffmpeg", "-version"],
                                 capture_output=True,
                                 text=True).stdout.splitlines()[0],
        "cases": rows,
        "summary": {"total": len(rows), "decoded": len(ok),
                    "failed": [r["case"] for r in rows
                               if not r.get("decoded")]},
        "elapsed_seconds": round(time.time() - started, 1),
    }
    out = ROOT / "formats-measurement-2027-01-02.json"
    out.write_text(json.dumps(payload, indent=1, ensure_ascii=False)
                   + "\n", encoding="utf-8")
    print(json.dumps(payload["summary"], ensure_ascii=False))
    return 0 if len(ok) == len(rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
