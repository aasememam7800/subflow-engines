"""What the TTS engine does on a real Windows machine, by case.

Offline on purpose: every job here uses the tone provider, so a run that fails
failed for a reason of its own rather than because the runner had no route to
the voice service. The Edge path is the separate, optional live job.

  picture    a job with a picture, so the muxing path runs: the mp4 is probed
             for both stream lengths, and the last cue's onset is read from the
             engine's own report
  arabic     the same job with the state directory and the outputs directory
             under a user name that is Arabic
  cancel     a job cancelled mid-synthesis, then a second job on the same state
             and the same outputs directory: no partial set may be published
  subtitles  the srt and the vtt checked on their bytes for CR
  sixteen    a 16 second picture, which used to be refused, and the padding
             behaviour: off by default, stated in the report when it happens
  beside     nothing may appear beside the package

Run from the tts-engine directory. Every failure prints the exception's text.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import traceback

PACKAGE_ROOT = os.getcwd()
PROBE_ROOT = os.path.dirname(os.path.abspath(__file__))
FIXTURES = os.path.join(PROBE_ROOT, "tts-probe-fixtures")
ARABIC_USER = "عاصم"

sys.path.insert(0, PACKAGE_ROOT)


def manifest_stamp() -> str:
    """Which manifest this reading came from: the path and its own hash."""
    import hashlib
    path = os.path.join(PACKAGE_ROOT, "manifest.json")
    try:
        with open(path, "rb") as handle:
            digest = hashlib.sha256(handle.read()).hexdigest()
    except OSError as exc:
        return f"manifest.json could not be read: {exc}"
    return f"manifest {path!r} sha256 {digest}"


def line(case: str, outcome: str) -> None:
    print(f"{case}: {outcome}", flush=True)


def fail(case: str, exc: BaseException) -> None:
    line(case, f"FAILED {type(exc).__name__}: {exc}")
    traceback.print_exc()


def engine_for(state_dir: str):
    from tts_engine.contract import engine
    os.makedirs(state_dir, exist_ok=True)
    return engine(state_path=state_dir)


def run_job(state_dir: str, job_id: str, options: dict, outputs_dir: str | None = None,
            cancel=None, progress=None, subtitles: str = "cues.srt") -> dict:
    outputs = outputs_dir or os.path.join(state_dir, "out", job_id)
    os.makedirs(outputs, exist_ok=True)
    job = {"job_id": job_id, "operation": "dub",
           "inputs": [{"kind": "subtitles",
                       "path": os.path.join(FIXTURES, subtitles)}],
           "options": dict(options), "outputs_dir": outputs}
    return engine_for(state_dir).run(job, progress=progress, cancel=cancel)


def stream_ms(path: str) -> dict:
    """Both stream lengths, from the file rather than from the report."""
    done = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries",
         "stream=codec_type,duration", "-of", "json", path],
        capture_output=True, text=True, errors="replace")
    if done.returncode != 0:
        return {"error": done.stderr.strip()[:200]}
    out = {}
    for row in json.loads(done.stdout or "{}").get("streams", []):
        out[row.get("codec_type")] = row.get("duration")
    return out


def walk(directory: str) -> list:
    """Every file under the directory, relative to it: a partial set shows here."""
    found = []
    for base, _dirs, names in os.walk(directory):
        for name in names:
            found.append(os.path.relpath(os.path.join(base, name), directory))
    return sorted(found)


def files_of(directory: str) -> list:
    try:
        return sorted(os.listdir(directory))
    except OSError:
        return []


def find_report(result: dict) -> dict:
    """The report is a path to the json the job wrote, not a document."""
    value = result.get("report")
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and os.path.isfile(value):
        try:
            with open(value, encoding="utf-8") as handle:
                return json.load(handle)
        except (OSError, ValueError):
            return {}
    return {}


def cue_offsets(report: dict) -> list:
    """How far each cue's speech was placed from where the subtitle asked."""
    rows = []
    for row in report.get("cues") or []:
        if not isinstance(row, dict):
            continue
        start = row.get("start_ms")
        placed = row.get("placed_start_ms")
        if isinstance(start, int) and isinstance(placed, int):
            rows.append(placed - start)
    return rows


