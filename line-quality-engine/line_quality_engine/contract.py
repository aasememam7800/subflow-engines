"""Line Quality Engine — contract interface for the conformance gate.

manifest() / capabilities(live=False) / run(job, progress, cancel):
the three calls the shared gate (contract 1.5) probes. Deterministic,
local, no network, no model. Every number in manifest/capabilities is
an envelope; every null is explained in not_applicable; a run refuses
a mapping-shaped inputs by name, refuses with no state location, and
writes only inside the job outputs_dir. Suggestions are never applied
without explicit approved ids in the job options. — سراج
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
from pathlib import Path

from .line_quality import (CANCEL_POLL_EVERY_CUES, RunCancelled,
                           analyze, apply_approved,
                           supported_languages)
from .line_quality_io import (SubtitleIOError, format_subtitles,
                              read_subtitles, report_dict, with_source)

CONTRACT_VERSION = "1.5"
ENGINE_ID = "line-quality-engine"
NAME = "line-quality"  # identifier; display name is Line Quality Engine
VERSION = "0.1.0"
MEASURED_AT = "2027-01-02"
EXPIRES_AT = "2027-04-02"


def _env(value, unit, basis="policy", rule="announced limit, measured "
         "2027-01-02 on real published subtitles; see "
         "line-quality-languages-2027-01-02.json",
         source="file:line-quality-languages-2027-01-02.json"):
    return {"value": value, "unit": unit, "basis": basis,
            "measured_at": MEASURED_AT, "sample": rule,
            "source": source,
            "derived_from": rule}


_COST_VALUES = {
    # median of 5 ok runs, 1,000 cues, ar/en/zh/ja representative scripts;
    # each operation measured separately in cost-measurement.json.
    "check": [204.5, 310.1, 157.7, 173.7],
    # apply includes the shipped path's second analyze of the output
    # (report describes the result); re-measured 2027-01-02 after that
    # pass was added, before any signing.
    "apply": [2648.8, 2593.0, 2690.2, 2826.5],
    # languages: 5 ok runs, each 1,000 catalogue listings, median 11.3 ms
    "languages": [11.4, 11.1, 12.2, 11.3, 11.1],
}


def _cost_row(operation):
    values = _COST_VALUES[operation]
    values_sorted = sorted(values)
    n = len(values_sorted)
    median = round(values_sorted[n // 2] if n % 2 else
                   (values_sorted[n // 2 - 1] + values_sorted[n // 2]) / 2, 2)
    spread = max(values) - min(values)
    expired = datetime.date.today() > datetime.date.fromisoformat(EXPIRES_AT)
    return {
        "operation": operation, "format": "srt", "intent": operation,
        "codecs": None,
        "cost": {"value": median, "unit": "ms",
                 "basis": "measured", "measured_at": MEASURED_AT,
                 "sample": "median of the 4 representative-script medians "
                           "(ar/en/zh/ja), each median of 5 ok runs over "
                           "1,000 cues",
                 "source": "file:cost-measurement.json",
                 "sample_ref": f"file:cost-measurement.json#{operation}",
                 "derived_from": "median of the published sample values",
                 "expires_at": EXPIRES_AT,
                 "range": {"low": min(values), "high": max(values)}},
        "expired": expired, "usable": not expired,
        "cost_state": "expired" if expired else "current",
        "note": "expired figure is unknown, never used as a number",
        "tolerance": _env(round(spread / 2, 1), "ms",
                          "derived", "half the spread of the samples"),
        "samples": {"value": len(values),
                    "unit": "ok runs",
                    "basis": "measured", "measured_at": MEASURED_AT,
                    "sample": "4 script medians, each of 5 ok runs",
                    "source":
                    "file:cost-measurement.json",
                    "sample_ref": f"file:cost-measurement.json#{operation}",
                    "derived_from": "count of published sample values",
                    "values": values},
    }


def _languages():
    rows = []
    for lang in supported_languages():
        # Evidence names only what was measured for this language:
        # the 20-language corpus for all, calibration only where the
        # calibration corpus covered it, cost only for the four
        # representative scripts actually timed.
        evidence = ["file:line-quality-languages-2027-01-02.json",
                    "file:line-quality-io-2027-01-02.json"]
        if lang["tag"] in ("en", "de", "pt-BR", "fr", "ru", "es", "it",
                           "tr"):
            evidence.append("file:calibration-2027-01-02.json")
        if lang["tag"] in ("ar", "en", "zh", "ja"):
            evidence.append("file:cost-measurement.json")
        row = {"tag": lang["tag"], "name_ar": lang["name_ar"],
               "script": lang["script"], "rtl": lang["rtl"],
               "space_delimited": lang["space_delimited"],
               "proven": True, "offered_for": ["check", "apply"],
               "evidence": evidence,
               "max_chars_per_line_columns":
                   _env(lang["max_chars_per_line_columns"], "columns"),
               "max_cps": _env(lang["max_cps"], "characters per seconds"),
               "min_translation_ratio":
                   _env(lang["min_translation_ratio"], "ratio")}
        if lang["tag"] in ("fa", "bn"):
            row["note"] = ("corpus rows partly untranslated "
                                  "Latin; percentiles contaminated, "
                                  "recorded in the measurement file")
        if lang.get("max_wpm") is not None:
            row["max_wpm"] = _env(lang["max_wpm"], "words per minutes")
        rows.append(row)
    return rows


def _build_from_manifest_file():
    """The shipped manifest.json carries the pack digest; the contract
    door reports that same build, never a placeholder. In a dev tree
    without a generated manifest the build is honestly uncut."""
    try:
        path = Path(__file__).resolve().parents[1] / "manifest.json"
        build = json.loads(path.read_text(encoding="utf-8"))["build"]
        if isinstance(build, str) and build.startswith(VERSION + "+"):
            return build
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return f"{VERSION}+uncut"


def build_manifest():
    tags = [lang["tag"] for lang in supported_languages()]
    return {
        "contract_version": CONTRACT_VERSION, "id": ENGINE_ID,
        "name": NAME, "version": VERSION,
        "build": _build_from_manifest_file(),
        "shipped_paths": ["LICENSE", "README.md",
                          "calibration-2027-01-02.json",
                          "cost-measurement.json",
                          "line-quality-io-2027-01-02.json",
                          "line-quality-languages-2027-01-02.json",
                          "line_quality_engine"],
        "live_volatile": [], "kind": "line-quality",
        "operations": [
            {"id": "check", "accepts": ["subtitles"],
             "produces": ["structured"]},
            {"id": "apply", "accepts": ["subtitles"],
             "produces": ["subtitles", "structured"]},
            {"id": "languages", "accepts": [],
             "produces": ["structured"]}],
        "accepts": [{"kind": "subtitles", "formats": ["srt", "vtt"],
                     "encodings": ["utf-8"], "text_languages": tags,
                     "codecs": None}],
        "produces": [{"kind": "structured", "formats": ["json"]},
                     {"kind": "subtitles", "formats": ["srt", "vtt"]}],
        "languages": _languages(),
        "resources": {"cpu_cores": _env(1, "cores"),
                      "ram_mb": _env(64, "MB"),
                      "disk_mb_per_minute": _env(0, "MB/min"),
                      "network": False, "gpu": False,
                      "external_binaries": []},
        "licence": {"id": "proprietary", "path": "LICENSE"},
        "providers": None,
        "limits": {"max_chars_per_line_columns": _env(42, "columns"),
                   "max_lines": _env(2, "lines"),
                   "min_duration_seconds": _env(0.8, "seconds"),
                   "max_duration_seconds": _env(7.0, "seconds")},
        "not_applicable": [
            {"field": "providers", "reason": "no provider, model or "
             "network; deterministic local rules only"},
            {"field": "accepts[].codecs", "reason": "subtitle text "
             "only; no audio/video stream codecs are read"}],
        "entry": {"module": "line_quality_engine.contract",
                  "factory": "create_engine"},
        "expiry_rule": "measured numbers expire 2027-04-02 or on an "
                       "engine version change, whichever comes first",
        "cost_rule": "median of 5 ok runs over 1,000 cues per "
                     "representative script in cost-measurement.json; "
                     "an expired figure is unknown, never a number",
        "min_samples": _env(3, "ok runs", "policy",
                            "contract floor for a measured cost"),
        "verification_rule": "every verified output is read back; "
                             "readback carries sha256 and byte count "
                             "recomputed from the file on disk",
        "does_not_establish": [
            "that a translation is correct in meaning",
            "that a suggestion improves the line without human review",
            "that this package is signed or merged into a host application"],
        "translates": False, "streaming": False,
        # Cancel is polled during the run (every
        # CANCEL_POLL_EVERY_CUES cues in analyze/apply, and between
        # phases), never only before it starts. One poll interval at
        # the slowest measured apply rate (2,826.5 ms per 1,000 cues)
        # is about 181 ms; the declared bound keeps headroom over it
        # instead of contradicting the package's own measurement.
        "cancellation": {"granularity": "between_units",
                         "worst_case_ms": _env(
                             1000, "ms", "derived",
                             "cancel polled every "
                             f"{CANCEL_POLL_EVERY_CUES} cues and "
                             "between phases; one interval at the "
                             "slowest measured apply rate "
                             "(2826.5 ms per 1000 cues) is about "
                             "181 ms",
                             source="file:cost-measurement.json")},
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
            "version": VERSION,
            # No network and nothing volatile: live is always False,
            # even when asked, and no probe timestamp is published.
            "live": False, "live_volatile": [],
            "operations": m["operations"],
            "languages": m["languages"],
            "costs": [_cost_row("check"), _cost_row("apply"),
                      _cost_row("languages")],
            "limits": m["limits"],
            "state": {"store": "directory", "key": ENGINE_ID,
                      "files": [str(Path(self.state_dir) /
                                     "line-quality-state.json")]
                      if self.state_dir else
                      ["line-quality-state.json"]},
            "streaming": False, "translates": False,
            "cancellation": m["cancellation"],
            "refresh_after": _env(90, "days"),
            "not_applicable": [
                {"field": "costs[].codecs", "reason": "subtitle text "
                 "only; no stream codecs"}],
            "cost_rule": m["cost_rule"], "min_samples": m["min_samples"],
        }

    def run(self, job, progress=None, cancel=None):
        if not isinstance(job, dict):
            job = {}
            result = {"contract_version": CONTRACT_VERSION, "job_id": "",
                      "engine": ENGINE_ID, "operation": "",
                      "status": "failed", "outputs": [], "metrics": {},
                      "warnings": [], "report": {}, "not_applicable": [],
                      "routing": {"reason": "deterministic local check; "
                                  "no provider, no network",
                                  "alternatives": []},
                      "errors": [{"code": "job_shape",
                                  "detail": "job must be a mapping"}]}
            return result
        result = {"contract_version": CONTRACT_VERSION,
                  "job_id": job.get("job_id", ""), "engine": ENGINE_ID,
                  "operation": job.get("operation", ""),
                  "status": "failed", "outputs": [], "metrics": {},
                  "warnings": [], "errors": [], "report": {},
                  "not_applicable": [],
                  "routing": {"reason": "deterministic local check; "
                              "no provider, no network",
                              "alternatives": []}}

        def fail(code, detail):
            result["errors"] = [{"code": code, "detail": detail}]
            return result

        if not isinstance(result["job_id"], str):
            result["job_id"] = ""
            return fail("job_shape", "job_id must be a string")
        if result["operation"] not in ("check", "apply", "languages"):
            return fail("unknown_operation",
                        f"operation {result['operation']!r} is not "
                        "check, apply or languages")
        inputs = job.get("inputs")
        if isinstance(inputs, dict) or not isinstance(inputs, list):
            return fail("inputs_shape",
                        "inputs must be a list of {kind, path}, "
                        "not a mapping")
        for item in inputs:
            if not isinstance(item, dict)                     or not isinstance(item.get("kind"), str)                     or not isinstance(item.get("path"), str):
                return fail("inputs_shape",
                            "each input must be {kind: str, path: str}")
        subs = [i for i in inputs if i["kind"] == "subtitles"]
        if len(subs) != len(inputs):
            return fail("inputs_kind",
                        "only subtitles inputs are accepted; a second "
                        "subtitles input is the aligned source")
        if len(subs) > 2:
            return fail("inputs_shape",
                        "at most two subtitles inputs: target and source")
        state_dir = job.get("state_dir") or self.state_dir
        if not state_dir or not isinstance(state_dir, (str, os.PathLike)):
            return fail("state_location_missing",
                        "state_dir is required as a path; "
                        "no location invented")
        outputs_dir = job.get("outputs_dir")
        if not outputs_dir \
                or not isinstance(outputs_dir, (str, os.PathLike)):
            return fail("outputs_dir_missing",
                        "outputs_dir is required as a path")
        try:
            cancelled = bool(cancel()) if callable(cancel) else False
        except Exception as e:  # caller's cancel hook failed: named, not crash
            return fail("cancel_check_failed", str(e))
        if cancelled:
            result["status"] = "cancelled"
            return result
        options = job.get("options") or {}
        if not isinstance(options, dict):
            return fail("options_shape", "options must be a mapping")
        unknown_options = set(options) - {"language", "languages",
                                          "approve"}
        if unknown_options:
            # a typo'd or unsupported option must refuse, never silently
            # run with generic limits the caller did not ask for
            return fail("options_shape",
                        f"unknown options {sorted(unknown_options, key=repr)}; "
                        "only language, languages and approve are accepted")
        if result["operation"] == "languages" and subs:
            return fail("inputs_shape",
                        "languages takes no inputs; inputs are never "
                        "silently ignored")
        if result["operation"] == "languages" and "language" in options:
            return fail("options_shape",
                        "language is only accepted for check and apply; "
                        "options are never silently ignored")
        if "approve" in options and result["operation"] != "apply":
            return fail("options_shape",
                        "approve is only accepted for apply; approvals "
                        "are never silently ignored")
        language = options.get("language")
        if language is None and options.get("languages") is not None:
            langs = options["languages"]
            if not isinstance(langs, list) or not langs or not all(
                    isinstance(x, (str, dict)) for x in langs):
                return fail("options_shape",
                            "languages must be a non-empty list of "
                            "tags or {tag} records")
            first = langs[0]
            language = first.get("tag") if isinstance(first, dict) \
                else first
        if language is not None and (not isinstance(language, str)
                                     or not language.strip()):
            return fail("options_shape",
                        "language must be a non-empty string tag")
        input_paths = {Path(i["path"]).resolve() for i in subs}

        outputs_root = Path(outputs_dir).resolve()

        def guard_output(path):
            # Preflight every output before writing any: an input is
            # never overwritten, a symlink at the output path never
            # redirects the write outside outputs_dir, and a blocked
            # second output leaves no partial first output behind.
            # A regular file already inside outputs_dir is the job's
            # own previous output and may be replaced on a rerun.
            path = Path(path)
            if path.resolve() in input_paths:
                raise SubtitleIOError(
                    "output_equals_input:refusing to overwrite an "
                    "input file")
            if path.is_symlink():
                raise SubtitleIOError(
                    "output_unwritable:output path is a symlink; "
                    "refusing to write through it outside outputs_dir")
            if path.is_dir():
                raise SubtitleIOError(
                    "output_unwritable:an output path is a directory")
            if path.resolve().parent != outputs_root:
                raise SubtitleIOError(
                    "output_unwritable:output escapes outputs_dir")

        written: list[Path] = []

        def poll_cancel():
            try:
                stopped = bool(cancel()) if callable(cancel) else False
            except Exception as e:
                raise ValueError(f"cancel_check_failed:{e}") from e
            if stopped:
                raise RunCancelled(
                    "cancelled:cancel requested during the run")

        try:
            poll_cancel()
            if result["operation"] == "languages":
                cues, report = [], None
                data = {"languages": [l["tag"] for l in
                                      supported_languages()]}
            else:
                if not subs:
                    return fail("inputs_missing",
                                "inputs: a subtitles input is required")
                cues = read_subtitles(subs[0]["path"])
                if len(subs) > 1:
                    cues = with_source(cues, read_subtitles(subs[1]["path"]))
                poll_cancel()
                report = analyze(cues, language=language, cancel=cancel)
                data = report_dict(cues, report, language)
                if result["operation"] == "apply":
                    approved = options.get("approve") or []
                    if not isinstance(approved, (list, tuple, set)) or \
                            not all(isinstance(a, str) for a in approved):
                        return fail("approval_shape",
                                    "approve must be a list of "
                                    "suggestion id strings")
                    if not approved:
                        return fail("approval_missing",
                                    "apply needs explicit approved "
                                    "suggestion ids; nothing auto-fixed")
                    poll_cancel()
                    fixed = apply_approved(cues, report, set(approved),
                                           cancel=cancel)
                    # The structured report describes the OUTPUT, the
                    # same remainder the CLI door prints after apply:
                    # cue_count, issues and pending suggestions are
                    # the resulting state's, never the input's.
                    poll_cancel()
                    data = report_dict(
                        fixed, analyze(fixed, language=language,
                                       cancel=cancel), language)
                    cues = fixed
                    fmt = Path(subs[0]["path"]).suffix.lower().lstrip(".")
                    out = Path(outputs_dir) / f"fixed.{fmt}"
                    guard_output(out)
                    report_path = Path(outputs_dir) / "report.json"
                    guard_output(report_path)
                    out.parent.mkdir(parents=True, exist_ok=True)
                    written.append(out)
                    out.write_text(format_subtitles(fixed, fmt),
                                   encoding="utf-8")
                    result["outputs"].append(
                        self._output(out, "subtitles", fmt, language))
            poll_cancel()
            out = Path(outputs_dir) / "report.json"
            guard_output(out)
            out.parent.mkdir(parents=True, exist_ok=True)
            written.append(out)
            out.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                           encoding="utf-8")
            result["outputs"].append(
                self._output(out, "structured", "json", language))
            result["report"] = data
            result["metrics"] = {"cue_count": _env(len(cues), "files",
                             "measured", "cues in the output",
                             source="file:line-quality-io-2027-01-02.json")}
            # Declared state file, written in the given state_dir only:
            # last operation and cue count, no subtitle text kept.
            state_path = Path(state_dir) / "line-quality-state.json"
            if state_path.is_symlink():
                raise SubtitleIOError(
                    "output_unwritable:state path is a symlink")
            state_path.parent.mkdir(parents=True, exist_ok=True)
            state_path.write_text(json.dumps(
                {"engine": ENGINE_ID, "operation": result["operation"],
                 "cue_count": len(cues)}, ensure_ascii=False),
                encoding="utf-8")
            result["status"] = "ok"
            if progress is not None:
                try:
                    progress({"job_id": result["job_id"],
                              "engine": ENGINE_ID,
                              "operation": result["operation"],
                              "stage": "done", "phase": "done",
                              "fraction": 1.0, "detail": "done",
                              "done": 1, "total": 1})
                except Exception as e:
                    result["warnings"].append(
                        {"code": "progress_callback_failed",
                         "detail": str(e)})
            return result
        except RunCancelled:
            for path in written:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass
            result["outputs"] = []
            result["status"] = "cancelled"
            return result
        except OSError as e:
            for path in written:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass
            result["outputs"] = []
            return fail("output_unwritable", str(e))
        except (SubtitleIOError, ValueError) as e:
            for path in written:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass
            result["outputs"] = []
            code = str(e).split(":", 1)[0]
            if not re.fullmatch(r"[a-z][a-z_]*", code or ""):
                code = "run_failed"
            return fail(code, str(e))

    @staticmethod
    def _output(path, kind, fmt, language):
        blob = Path(path).read_bytes()
        digest = hashlib.sha256(blob).hexdigest()
        verified = len(blob) > 0
        return {"kind": kind, "path": str(path),
                "size_bytes": len(blob), "format": fmt,
                "language": language, "verified": verified,
                "primary": True,
                "checks": {"readback": f"{len(blob)} bytes "
                           f"sha256:{digest} read back from disk"},
                "readback": f"{len(blob)} bytes sha256:{digest}"}


def create_engine(state_dir=None):
    return _Engine(state_dir)


def capabilities(live=False):
    return _Engine().capabilities(live=live)


def run(job, progress=None, cancel=None):
    return _Engine().run(job, progress=progress, cancel=cancel)
