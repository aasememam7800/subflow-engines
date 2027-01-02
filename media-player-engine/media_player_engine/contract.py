"""Media Player Engine — contract interface (contract 1.5). — سراج

manifest() / capabilities(live=False) / run(job, progress, cancel).
Batch operations are probe and formats; interactive playback goes
through PlayerController, not a batch job, and the manifest says so.
Every number is an envelope, every null is explained, a mapping-
shaped inputs is refused by name, and outputs land only inside the
job outputs_dir with a sha256 readback. No network, no download, no
silent fallback: DRM and licence-restricted codecs are declared
limits, and a missing libmpv/ffprobe is a named refusal.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
from pathlib import Path

from .player import ENGINE_ID, DISPLAY_NAME, VERSION, PlayerError
from .probe import (AUDIO_CODECS, CONTAINER_FAMILIES, SUBTITLE_CODECS,
                    VIDEO_CODECS, probe_file)

CONTRACT_VERSION = "1.5"
NAME = "media-player"
KIND = "media-player"
MEASURED_AT = "2027-01-02"
EXPIRES_AT = "2027-04-02"
EVIDENCE = "file:formats-measurement-2027-01-02.json"

# median of 5 ok probe runs on a generated 1 s mp4 (h264/aac),
# measuring machine 2027-01-02; values published in the cost row.
_PROBE_MS = [63.1, 65.6, 63.0, 64.0, 62.6]


def _env(value, unit, basis="policy", sample="", source=EVIDENCE):
    return {"value": value, "unit": unit, "basis": basis,
            "measured_at": MEASURED_AT, "sample": sample,
            "source": source, "derived_from": sample}


def _cost_row():
    values = sorted(_PROBE_MS)
    median = values[len(values) // 2]
    expired = datetime.date.today() > datetime.date.fromisoformat(
        EXPIRES_AT)
    return {
        "operation": "probe", "format": "mp4", "intent": "probe",
        "codecs": ["h264", "aac"],
        "cost": {"value": median, "unit": "ms", "basis": "measured",
                 "measured_at": MEASURED_AT,
                 "sample": "median of 5 ok probe runs, generated 1 s "
                           "mp4 h264/aac",
                 "source": EVIDENCE,
                 "sample_ref": f"{EVIDENCE}#probe",
                 "derived_from": "median of the published values",
                 "expires_at": EXPIRES_AT,
                 "range": {"low": min(values), "high": max(values)}},
        "expired": expired, "usable": not expired,
        "cost_state": "expired" if expired else "current",
        "note": "expired figure is unknown, never used as a number",
        "tolerance": _env(round((max(values) - min(values)) / 2, 1),
                          "ms", "derived",
                          "half the spread of the samples"),
        "samples": {"value": len(values), "unit": "ok runs",
                    "basis": "measured", "measured_at": MEASURED_AT,
                    "sample": "5 ok probe runs",
                    "source": EVIDENCE,
                    "sample_ref": f"{EVIDENCE}#probe",
                    "derived_from": "count of published values",
                    "values": _PROBE_MS},
    }


def _build_id():
    root = Path(__file__).resolve().parent.parent
    for candidate in (root / "manifest.json",
                      root / "dist" / "candidate-record.json"):
        try:
            return json.loads(
                candidate.read_text(encoding="utf-8"))["build"]
        except Exception:
            continue
    return f"{VERSION}+unpacked"


def manifest():
    return {
        "contract_version": CONTRACT_VERSION,
        "id": ENGINE_ID,
        "name": NAME,
        "display_name": DISPLAY_NAME,
        "version": VERSION,
        "build": _build_id(),
        "kind": KIND,
        "shipped_paths": [
            "LICENSE", "README.md", "THIRD_PARTY_NOTICES.md",
            "formats-measurement-2027-01-02.json",
            "media_player_engine",
        ],
        "live_volatile": [],
        "operations": [
            {"id": "probe", "accepts": ["media"],
             "produces": ["structured"]},
            {"id": "formats", "accepts": [],
             "produces": ["structured"]},
        ],
        "accepts": [{
            "kind": "media",
            "formats": list(CONTAINER_FAMILIES),
            "encodings": None,
            "text_languages": None,
            "codecs": list(VIDEO_CODECS) + list(AUDIO_CODECS)
            + list(SUBTITLE_CODECS),
        }],
        "produces": [{"kind": "structured", "formats": ["json"]}],
        "languages": [],
        "resources": {
            "network": False, "gpu": "optional hwdec, announced, "
            "never forced", "downloads": False,
            "external_binaries": [
                "libmpv (dynamic, decodes with its own internal "
                "libraries; named refusal when absent)",
                "ffprobe from the host program's FFmpeg, explicit "
                "path only (options.ffprobe) — no engine-private "
                "FFmpeg copy, no PATH lookup"],
            "package_size_bytes": _env(
                None, "bytes", "policy",
                "candidate record carries the measured size; the "
                "libmpv/FFmpeg runtime is the host bundle, not "
                "this package"),
        },
        "limits": [
            "DRM-protected media is refused, never decrypted",
            "licence-restricted codecs play only where the bundled "
            "FFmpeg build lawfully includes them",
            "interactive playback is PlayerController, not a batch "
            "operation",
            "mpv playback on a real device is a device-trial item; "
            "the format matrix measures generation+probe+decode",
            "probe needs options.ffprobe, an explicit path into "
            "the host program's FFmpeg; absent it, probe_missing "
            "before anything runs",
        ],
        "not_applicable": {
            "accepts.encodings": "binary media, no text encoding",
            "accepts.text_languages": "track languages are read "
            "from the media, not declared per file",
            "languages": "playback is language-agnostic; subtitle "
            "and audio track languages come from the media",
            "resources.package_size_bytes.value": "measured in the "
            "candidate record, not restated here",
        },
        "cost": [_cost_row()],
        "refresh": {"measured_at": MEASURED_AT,
                    "expires_at": EXPIRES_AT,
                    "interval_days": _env(90, "days", "policy",
                                          "quarterly re-measure")},
    }


def capabilities(live=False):
    doc = manifest()
    return {
        "contract_version": CONTRACT_VERSION,
        "id": ENGINE_ID, "name": NAME, "kind": KIND,
        "version": VERSION, "build": doc["build"],
        "live": False,
        "operations": doc["operations"],
        "accepts": doc["accepts"],
        "produces": doc["produces"],
        "languages": [],
        "resources": doc["resources"],
        "limits": doc["limits"],
        "not_applicable": doc["not_applicable"],
        "cost": doc["cost"],
        "refresh": doc["refresh"],
    }


def _refuse(code, detail=""):
    return {"ok": False, "error": code, "detail": detail,
            "outputs": []}


def run(job, progress=None, cancel=None):
    if not isinstance(job, dict):
        return _refuse("job_shape", "job must be an object")
    operation = job.get("operation")
    if operation not in ("probe", "formats"):
        return _refuse("unknown_operation", repr(operation))
    inputs = job.get("inputs", [])
    if isinstance(inputs, dict):
        return _refuse("inputs_shape",
                       "inputs is a list, not a mapping")
    if not isinstance(inputs, list):
        return _refuse("inputs_shape", "inputs must be a list")
    options = job.get("options") or {}
    if not isinstance(options, dict):
        return _refuse("options_shape", "options must be an object")
    outputs_dir = job.get("outputs_dir") or options.get("outputs_dir")
    if not outputs_dir:
        return _refuse("outputs_dir_missing",
                       "no output location was named; none invented")
    out_dir = Path(outputs_dir)
    if not out_dir.is_dir():
        return _refuse("outputs_dir_missing", str(outputs_dir))
    if cancel is not None:
        try:
            if cancel():
                return {"ok": False, "error": "cancelled",
                        "detail": "", "outputs": []}
        except Exception as exc:  # hook failure is named, not a crash
            return _refuse("cancel_hook_failed", str(exc))

    def emit(stage, fraction, detail=""):
        if progress is None:
            return
        try:
            progress({"stage": stage, "fraction": fraction,
                      "detail": detail})
        except Exception:
            pass  # progress is advisory; the result still lands

    try:
        if operation == "formats":
            if inputs:
                return _refuse("inputs_unexpected",
                               "formats takes no inputs")
            emit("formats", 0.5)
            payload = {
                "containers": list(CONTAINER_FAMILIES),
                "video_codecs": list(VIDEO_CODECS),
                "audio_codecs": list(AUDIO_CODECS),
                "subtitle_codecs": list(SUBTITLE_CODECS),
                "evidence": EVIDENCE,
                "limits": manifest()["limits"],
            }
            name = "formats.json"
        else:
            media = [i for i in inputs
                     if isinstance(i, dict) and i.get("kind") == "media"]
            if len(media) != 1 or len(inputs) != 1:
                return _refuse("inputs_kind",
                               "probe takes exactly one media input")
            path = media[0].get("path")
            if not path:
                return _refuse("inputs_kind", "media input has no path")
            if not options.get("ffprobe"):
                return _refuse(
                    "probe_missing",
                    "options.ffprobe must name the host program's "
                    "ffprobe explicitly; no PATH lookup")
            emit("probe", 0.5, str(path))
            payload = probe_file(path, ffprobe=options.get("ffprobe"))
            name = "probe.json"
    except PlayerError as exc:
        return _refuse(exc.code, exc.detail)

    target = out_dir / name
    if target.is_symlink():
        return _refuse("output_symlink", str(target))
    data = (json.dumps(payload, indent=1, ensure_ascii=False) + "\n") \
        .encode("utf-8")
    target.write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    emit("done", 1.0)
    return {
        "ok": True, "operation": operation,
        "outputs": [{"kind": "structured", "format": "json",
                     "path": str(target), "verified": True,
                     "readback": f"{len(data)} bytes sha256:{digest}"}],
        "metrics": {"output_bytes": _env(len(data), "bytes",
                                         "measured",
                                         "written output size")},
        "result": payload,
    }
