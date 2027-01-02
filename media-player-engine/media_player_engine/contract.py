"""Media Player Engine — shared contract 1.5 surface. — سراج

entry.factory create_engine(state_dir) -> engine with manifest() /
capabilities(live=False) / run(job, progress, cancel), shaped for the
shared conformance gate 1.5.1 (entry, costs, streaming/translates/
cancellation, state, refresh_after, min_samples, result document).
Batch operations are probe and formats; interactive playback goes
through PlayerController, not a batch job. No network, no download,
no silent fallback: missing libmpv/ffprobe is a named refusal, DRM
and licence-restricted codecs are declared limits.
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
_PROBE_MS = [63.1, 65.6, 63.0, 64.0, 62.6]
_FORMATS_MS = [0.4, 0.292, 0.18, 0.226, 0.152]
ERROR_CODES = ["job_shape", "unknown_operation", "inputs_shape",
               "inputs_kind", "inputs_unexpected", "options_shape",
               "outputs_dir_missing", "state_location_missing",
               "probe_missing", "file_not_found", "probe_failed",
               "probe_shape", "unsupported_media", "output_symlink",
               "output_unwritable", "cancelled", "cancel_hook_failed"]


def _env(value, unit, basis="policy", sample="", source=EVIDENCE):
    return {"value": value, "unit": unit, "basis": basis,
            "measured_at": MEASURED_AT, "sample": sample,
            "source": source, "derived_from": sample}


def _cost_row():
    values = sorted(_PROBE_MS)
    median = values[len(values) // 2]
    expired = datetime.date.today() > datetime.date.fromisoformat(EXPIRES_AT)
    return {
        "operation": "probe", "format": "mp4", "intent": "probe",
        "codecs": {"video": "h264", "audio": "aac", "subtitle": None},
        "cost": {"value": median, "unit": "ms", "basis": "measured",
                 "measured_at": MEASURED_AT,
                 "sample": "median of 5 ok probe runs, generated 1 s mp4 h264/aac",
                 "source": EVIDENCE, "sample_ref": f"{EVIDENCE}#probe",
                 "derived_from": "median of the published values",
                 "expires_at": EXPIRES_AT,
                 "range": {"low": min(values), "high": max(values)}},
        "expired": expired, "usable": not expired,
        "cost_state": "expired" if expired else "current",
        "note": "expired figure is unknown, never used as a number",
        "tolerance": _env(round((max(values) - min(values)) / 2, 1), "ms",
                          "derived", "half the spread of the samples"),
        "samples": {"value": len(values), "unit": "ok runs",
                    "basis": "measured", "measured_at": MEASURED_AT,
                    "sample": "5 ok probe runs", "source": EVIDENCE,
                    "sample_ref": f"{EVIDENCE}#probe",
                    "derived_from": "count of published values",
                    "values": _PROBE_MS},
    }


def _formats_cost_row():
    # Measured on its own operation (formats_payload + json.dumps,
    # 5 warm ok runs), never copied from the probe row.
    values = sorted(_FORMATS_MS)
    median = values[len(values) // 2]
    expired = datetime.date.today() > datetime.date.fromisoformat(EXPIRES_AT)
    return {
        "operation": "formats", "format": "json", "intent": "formats",
        "codecs": {"video": None, "audio": None, "subtitle": None},
        "cost": {"value": median, "unit": "ms", "basis": "measured",
                 "measured_at": MEASURED_AT,
                 "sample": "median of 5 ok formats runs (formats_payload + json.dumps, warm)",
                 "source": EVIDENCE, "sample_ref": f"{EVIDENCE}#formats_cost",
                 "derived_from": "median of the published values",
                 "expires_at": EXPIRES_AT,
                 "range": {"low": min(values), "high": max(values)}},
        "expired": expired, "usable": not expired,
        "cost_state": "expired" if expired else "current",
        "note": "expired figure is unknown, never used as a number",
        "tolerance": _env(round((max(values) - min(values)) / 2, 3), "ms",
                          "derived", "half the spread of the samples"),
        "samples": {"value": len(values), "unit": "ok runs",
                    "basis": "measured", "measured_at": MEASURED_AT,
                    "sample": "5 ok formats runs", "source": EVIDENCE,
                    "sample_ref": f"{EVIDENCE}#formats_cost",
                    "derived_from": "count of published values",
                    "values": _FORMATS_MS},
    }


def _build_id():
    root = Path(__file__).resolve().parent.parent
    for candidate in (root / "manifest.json",
                      root / "dist" / "candidate-record.json"):
        try:
            return json.loads(candidate.read_text(encoding="utf-8"))["build"]
        except Exception:
            continue
    return f"{VERSION}+unpacked"


def formats_payload():
    return {"containers": list(CONTAINER_FAMILIES),
            "video_codecs": list(VIDEO_CODECS),
            "audio_codecs": list(AUDIO_CODECS),
            "subtitle_codecs": list(SUBTITLE_CODECS),
            "evidence": EVIDENCE, "limits": build_manifest()["limits"]}


def build_manifest():
    return {
        "contract_version": CONTRACT_VERSION, "id": ENGINE_ID,
        "name": NAME,
        "version": VERSION, "build": _build_id(), "kind": KIND,
        "shipped_paths": sorted(["LICENSE", "README.md",
                          "THIRD_PARTY_NOTICES.md",
                          "formats-measurement-2027-01-02.json",
                          "device-trial-2027-01-02.json",
                          "media_player_engine"]),
        "live_volatile": [],
        "operations": [
            {"id": "probe", "accepts": ["media"], "produces": ["structured"]},
            {"id": "formats", "accepts": [], "produces": ["structured"]}],
        "accepts": [{"kind": "media", "formats": list(CONTAINER_FAMILIES),
                     "encodings": None, "text_languages": None,
                     "codecs": {"video": None, "audio": None,
                                "subtitle": None}}],
        "produces": [{"kind": "structured", "formats": ["json"]}],
        "languages": [],
        "resources": {
            "cpu_cores": _env(1, "cores", "policy", "announced limit, single batch probe"),
            "ram_mb": _env(64, "MB", "policy", "announced limit for probe/formats"),
            "disk_mb_per_minute": _env(0, "MB/min", "policy", "batch writes one json report"),
            "network": False, "gpu": False, "downloads": False,
            "external_binaries": ["libmpv", "ffprobe"],
            "python_dependencies": []},
        "licence": {"id": "proprietary", "path": "LICENSE"},
        "providers": None,
        "limits": {"max_concurrent_jobs": _env(1, "jobs", "policy", "one batch job at a time"),
                   "job_id_required": False},
        "not_applicable": [
            {"field": "providers", "reason": "no provider or network; local libmpv/ffprobe only"},
            {"field": "accepts[].encodings", "reason": "binary media, no text encoding"},
            {"field": "accepts[].text_languages", "reason": "track languages are read from the media, not declared per file"},
            {"field": "accepts[].codecs.video", "reason": "declared codec families live in formats payload and measurement file; contract slot names one codec"},
            {"field": "accepts[].codecs.audio", "reason": "declared codec families live in formats payload and measurement file; contract slot names one codec"},
            {"field": "accepts[].codecs.subtitle", "reason": "declared codec families live in formats payload and measurement file; contract slot names one codec"}],
        "entry": {"module": "media_player_engine.contract",
                  "factory": "create_engine"},
        "expiry_rule": "measured numbers expire 2027-04-02 or on an engine version change, whichever comes first",
        "cost_rule": "median of 5 ok probe runs on a generated 1 s mp4; an expired figure is unknown, never a number",
        "min_samples": _env(3, "ok runs", "policy",
                            "contract floor for a measured cost"),
        "verification_rule": "every verified output is read back; readback carries sha256 and byte count recomputed from the file on disk",
        "does_not_establish": [
            "that wid/Qt window embedding works (not exercised in the device trial)",
            "that a human heard or saw correct playback (generated media, automated checks only)",
            "that this package is signed or merged into a host application"],
        "translates": False, "streaming": False,
        "cancellation": {"granularity": "between_units",
                         "worst_case_ms": _env(1000, "ms", "derived",
                             "cancel polled before the batch operation and every 20 ms while ffprobe runs; on cancel ffprobe is killed, formats is in-memory")},
        "error_codes": ERROR_CODES,
    }


def manifest():
    return build_manifest()


class _Engine:
    def __init__(self, state_dir=None):
        self.state_dir = state_dir

    def manifest(self):
        return build_manifest()

    def capabilities(self, live=False):
        m = build_manifest()
        return {
            "contract_version": CONTRACT_VERSION, "engine": ENGINE_ID,
            "id": ENGINE_ID, "name": NAME, "kind": KIND,
            "version": VERSION, "build": m["build"],
            "live": False, "live_volatile": [],
            "operations": m["operations"], "accepts": m["accepts"],
            "produces": m["produces"], "languages": [],
            "resources": m["resources"], "limits": m["limits"],
            "costs": [_cost_row(), _formats_cost_row()],
            "state": {"store": "directory", "key": ENGINE_ID,
                      "files": [str(Path(self.state_dir) / "media-player-state.json")]
                      if self.state_dir else ["media-player-state.json"]},
            "streaming": False, "translates": False,
            "cancellation": m["cancellation"],
            "refresh_after": _env(90, "days", "policy", "quarterly re-measure"),
            "not_applicable": [e for e in m["not_applicable"] if e["field"] != "providers"] + [
                {"field": "costs[].codecs.subtitle", "reason": "probe cost sample has no subtitle stream"},
                {"field": "costs[1].codecs.video", "reason": "formats operation reads no media"},
                {"field": "costs[1].codecs.audio", "reason": "formats operation reads no media"}],
            "cost_rule": m["cost_rule"], "min_samples": m["min_samples"],
        }

    def run(self, job, progress=None, cancel=None):
        result = {"contract_version": CONTRACT_VERSION, "job_id": "",
                  "engine": ENGINE_ID, "operation": "",
                  "status": "failed", "outputs": [], "metrics": {},
                  "warnings": [], "errors": [], "report": {},
                  "not_applicable": [],
                  "routing": {"reason": "deterministic local probe/formats; no provider, no network",
                              "alternatives": []}}

        def fail(code, detail=""):
            result["errors"] = [{"code": code, "detail": detail}]
            return result

        if not isinstance(job, dict):
            return fail("job_shape", "job must be an object")
        result["job_id"] = job.get("job_id", "")
        result["operation"] = job.get("operation", "")
        if not isinstance(result["job_id"], str):
            result["job_id"] = ""
            return fail("job_shape", "job_id must be a string")
        operation = result["operation"]
        if operation not in ("probe", "formats"):
            return fail("unknown_operation", repr(operation))
        inputs = job.get("inputs", [])
        if isinstance(inputs, dict) or not isinstance(inputs, list):
            return fail("inputs_shape", "inputs is a list, not a mapping")
        options = job.get("options") or {}
        if not isinstance(options, dict):
            return fail("options_shape", "options must be an object")
        unknown = set(options) - {"ffprobe", "outputs_dir"}
        if unknown:
            return fail("options_shape",
                        f"unknown options {sorted(unknown, key=repr)}")
        state_dir = job.get("state_dir") or self.state_dir
        if not state_dir or not isinstance(state_dir, (str, os.PathLike)):
            return fail("state_location_missing",
                        "state_dir is required as a path; no location invented")
        outputs_dir = job.get("outputs_dir") or options.get("outputs_dir")
        if not outputs_dir:
            return fail("outputs_dir_missing",
                        "no output location was named; none invented")
        out_dir = Path(outputs_dir)
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return fail("output_unwritable", str(exc))
        if not out_dir.is_dir():
            return fail("outputs_dir_missing", str(outputs_dir))
        if cancel is not None:
            try:
                if cancel():
                    result["status"] = "cancelled"
                    result["errors"] = [{"code": "cancelled", "detail": ""}]
                    return result
            except Exception as exc:
                return fail("cancel_hook_failed", str(exc))

        try:
            state_path = Path(state_dir) / "media-player-state.json"
            if state_path.is_symlink():
                return fail("output_unwritable", "state path is a symlink")
            state_path.parent.mkdir(parents=True, exist_ok=True)
            state_path.write_text(json.dumps(
                {"engine": ENGINE_ID, "operation": operation},
                ensure_ascii=False), encoding="utf-8")
        except OSError as exc:
            return fail("output_unwritable", str(exc))

        def emit(stage, fraction, detail=""):
            if progress is None:
                return
            try:
                progress({"job_id": result["job_id"], "engine": ENGINE_ID,
                          "operation": operation, "stage": stage,
                          "phase": stage, "fraction": fraction,
                          "detail": detail, "done": 1, "total": 1})
            except Exception as exc:
                result["warnings"].append(
                    {"code": "progress_callback_failed", "detail": str(exc)})

        try:
            if operation == "formats":
                if inputs:
                    return fail("inputs_unexpected", "formats takes no inputs")
                emit("formats", 0.5)
                payload, name = formats_payload(), "formats.json"
            else:
                media = [i for i in inputs
                         if isinstance(i, dict) and i.get("kind") == "media"]
                if len(media) != 1 or len(inputs) != 1:
                    return fail("inputs_kind",
                                "probe takes exactly one media input")
                path = media[0].get("path")
                if not path:
                    return fail("inputs_kind", "media input has no path")
                if not options.get("ffprobe"):
                    return fail("probe_missing",
                                "options.ffprobe must name the host program's ffprobe explicitly; no PATH lookup")
                emit("probe", 0.5, str(path))
                payload = probe_file(path, ffprobe=options.get("ffprobe"),
                                     cancel=cancel)
                name = "probe.json"
        except PlayerError as exc:
            if exc.code == "cancelled":
                result["status"] = "cancelled"
                result["errors"] = [{"code": "cancelled",
                                     "detail": exc.detail}]
                return result
            return fail(exc.code, exc.detail)

        target = out_dir / name
        if target.is_symlink():
            return fail("output_symlink", str(target))
        data = (json.dumps(payload, indent=1, ensure_ascii=False) + "\n").encode("utf-8")
        try:
            target.write_bytes(data)
            blob = target.read_bytes()
        except OSError as exc:
            return fail("output_unwritable", str(exc))
        digest = hashlib.sha256(blob).hexdigest()
        result["outputs"] = [{
            "kind": "structured", "format": "json", "path": str(target),
            "size_bytes": len(blob), "language": None,
            "verified": len(blob) > 0, "primary": True,
            "checks": {"readback": f"{len(blob)} bytes sha256:{digest} read back from disk"},
            "readback": f"{len(blob)} bytes sha256:{digest}"}]
        result["metrics"] = {"output_bytes": _env(len(blob), "bytes",
                                                  "measured", "written output size")}
        result["report"] = payload
        result["status"] = "ok"
        emit("done", 1.0)
        return result


def create_engine(state_dir=None):
    return _Engine(state_dir)


def capabilities(live=False):
    return _Engine().capabilities(live=live)


def run(job, progress=None, cancel=None):
    return _Engine().run(job, progress=progress, cancel=cancel)
