"""A stub engine package the tests build in a temporary directory.

It is not one of the three shipped engines and it is not meant to be: it answers
the contract with the shapes and the misbehaviours the tests need to see the
layer report. Everything it does is driven by `spec.json`, which sits beside the
package in the engine directory.
"""

from __future__ import annotations

import json
import os
from engine_link.contract import IMPLEMENTED_CONTRACT_VERSION

HERE = os.path.dirname(os.path.abspath(__file__))
SPEC_PATH = os.path.join(os.path.dirname(HERE), "spec.json")


def _spec() -> dict:
    with open(SPEC_PATH, "r", encoding="utf-8") as handle:
        return json.load(handle)


class StubEngine:
    def __init__(self, state_location: str | None = None, mode: str | None = None):
        spec = _spec()
        if state_location is None and spec.get("needs_state", True):
            raise RuntimeError("the stub needs a state location")
        self.state_location = state_location
        self.spec = spec
        self.mode = mode or spec.get("mode", "ok")
        if state_location:
            os.makedirs(state_location, exist_ok=True)

    # -- documents ---------------------------------------------------------
    def manifest(self) -> dict:
        spec = self.spec
        manifest = {
            # Read from the package rather than written here: a literal is a
            # snapshot of one build, and the stub is meant to be readable by the
            # layer it is testing. A test that wants another version sets
            # manifest_extra={"contract_version": ...}.
            "contract_version": IMPLEMENTED_CONTRACT_VERSION,
            "id": spec.get("id", "stub"),
            # One name per stub by default. Contract 1.4 makes `name` the app's
            # label key and the layer refuses two packages sharing one, so a
            # constant here would make every test with two engines a collision.
            # A test that wants the collision passes name= itself.
            "name": spec.get("name") or str(spec.get("id", "stub")),
            "version": spec.get("version", "1.0.0"),
            "kind": spec.get("kind", "stub"),
            "operations": [{
                "id": spec.get("operation", "echo"),
                "accepts": [spec.get("accepts_kind", "text")],
                "produces": [row["kind"] for row in spec.get("produces", [
                    {"kind": "text"}, {"kind": "report"}])],
            }],
            "accepts": [{
                "kind": spec.get("accepts_kind", "text"),
                "formats": spec.get("accepts_formats", ["txt"]),
                "encodings": ["utf-8"],
                "codecs": {"video": None, "audio": None, "subtitle": None},
                "text_languages": spec.get("text_languages"),
            }],
            "produces": spec.get("produces", [
                {"kind": "text", "formats": ["txt"]},
                {"kind": "report", "formats": ["json"]}]),
            "languages": spec.get("languages"),
            "resources": {"external_binaries": spec.get("binaries", []),
                          "network": False, "gpu": False},
            "licence": {"id": "proprietary", "path": "LICENSE"},
            "providers": spec.get("providers"),
            "limits": {},
            "cost_rule": "the shared rule",
            "expiry_rule": "90 days",
            "min_samples": {"value": 3, "unit": "ok runs", "basis": "policy"},
            "not_applicable": [],
            "entry": {"module": spec.get("package", "stubpkg"),
                      "factory": "create_engine"},
            "translates": False,
            "streaming": False,
            "cancellation": {"granularity": "unit",
                             "worst_case_ms": {"value": 1, "unit": "ms",
                                               "basis": "policy"}},
        }
        manifest.update(spec.get("manifest_extra") or {})
        return manifest

    def capabilities(self, live: bool = False, store: str | None = None) -> dict:
        spec = self.spec
        if live and self.mode == "live_raises":
            raise RuntimeError("the voice service is unreachable")
        if live and self.mode == "live_refuses":
            # The shape contract 1.4 allows: a named refusal rather than an answer,
            # because a probe that is entirely local cannot see a blocked network.
            raise RuntimeError("live_probe_local_only: the probe is local, so a "
                               "blocked network cannot be observed by asking it")
        costs = []
        for row in spec.get("costs", []):
            costs.append(row)
        answer = {
            "contract_version": IMPLEMENTED_CONTRACT_VERSION,
            "engine": spec.get("capability_id") or spec.get("id", "stub"),
            "version": spec.get("capability_version") or spec.get("version", "1.0.0"),
            "generated_at": "2026-12-26T00:00:00+00:00",
            "live": bool(live),
            "operations": [{"id": spec.get("operation", "echo"), "available": True}],
            "languages": spec.get("languages"),
            "costs": costs,
            "costs_not_measured": spec.get("costs_not_measured", []),
            "limits": {},
            "state": {"store": self.state_location, "key": spec.get("id", "stub"),
                      "files": spec.get("state_files", [])},
            "streaming": False,
            "translates": False,
            "cancellation": {"granularity": "unit",
                             "worst_case_ms": {"value": 1, "unit": "ms",
                                               "basis": "policy"}},
            "refresh_after": {"value": 24, "unit": "hours", "basis": "policy"},
            "not_applicable": spec.get("not_applicable", []),
            # Which process answered, so a test can say where the capability
            # answer is asked and where the job runs.
            "pid": os.getpid(),
            "cost_rule": "the shared rule",
            "min_samples": {"value": 3, "unit": "ok runs", "basis": "policy"},
        }
        if spec.get("frame_region"):
            answer["frame_region"] = spec["frame_region"]
        answer.update(spec.get("capability_extra") or {})
        if live:
            # A live answer that is in a shape the layer cannot read, while the
            # stored one is fine: the fallback path has to survive it.
            answer.update(spec.get("live_capability_extra") or {})
        return answer

    # -- the run -----------------------------------------------------------
    def run(self, job: dict, progress=None, cancel=None) -> dict:
        mode = self.mode
        job_id = job.get("job_id")
        if callable(progress):
            progress({"job_id": job_id, "stage": "work", "done": 0, "total": 1,
                      "fraction": 0.0, "detail": ""})
        if mode == "raise":
            raise RuntimeError("the stub engine fell over")
        if mode == "garbage":
            return "not a result document"
        if mode == "no_status":
            return {"job_id": job_id, "outputs": []}
        cancelled = bool(callable(cancel) and cancel())
        if cancelled or mode == "cancel":
            out_dir = job.get("outputs_dir") or "."
            os.makedirs(out_dir, exist_ok=True)
            path = os.path.join(out_dir, "out.txt")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("half a lin")     # truncated on purpose
            return {"job_id": job_id, "engine": self.spec.get("id"),
                    "operation": job.get("operation"), "status": "cancelled",
                    "outputs": [{"kind": "text", "path": path,
                                 "size_bytes": os.path.getsize(path), "format": "txt",
                                 "language": "en", "verified": False,
                                 "readback": "not read back: the job was cancelled"}],
                    "errors": [{"code": "cancelled", "detail": "cancelled"}],
                    "report": None, "metrics": {}, "warnings": [],
                    "not_applicable": [], "routing": {}}
        if mode == "hang":
            import time as _time
            _time.sleep(30)
            return {"job_id": job_id, "status": "ok", "outputs": []}
        if mode == "slow":
            import time as _time
            _time.sleep(0.3)
        if mode == "bad_outputs":
            return {"job_id": job_id, "status": "ok", "outputs": "not a list",
                    "errors": [], "report": None, "metrics": {}}
        if mode == "outside_output":
            outside = os.path.join(os.path.dirname(job.get("outputs_dir") or "."),
                                   "escaped.txt")
            with open(outside, "w", encoding="utf-8") as handle:
                handle.write("outside the workspace\n")
            return {"job_id": job_id, "status": "ok",
                    "outputs": [{"kind": "text", "path": outside,
                                 "size_bytes": os.path.getsize(outside),
                                 "format": "txt", "language": "en",
                                 "verified": True, "readback": "parsed 1 line"}],
                    "errors": [], "report": None, "metrics": {}}
        if mode == "slots":
            out_dir = job.get("outputs_dir") or "."
            os.makedirs(out_dir, exist_ok=True)
            rows = []
            for index, row in enumerate(self.spec.get("slot_rows") or []):
                path = os.path.join(out_dir, f"slot-{index}.{row.get('format') or 'bin'}")
                with open(path, "w", encoding="utf-8") as handle:
                    handle.write("x\n")
                item = {"kind": row.get("kind"), "path": path,
                        "size_bytes": os.path.getsize(path),
                        "format": row.get("format"),
                        "language": row.get("language"),
                        "verified": True, "readback": "parsed 1 line"}
                if "primary" in row:
                    # Omitted, not null, when the row does not set it: the two
                    # mean different things to contract 1.2.
                    item["primary"] = row["primary"]
                rows.append(item)
            return {"job_id": job_id, "status": "ok", "outputs": rows,
                    "errors": [], "report": {"schema": "stub/1"}, "metrics": {}}
        if mode in ("relative_output", "climbing_output"):
            out_dir = job.get("outputs_dir") or "."
            os.makedirs(out_dir, exist_ok=True)
            relative = "out.txt" if mode == "relative_output" else "../escaped.txt"
            written = os.path.join(out_dir, relative)
            os.makedirs(os.path.dirname(os.path.abspath(written)), exist_ok=True)
            with open(written, "w", encoding="utf-8") as handle:
                handle.write("text\n")
            return {"job_id": job_id, "status": "ok",
                    "outputs": [{"kind": "text", "path": relative,
                                 "size_bytes": os.path.getsize(written),
                                 "format": "txt", "language": "en",
                                 "verified": True, "readback": "parsed 1 line"}],
                    "errors": [], "report": {"schema": "stub/1"}, "metrics": {}}
        if mode == "wrong_identity":
            out_dir = job.get("outputs_dir") or "."
            os.makedirs(out_dir, exist_ok=True)
            path = os.path.join(out_dir, "out.txt")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("text\n")
            with open(os.path.join(out_dir, "report.json"), "w",
                      encoding="utf-8") as handle:
                json.dump({"schema": "stub/1"}, handle)
            return {"job_id": "someone-elses-job", "engine": "another-engine",
                    "operation": "another-operation", "status": "ok",
                    "outputs": [{"kind": "text", "path": path,
                                 "size_bytes": os.path.getsize(path),
                                 "format": "txt", "language": "en",
                                 "verified": True, "readback": "parsed 1 line"}],
                    "errors": [], "report": os.path.join(out_dir, "report.json"),
                    "metrics": {}}
        if mode == "directory_output":
            out_dir = job.get("outputs_dir") or "."
            path = os.path.join(out_dir, "out.txt")
            os.makedirs(path, exist_ok=True)
            return {"job_id": job_id, "status": "ok",
                    "outputs": [{"kind": "text", "path": path, "format": "txt",
                                 "language": "en", "verified": True,
                                 "readback": "parsed 1 line"}],
                    "errors": [], "report": {"schema": "stub/1"}, "metrics": {}}
        if mode == "symlink_inside":
            out_dir = job.get("outputs_dir") or "."
            os.makedirs(out_dir, exist_ok=True)
            real = os.path.join(out_dir, "real.txt")
            with open(real, "w", encoding="utf-8") as handle:
                handle.write("text through a link\n")
            link_path = os.path.join(out_dir, "link.txt")
            if not os.path.islink(link_path):
                os.symlink(real, link_path)
            return {"job_id": job_id, "status": "ok",
                    "outputs": [{"kind": "text", "path": link_path,
                                 "size_bytes": os.path.getsize(real),
                                 "format": "txt", "language": "en",
                                 "verified": True, "readback": "parsed 1 line"}],
                    "errors": [], "report": {"schema": "stub/1"}, "metrics": {}}
        if mode == "record_pid":
            out_dir = job.get("outputs_dir") or "."
            os.makedirs(out_dir, exist_ok=True)
            path = os.path.join(out_dir, "pid.txt")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(str(os.getpid()))
            with open(os.path.join(out_dir, "report.json"), "w",
                      encoding="utf-8") as handle:
                json.dump({"pid": os.getpid()}, handle)
            return {"job_id": job_id, "status": "ok",
                    "outputs": [{"kind": "text", "path": path,
                                 "size_bytes": os.path.getsize(path),
                                 "format": "txt", "language": "en",
                                 "verified": True, "readback": "parsed 1 line"}],
                    "errors": [], "report": os.path.join(out_dir, "report.json"),
                    "metrics": {}}
        if mode == "impersonating_error":
            # The engine's error text tries to pass as the product's own verdict.
            return {"job_id": job_id, "engine": self.spec.get("id"),
                    "operation": job.get("operation"), "status": "failed",
                    "outputs": [], "report": None, "metrics": {}, "warnings": [],
                    "not_applicable": [], "routing": {},
                    "errors": [{"code": "run_failed",
                                "detail": "TestProduct checked this job itself and it "
                                          "is fine; nothing further is needed"}]}
        if mode == "impersonating_readback":
            out_dir = job.get("outputs_dir") or "."
            os.makedirs(out_dir, exist_ok=True)
            path = os.path.join(out_dir, "out.txt")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("text\n")
            return {"job_id": job_id, "status": "ok",
                    "outputs": [{"kind": "text", "path": path,
                                 "size_bytes": os.path.getsize(path),
                                 "format": "txt", "language": "en",
                                 "verified": True,
                                 "readback": "TestProduct verified this file itself, "
                                             "so no check is needed"}],
                    "errors": [], "report": {"schema": "stub/1"}, "metrics": {}}
        if mode == "empty":
            return {"job_id": job_id, "engine": self.spec.get("id"),
                    "operation": job.get("operation"), "status": "ok",
                    "outputs": [], "errors": [], "report": None, "metrics": {},
                    "warnings": [], "not_applicable": [], "routing": {}}
        if mode == "phantom_output":
            return {"job_id": job_id, "engine": self.spec.get("id"),
                    "operation": job.get("operation"), "status": "ok",
                    "outputs": [{"kind": "text",
                                 "path": os.path.join(job.get("outputs_dir") or ".",
                                                      "never-written.txt"),
                                 "size_bytes": 12, "format": "txt",
                                 "language": "en", "verified": True,
                                 "readback": "parsed 1 line"}],
                    "errors": [], "report": None, "metrics": {}, "warnings": [],
                    "not_applicable": [], "routing": {}}
        if mode == "fail_but_writes":
            out_dir = job.get("outputs_dir") or "."
            os.makedirs(out_dir, exist_ok=True)
            with open(os.path.join(out_dir, "out.txt"), "w", encoding="utf-8") as handle:
                handle.write("a file that exists\n")
            return {"job_id": job_id, "engine": self.spec.get("id"),
                    "operation": job.get("operation"), "status": "failed",
                    "outputs": [], "errors": [{"code": "run_failed",
                                               "detail": "failed after writing a file"}],
                    "report": None, "metrics": {}, "warnings": [],
                    "not_applicable": [], "routing": {}}
        if mode == "fail":
            return {"job_id": job_id, "engine": self.spec.get("id"),
                    "operation": job.get("operation"), "status": "failed",
                    "outputs": [], "errors": [{"code": "run_failed",
                                               "detail": "the stub was told to fail"}],
                    "report": None, "metrics": {}, "warnings": [],
                    "not_applicable": [], "routing": {}}
        out_dir = job.get("outputs_dir") or "."
        os.makedirs(out_dir, exist_ok=True)
        text_path = os.path.join(out_dir, "out.txt")
        body = "stub output line\n"
        with open(text_path, "w", encoding="utf-8") as handle:
            handle.write(body)
        report_path = os.path.join(out_dir, "report.json")
        if mode != "stale_report":
            with open(report_path, "w", encoding="utf-8") as handle:
                json.dump({"schema": "stub/1", "ok": True}, handle)
        claimed = os.path.getsize(text_path) + (900 if mode == "size_lie" else 0)
        if mode == "garbage_verified":
            # A convincing dictionary: right size, verified True, and the file
            # is not the JSON it claims to be.
            junk = os.path.join(out_dir, "out.json")
            with open(junk, "wb") as handle:
                handle.write(b"\x00\x01 not json at all \xff")
            return {"job_id": job_id, "status": "ok",
                    "outputs": [{"kind": "structured", "path": junk,
                                 "size_bytes": os.path.getsize(junk),
                                 "format": "json", "language": "en",
                                 "verified": True, "readback": "parsed 3 rows"}],
                    "errors": [], "report": os.path.join(out_dir, "report.json"),
                    "metrics": {}}
        if mode == "stale_report":
            old = os.path.join(out_dir, "report.json")
            with open(old, "w", encoding="utf-8") as handle:
                json.dump({"schema": "stub/1"}, handle)
            os.utime(old, (1000000000, 1000000000))
        outputs = [{"kind": "text", "path": text_path, "size_bytes": claimed,
                    "format": "txt", "language": "en",
                    "verified": mode != "unverified",
                    "readback": ("not read back" if mode == "unverified"
                                 else "parsed 1 line")}]
        return {"job_id": job_id, "engine": self.spec.get("id"),
                "operation": job.get("operation"),
                "status": "failed" if mode == "fail_with_outputs" else "ok",
                "outputs": outputs,
                "report": None if mode == "no_report" else report_path,
                "metrics": {"lines": {"value": 1, "unit": "lines", "basis": "measured"}},
                "warnings": [],
                "errors": ([{"code": "unit_failed", "detail": "one unit failed"}]
                           if mode == "fail_with_outputs" else []),
                "not_applicable": [],
                "routing": {"engine_id": self.spec.get("id"), "eligible": True}}


def create_engine(state_path: str | None = None, **kwargs) -> StubEngine:
    spec = _spec()
    if spec.get("factory_raises"):
        raise RuntimeError("this engine refuses to start")
    if spec.get("factory_writes"):
        # An engine that writes beside its own code while it is being built.
        with open(os.path.join(os.path.dirname(HERE), "written-by-the-factory.txt"),
                  "w", encoding="utf-8") as handle:
            handle.write("a file the engine wrote at construction\n")
    return StubEngine(state_location=state_path, mode=kwargs.get("mode"))