def last_word_end(report: dict) -> int | None:
    cues = report.get("cues") or []
    if not cues:
        return None
    last = cues[-1] if isinstance(cues[-1], dict) else {}
    ends = [word.get("start_ms", 0) + word.get("duration_ms", 0)
            for word in last.get("words") or [] if isinstance(word, dict)]
    return max(ends) if ends else last.get("placed_end_ms")


def case_picture(state: str) -> None:
    picture = os.path.join(FIXTURES, "picture-10s.mp4")
    started = time.monotonic()
    result = run_job(state, "picture", {"provider": "tone",
                                        "languages": [{"tag": "en"}],
                                        "format": "mp3", "video": picture})
    wall = time.monotonic() - started
    line("picture", f"status={result.get('status')} wall={wall:.1f}s "
                    f"errors={json.dumps(result.get('errors'), ensure_ascii=False)}")
    outputs = result.get("outputs") or []
    line("picture", "outputs " + json.dumps([row.get("kind") for row in outputs
                                             if isinstance(row, dict)]))
    video_out = next((row.get("path") for row in outputs
                      if isinstance(row, dict) and row.get("kind") == "video"), None)
    if video_out:
        lengths = stream_ms(video_out)
        line("picture", f"mp4 streams {json.dumps(lengths)}")
        try:
            video_s = float(lengths.get("video") or 0)
            audio_s = float(lengths.get("audio") or 0)
            line("picture", f"audio and picture length differ by "
                            f"{abs(video_s - audio_s) * 1000:.0f} ms")
        except (TypeError, ValueError):
            line("picture", "the stream lengths could not be compared")
        line("picture", f"mp4 plays: {os.path.getsize(video_out)} bytes")
    else:
        line("picture", "no video output was declared")
    report = find_report(result)
    offsets = cue_offsets(report)
    if offsets:
        line("picture", f"cue placement offsets ms {offsets}, last cue {offsets[-1]}, "
                        f"max abs {max(abs(float(v)) for v in offsets):.0f}")
    else:
        line("picture", "the report carries no per-cue placement offset")
    end = last_word_end(report)
    total = (report.get("totals") or {}).get("total_ms")
    if end is not None and total:
        line("picture", f"last word ends at {end} ms of a {total} ms track: "
                        f"{'inside' if end <= total else 'PAST THE END'}")
    line("picture", "warnings " + json.dumps(result.get("warnings"), ensure_ascii=False)[:300])
    for row in outputs:
        path = row.get("path") if isinstance(row, dict) else None
        if isinstance(path, str) and path.lower().endswith((".srt", ".vtt")):
            with open(path, "rb") as handle:
                payload = handle.read()
            line("subtitles", f"{os.path.basename(path)} bytes={len(payload)} "
                              f"carries CR={chr(13).encode() in payload}")


def case_arabic() -> None:
    if os.name == "nt":
        home = os.path.join(os.environ.get("SystemDrive", "C:") + os.sep, "Users",
                            ARABIC_USER)
    else:
        home = os.path.join(tempfile.gettempdir(), ARABIC_USER)
    root = os.path.join(home, "AppData", "Local", "Temp", "tts-probe")
    state = os.path.join(root, "state")
    outputs = os.path.join(root, "out")
    try:
        os.makedirs(root, exist_ok=True)
        line("arabic", f"state {state!r} outputs {outputs!r}")
        started = time.monotonic()
        result = run_job(state, "arabic", {"provider": "tone",
                                           "languages": [{"tag": "en"}],
                                           "format": "mp3"}, outputs_dir=outputs)
        wall = time.monotonic() - started
        line("arabic", f"status={result.get('status')} wall={wall:.1f}s "
                       f"errors={json.dumps(result.get('errors'), ensure_ascii=False)}")
        line("arabic", "state directory holds " + json.dumps(files_of(state)))
        walked = []
        for base, _dirs, names in os.walk(outputs):
            for name in names:
                walked.append(os.path.relpath(os.path.join(base, name), outputs))
        line("arabic", "outputs directory holds " + json.dumps(sorted(walked)[:14]))
    except Exception as exc:                      # noqa: BLE001 - evidence
        fail("arabic", exc)
    finally:
        shutil.rmtree(root, ignore_errors=True)


def case_cancel(state: str) -> None:
    outputs = os.path.join(state, "cancel-out")
    # long enough to cancel in the middle of it: twelve cues over half a minute
    deadline = time.monotonic() + 0.4

    def cancel() -> bool:
        return time.monotonic() > deadline

    started = time.monotonic()
    try:
        result = run_job(state, "cancelled", {"provider": "tone",
                                              "languages": [{"tag": "en"}],
                                              "format": "mp3"},
                         outputs_dir=outputs, cancel=cancel,
                         subtitles="cues-long.srt")
        line("cancel", f"status={result.get('status')} "
                       f"after {time.monotonic() - started:.1f}s "
                       f"errors={json.dumps(result.get('errors'), ensure_ascii=False)[:200]}")
    except Exception as exc:                      # noqa: BLE001 - evidence
        fail("cancel", exc)
    line("cancel", "outputs left behind " + json.dumps(walk(outputs)))
    try:
        second = run_job(state, "after-cancel", {"provider": "tone",
                                                 "languages": [{"tag": "en"}],
                                                 "format": "mp3"},
                         outputs_dir=outputs)
        line("cancel", f"next run on the same state and outputs: "
                       f"status={second.get('status')} "
                       f"errors={json.dumps(second.get('errors'), ensure_ascii=False)[:200]}")
        line("cancel", "outputs after the next run " + json.dumps(walk(outputs)))
    except Exception as exc:                      # noqa: BLE001 - evidence
        fail("cancel/next", exc)


def case_sixteen(state: str) -> None:
    picture = os.path.join(FIXTURES, "picture-16s.mp4")
    started = time.monotonic()
    result = run_job(state, "sixteen", {"provider": "tone",
                                        "languages": [{"tag": "en"}],
                                        "format": "mp3", "video": picture})
    line("sixteen", f"status={result.get('status')} wall={time.monotonic() - started:.1f}s "
                    f"errors={json.dumps(result.get('errors'), ensure_ascii=False)[:300]}")
    line("sixteen", "warnings " + json.dumps(result.get("warnings"), ensure_ascii=False)[:400])
    short = os.path.join(FIXTURES, "picture-3s.mp4")
    try:
        unpadded = run_job(state, "short-plain", {"provider": "tone",
                                                  "languages": [{"tag": "en"}],
                                                  "format": "mp3", "video": short})
        line("short", f"picture shorter than the dub, padding not asked for: "
                      f"status={unpadded.get('status')} "
                      f"errors={json.dumps(unpadded.get('errors'), ensure_ascii=False)[:300]}")
        line("short", "warnings " + json.dumps(unpadded.get("warnings"),
                                               ensure_ascii=False)[:400])
    except Exception as exc:                      # noqa: BLE001 - evidence
        fail("short", exc)
    try:
        padded = run_job(state, "short-padded", {"provider": "tone",
                                                 "languages": [{"tag": "en"}],
                                                 "format": "mp3", "video": short,
                                                 "pad_video": True})
        line("padded", f"padding asked for: status={padded.get('status')} "
                       f"errors={json.dumps(padded.get('errors'), ensure_ascii=False)[:300]}")
        line("padded", "warnings " + json.dumps(padded.get("warnings"),
                                                ensure_ascii=False)[:400])
    except Exception as exc:                      # noqa: BLE001 - evidence
        fail("padded", exc)


def main() -> int:
    line("probe", f"package root {PACKAGE_ROOT!r} has a space: {' ' in PACKAGE_ROOT}")
    line("probe", f"python {sys.version.split()[0]} on {sys.platform}")
    line("probe", "ffmpeg " + repr(shutil.which("ffmpeg")))
    line("probe", manifest_stamp())
    before = set(files_of(PACKAGE_ROOT))
    state = tempfile.mkdtemp(prefix="tts-probe-")
    try:
        case_picture(state)
        case_arabic()
        case_cancel(state)
        case_sixteen(state)
    finally:
        shutil.rmtree(state, ignore_errors=True)
    after = set(files_of(PACKAGE_ROOT))
    line("beside", "files that appeared beside the package: "
                   + json.dumps(sorted(after - before), ensure_ascii=False))
    line("probe", "done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
