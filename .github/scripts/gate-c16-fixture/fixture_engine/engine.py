"""The one run call, and the mutation hooks the gate's fixtures use."""
from __future__ import annotations

import json
import os
import time

from . import const, docs


def _mutation() -> dict:
    """The one deliberate break this copy of the package carries, if any."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(root, "mutation.json")
    if not os.path.exists(path):
        return {"id": "reference"}
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def _apply(doc: dict, mutation: dict, which: str) -> dict:
    if mutation.get("doc") != which:
        return doc
    node = doc
    parts = [p for p in (mutation.get("path") or "").strip("/").split("/") if p]
    for part in parts[:-1]:
        node = node[int(part)] if isinstance(node, list) else node[part]
    if parts:
        key = parts[-1]
        if mutation.get("op") == "delete":
            if isinstance(node, list):
                node.pop(int(key))
            else:
                node.pop(key, None)
        else:
            if isinstance(node, list):
                node[int(key)] = mutation.get("value")
            else:
                node[key] = mutation.get("value")
    return doc


class StateLocationMissing(RuntimeError):
    """Raised when nobody says where state goes: never guessed."""


class InvalidJob(ValueError):
    """A job whose inputs are not the shape contract v1.2 declares."""


def _first_input(job: dict) -> str:
    """The input path, from the one shape the contract declares.

    Contract v1.2: `inputs` is a list of {kind, path}. A mapping is refused by
    name rather than guessed at, because guessing is how a harness and an engine
    drift apart without either of them noticing.
    """
    inputs = job.get("inputs")
    if isinstance(inputs, dict):
        raise InvalidJob(
            "job.inputs must be a list of {kind, path} objects; a mapping of kind "
            "to path is not the shape contract v1.2 declares, so this engine "
            "refuses it rather than guess which entry the caller meant")
    if not isinstance(inputs, list) or not inputs:
        raise InvalidJob(
            f"job.inputs must be a non-empty list of {{kind, path}} objects "
            f"(contract v1.2); found {type(inputs).__name__}")
    first = inputs[0]
    if not isinstance(first, dict) or not isinstance(first.get("kind"), str) \
            or not isinstance(first.get("path"), str):
        raise InvalidJob(
            f"job.inputs[0] must be {{kind, path}} with both a string kind and a "
            f"string path; found {first!r}")
    return first["path"]


class _Engine:
    id = const.ID

    def __init__(self, state_path: str | None = None, store: str | None = None):
        self.mutation = _mutation()
        if not state_path:
            if self.mutation.get("behaviour") == "default_state_in_home":
                # the defect: a location invented in the user's home
                state_path = os.path.join(os.path.expanduser("~"),
                                          ".fixture-engine-state.json")
            else:
                raise StateLocationMissing(
                    "no state location was given: the app must pass state_path, and "
                    "this engine does not read a default from the user's home")
        self.state_path = state_path
        self.store = store or os.path.dirname(os.path.abspath(self.state_path))
        self._seed_state()

    # -- documents ------------------------------------------------------
    def manifest(self) -> dict:
        return _apply(docs.manifest(), self.mutation, "manifest")

    def build_manifest(self) -> dict:
        return _apply(docs.manifest(), self.mutation, "manifest")

    def capabilities(self, live: bool = False) -> dict:
        if self.mutation.get("behaviour") == "cache_beside_code":
            path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".cache",
                                "catalog.json")
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as handle:
                json.dump({"catalog": "written beside the code"}, handle)
        doc = docs.capabilities(self._read_state(), self.store)
        return _apply(doc, self.mutation, "capabilities")

    # -- state ----------------------------------------------------------
    def _seed_state(self) -> None:
        """The measurement history this engine persists, once, on first load."""
        data = self._read_state()
        if "costs" in data:
            return
        data.setdefault("costs", {})["transform"] = {
            "txt": {"recorded_at": docs.spec.today() + "T04:05:00+00:00",
                    "values": list(docs.spec.COST_SAMPLES),
                    "runs": len(docs.spec.COST_SAMPLES),
                    "evidence": "three timed transform runs on a 2 kB text file",
                    "how_to_reproduce": "run the gate's job three times and time each"}
        }
        data.setdefault("store", self.store)
        os.makedirs(os.path.dirname(os.path.abspath(self.state_path)), exist_ok=True)
        with open(self.state_path, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=1)

    def _read_state(self) -> dict:
        try:
            with open(self.state_path, "r", encoding="utf-8") as handle:
                return json.load(handle)
        except (OSError, ValueError):
            return {}

    def _write_state(self, values: dict) -> None:
        data = self._read_state()
        data.update(values)
        data.setdefault("store", self.store)
        os.makedirs(os.path.dirname(os.path.abspath(self.state_path)), exist_ok=True)
        with open(self.state_path, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=1)

    # -- run ------------------------------------------------------------
    def run(self, job: dict, progress=None, cancel=None) -> dict:
        behaviour = self.mutation.get("behaviour")
        started = time.monotonic()
        job_id = job.get("job_id")
        operation = job.get("operation")
        outputs_dir = job.get("outputs_dir") or "."
        result = {
            "contract_version": "1.3",
            "job_id": job_id,
            "engine": const.ID,
            "operation": operation,
            "status": "failed",
            "outputs": [],
            "metrics": {},
            "warnings": [],
            "errors": [],
            "report": None,
            "not_applicable": [],
            "routing": {"engine_id": const.ID, "eligible": True,
                        "basis": "the only engine that offers transform/txt",
                        "cost": docs.spec.cost_envelope()},
        }
        try:
            source = _first_input(job)
        except InvalidJob as exc:
            result["errors"] = [{"code": "invalid_inputs", "detail": str(exc)}]
            return result
        if operation != "transform" or not source or not os.path.exists(source):
            result["errors"] = [{"code": "bad_job",
                                 "detail": f"cannot read input {source!r}"}]
            return result
        if callable(cancel) and cancel():
            result["status"] = "cancelled"
            result["errors"] = [{"code": "cancelled", "detail": "cancelled before start"}]
            return result
        if progress:
            progress({"job_id": job_id, "stage": "starting", "done": 0, "total": 1,
                      "fraction": 0.0, "detail": "reading"})
        os.makedirs(outputs_dir, exist_ok=True)
        target = os.path.join(outputs_dir, "out.txt")
        with open(source, "r", encoding="utf-8") as handle:
            text = handle.read()
        with open(target, "w", encoding="utf-8") as handle:
            handle.write(text.upper())
        if progress:
            progress({"job_id": job_id, "stage": "writing", "done": 1, "total": 1,
                      "fraction": 1.0, "detail": "written"})
        # give the gate's corruption run its window: a real engine reads the
        # file back after writing it, and that read is what verification means
        time.sleep(0.08)
        verified, readback = True, ""
        if behaviour == "lying_verify":
            readback = "assumed written"
        else:
            try:
                with open(target, "r", encoding="utf-8") as handle:
                    back = handle.read()
                if not back:
                    raise ValueError("the file read back empty")
                readback = f"read back {len(back)} characters"
            except (OSError, ValueError) as exc:
                verified = False
                readback = f"could not read the file back: {exc}"
                result["errors"] = [{"code": "readback_failed", "detail": readback}]
        # --- the Windows containment probe, this copy only ----------------
        # The gate's c16 judges an output path against the job's outputs_dir
        # after realpath and case fold. On Linux that fold is a no-op, so the
        # rule can only be exercised where the filesystem is case-insensitive.
        # Each mode below makes the reported path one of the shapes that rule
        # exists for; the expectation for each is written down in the job.
        mode = os.environ.get("GATE_C16_MODE", "inside")
        if mode == "fold":
            target = os.path.join(os.path.dirname(outputs_dir).upper(),
                                  os.path.basename(outputs_dir), "out.txt")
        elif mode in ("junction", "symlink"):
            # the target is spelled with different letter case from the
            # workspace, so realpath and case fold both have to work
            outside = os.path.join(os.path.dirname(outputs_dir).upper(),
                                   "OUTSIDE")
            os.makedirs(outside, exist_ok=True)
            link_dir = os.path.join(outputs_dir, "link")
            if not os.path.exists(link_dir):
                if mode == "junction":
                    import subprocess
                    made = subprocess.run(["cmd", "/c", "mklink", "/J", link_dir, outside],
                                          capture_output=True, text=True)
                    if made.returncode != 0:
                        raise RuntimeError("could not make a junction: "
                                           + (made.stderr or made.stdout).strip())
                else:
                    try:
                        os.symlink(outside, link_dir, target_is_directory=True)
                    except OSError as exc:
                        raise RuntimeError(f"could not make a symlink: {exc}")
            target = os.path.join(link_dir, "out.txt")
            with open(target, "w", encoding="utf-8") as handle:
                handle.write(text.upper())
        elif mode == "caseprefix":
            # an escape that only a case fold plus a separator-closed prefix
            # can tell from the workspace: JOB-10 beside job-1
            sibling = os.path.join(os.path.dirname(outputs_dir).upper(),
                                   os.path.basename(outputs_dir).upper() + "0")
            os.makedirs(sibling, exist_ok=True)
            target = os.path.join(sibling, "out.txt")
            with open(target, "w", encoding="utf-8") as handle:
                handle.write(text.upper())
        elif mode == "prefix":
            sibling = outputs_dir + "0"
            os.makedirs(sibling, exist_ok=True)
            target = os.path.join(sibling, "out.txt")
            with open(target, "w", encoding="utf-8") as handle:
                handle.write(text.upper())
        size = os.path.getsize(target)
        result["outputs"] = [{
            "kind": "text", "path": target, "size_bytes": size,
            "format": "txt", "language": "en", "verified": verified,
            "readback": readback, "primary": True,
        }]
        result["status"] = "ok" if verified else "failed"
        result["metrics"] = {
            "wall_ms": docs.spec.measured(round((time.monotonic() - started) * 1000, 1),
                                          "ms", "one transform job",
                                          "state:costs.transform.txt"),
            "characters": docs.spec.measured(len(text), "characters",
                                             "the input this job read",
                                             "file:measurements.json#ram-mb"),
        }
        if behaviour == "unregistered_schema":
            result["report"] = {"schema": "fixture-engine/whatever/7",
                                "decision": {"ok": True}}
        elif behaviour == "registered_but_invalid":
            result["report"] = {"schema": "conformance-fixture/decision/1"}
        elif behaviour == "schema_inside_decision":
            # the nested document carries its own schema, with no wrapper
            result["report"] = {"decision": {
                "schema": "conformance-fixture/decision/1", "ok": True,
                "detail": "uppercased the text"}}
        else:
            result["report"] = {"schema": "conformance-fixture/decision/1",
                                "ok": True, "detail": "uppercased the text"}
        self._write_state({"last_run": {"job_id": job_id, "status": result["status"]}})
        if progress:
            progress({"job_id": job_id, "stage": "done", "done": 1, "total": 1,
                      "fraction": 1.0, "detail": "finished"})
        return result


def _engine_class():
    """The reference class, or the one deliberately broken shape this copy carries."""
    behaviour = _mutation().get("behaviour")
    if behaviour == "static_manifest":
        # a manifest written by hand at import time and served as if generated,
        # with nothing the code can regenerate
        frozen = docs.manifest()

        class Engine(_Engine):
            build_manifest = None

            def manifest(self) -> dict:
                import copy as _copy
                return _copy.deepcopy(frozen)
        return Engine
    if behaviour == "decision_only":
        # produces a decision, not a file: the document in the result is the delivery
        class Engine(_Engine):
            def manifest(self) -> dict:
                doc = docs.manifest()
                doc["operations"] = [{"id": "transform", "accepts": ["text"],
                                      "produces": ["decision"]}]
                doc["produces"] = [{"kind": "decision", "formats": ["json"]}]
                return doc

            def build_manifest(self) -> dict:
                return self.manifest()

            def run(self, job, progress=None, cancel=None) -> dict:
                result = super().run(job, progress, cancel)
                if result.get("status") == "ok":
                    # a decision operation delivers a document, not a file; a
                    # refusal stays a refusal
                    result["outputs"] = []
                return result
        return Engine
    if behaviour == "populated_codecs":
        # the shape both real engines carry: a cost row whose codecs is populated
        # (one codec name, two nulls) and whose envelope members are scalars
        class Engine(_Engine):
            def capabilities(self, live: bool = False) -> dict:
                doc = super().capabilities(live)
                for row in doc.get("costs") or []:
                    row["codecs"] = {"video": None, "audio": "aac",
                                     "subtitle": None}
                    row["cost"] = {
                        "value": 20.0, "unit": "s", "basis": "measured",
                        "measured_at": docs.spec.today(),
                        "expires_at": docs.spec.expiry(),
                        "sample": "one sentence of what was measured",
                        "source": "gate fixture", "derived_from": None,
                        "sample_ref": "state:costs.transform.txt",
                        "range": {"low": 10.0, "high": 60.0},
                    }
                doc["not_applicable"] = [
                    {"field": "costs[0].codecs.video",
                     "reason": "this conversion carries no video stream"},
                    {"field": "costs[0].codecs.subtitle",
                     "reason": "this conversion carries no subtitle stream"},
                    {"field": "limits.max_minutes",
                     "reason": "the fixture does not limit input length"},
                ]
                return doc
        return Engine
    if behaviour == "scalar_envelope":
        # a cost envelope whose members are exactly what the contract allows:
        # string unit, string basis, sentence sample, null derived_from, dict range
        class Engine(_Engine):
            def capabilities(self, live: bool = False) -> dict:
                doc = super().capabilities(live)
                for row in doc.get("costs") or []:
                    row["cost"] = {
                        "value": 20.0, "unit": "s", "basis": "measured",
                        "measured_at": docs.spec.today(),
                        "expires_at": docs.spec.expiry(),
                        "sample": "one sentence of what was measured",
                        "source": "gate fixture", "derived_from": None,
                        "sample_ref": "state:costs.transform.txt",
                        "range": {"low": 10.0, "high": 60.0},
                    }
                return doc
        return Engine
    if behaviour == "probe_and_convert":
        # one operation that writes a file and one that inspects and writes
        # nothing: producing nothing is correct for the second
        import fixture_engine as _package
        const.OPERATIONS = ("transform", "inspect")
        _package.OPERATIONS = ("transform", "inspect")

        class Engine(_Engine):
            def manifest(self) -> dict:
                doc = docs.manifest()
                doc["operations"] = [
                    {"id": "transform", "accepts": ["text"], "produces": ["text"]},
                    {"id": "inspect", "accepts": ["text"], "produces": []},
                ]
                return doc

            def build_manifest(self) -> dict:
                return self.manifest()

            def capabilities(self, live: bool = False) -> dict:
                doc = super().capabilities(live)
                doc["operations"] = [{"id": "transform", "available": True},
                                     {"id": "inspect", "available": True}]
                return doc

            def run(self, job, progress=None, cancel=None) -> dict:
                if job.get("operation") == "inspect":
                    return {"contract_version": "1.3", "job_id": job.get("job_id"),
                            "engine": const.ID, "operation": "inspect",
                            "status": "ok", "outputs": [], "metrics": {},
                            "warnings": [], "errors": [], "report": None,
                            "not_applicable": [],
                            "routing": {"engine_id": const.ID, "eligible": True,
                                        "basis": "inspects without writing",
                                        "cost": docs.spec.cost_envelope()}}
                return super().run(job, progress, cancel)
        return Engine
    if behaviour == "two_input_kinds":
        # image works; the pdf path claims verification it never did, so the gate
        # must exercise both kinds for c09 to see it
        class Engine(_Engine):
            def manifest(self) -> dict:
                doc = docs.manifest()
                doc["accepts"] = [
                    {"kind": "image", "formats": ["png"], "encodings": ["binary"],
                     "codecs": None, "text_languages": None},
                    {"kind": "pdf", "formats": ["pdf"], "encodings": ["binary"],
                     "codecs": None, "text_languages": None},
                ]
                doc["operations"] = [{"id": "transform", "accepts": ["image", "pdf"],
                                      "produces": ["text"]}]
                doc["not_applicable"] = docs.NOT_APPLICABLE_MANIFEST + [
                    {"field": "accepts[0].text_languages",
                     "reason": "an image carries no text language"},
                    {"field": "accepts[1].text_languages",
                     "reason": "a pdf page carries no text language field"},
                ]
                return doc

            def build_manifest(self) -> dict:
                return self.manifest()

            def run(self, job, progress=None, cancel=None) -> dict:
                import os as _os
                inputs = job.get("inputs")
                if not isinstance(inputs, list) or not inputs:
                    return {"contract_version": "1.3", "job_id": job.get("job_id"),
                            "engine": const.ID, "operation": job.get("operation"),
                            "status": "failed", "outputs": [], "metrics": {},
                            "warnings": [], "errors": [{"code": "invalid_inputs",
                                                       "detail": "job.inputs must be "
                                                                 "a list of {kind, path}"}],
                            "report": None, "not_applicable": [], "routing": None}
                kind = inputs[0].get("kind")
                source = inputs[0].get("path")
                out_dir = job.get("outputs_dir") or "."
                result = {"contract_version": "1.3", "job_id": job.get("job_id"),
                          "engine": const.ID, "operation": job.get("operation"),
                          "status": "failed", "outputs": [], "metrics": {},
                          "warnings": [], "errors": [], "report": None,
                          "not_applicable": [],
                          "routing": {"engine_id": const.ID, "eligible": True,
                                      "basis": "reads an image or a pdf",
                                      "cost": docs.spec.cost_envelope()}}
                if not source or not _os.path.exists(source):
                    result["errors"] = [{"code": "bad_job", "detail": "no input"}]
                    return result
                _os.makedirs(out_dir, exist_ok=True)
                target = _os.path.join(out_dir, f"out-{kind}.txt")
                with open(source, "rb") as handle:
                    blob = handle.read()
                with open(target, "w", encoding="utf-8") as handle:
                    handle.write(f"{kind}: {len(blob)} bytes\n")
                output = {"kind": "text", "path": target,
                          "size_bytes": _os.path.getsize(target), "format": "txt",
                          "language": None, "verified": True, "primary": True}
                if kind != "pdf":
                    output["readback"] = "read back the digest"
                result["outputs"] = [output]
                result["status"] = "ok"
                result["metrics"] = {"wall_ms": docs.spec.measured(
                    5.0, "ms", "one read job", "state:costs.transform.txt")}
                result["report"] = {"schema": "conformance-fixture/decision/1",
                                    "ok": True, "detail": f"read a {kind}"}
                return result
        return Engine
    if behaviour == "windows_state_path":
        # correct on Windows, run on Linux: the declared paths must still be read
        class Engine(_Engine):
            def capabilities(self, live: bool = False) -> dict:
                doc = super().capabilities(live)
                store = doc.get("state") or {}
                files = store.get("files") or {}
                doc["state"] = dict(store, files={
                    name: "C:\\Users\\gate\\AppData\\Local\\fixture\\" +
                          os.path.basename(value)
                    for name, value in files.items()})
                return doc
        return Engine
    if behaviour == "image_engine":
        # an engine whose read path takes an image and nothing else: the harness
        # must supply a real PNG, or this engine has no honest way to be run
        class Engine(_Engine):
            def manifest(self) -> dict:
                doc = docs.manifest()
                doc["operations"] = [{"id": "transform", "accepts": ["image"],
                                      "produces": ["text"]}]
                doc["accepts"] = [{"kind": "image", "formats": ["png"],
                                   "encodings": ["binary"],
                                   "codecs": {"video": None, "audio": None,
                                              "subtitle": None},
                                   "text_languages": None}]
                doc["produces"] = [{"kind": "text", "formats": ["txt"]}]
                doc["languages"] = None
                doc["not_applicable"] = docs.NOT_APPLICABLE_MANIFEST + [
                    {"field": "accepts[0].text_languages",
                     "reason": "an image carries no text language"},
                    {"field": "accepts[0].codecs.video",
                     "reason": "a still image carries no video stream"},
                    {"field": "accepts[0].codecs.audio",
                     "reason": "a still image carries no audio stream"},
                    {"field": "accepts[0].codecs.subtitle",
                     "reason": "a still image carries no subtitle stream"},
                    {"field": "languages",
                     "reason": "this engine reads images, not text"},
                ]
                doc["scope_excluded"] = [{"field": "audio",
                                          "reason": "this engine reads still images"}]
                return doc

            def build_manifest(self) -> dict:
                return self.manifest()

            def capabilities(self, live: bool = False) -> dict:
                doc = super().capabilities(live)
                for row in doc.get("costs") or []:
                    row["codecs"] = {"video": None, "audio": None,
                                     "subtitle": "subrip"}
                doc["not_applicable"] = [
                    {"field": "limits.max_minutes",
                     "reason": "the fixture does not limit input length"},
                    {"field": "costs[0].codecs.video",
                     "reason": "an image has no video stream"},
                    {"field": "costs[0].codecs.audio",
                     "reason": "an image has no audio stream"},
                ]
                return doc

            def run(self, job, progress=None, cancel=None) -> dict:
                import hashlib
                import os as _os
                import time as _time
                started = _time.monotonic()
                try:
                    source = _first_input(job)
                except InvalidJob as exc:
                    return {"contract_version": "1.3", "job_id": job.get("job_id"),
                            "engine": const.ID, "operation": job.get("operation"),
                            "status": "failed", "outputs": [], "metrics": {},
                            "warnings": [], "errors": [{"code": "invalid_inputs",
                                                       "detail": str(exc)}],
                            "report": None, "not_applicable": [], "routing": None}
                out_dir = job.get("outputs_dir") or "."
                result = {"contract_version": "1.3", "job_id": job.get("job_id"),
                          "engine": const.ID, "operation": job.get("operation"),
                          "status": "failed", "outputs": [], "metrics": {},
                          "warnings": [], "errors": [], "report": None,
                          "not_applicable": [],
                          "routing": {"engine_id": const.ID, "eligible": True,
                                      "basis": "the only engine that reads png",
                                      "cost": docs.spec.cost_envelope()}}
                if not source or not _os.path.exists(source):
                    result["errors"] = [{"code": "bad_job",
                                         "detail": f"cannot read {source!r}"}]
                    return result
                if progress:
                    progress({"job_id": job.get("job_id"), "stage": "reading",
                              "done": 0, "total": 1, "fraction": 0.0,
                              "detail": "reading the image"})
                with open(source, "rb") as handle:
                    blob = handle.read()
                if not blob.startswith(b"\x89PNG"):
                    result["errors"] = [{"code": "not_an_image",
                                         "detail": "the input is not a PNG"}]
                    return result
                _os.makedirs(out_dir, exist_ok=True)
                target = _os.path.join(out_dir, "out.txt")
                with open(target, "w", encoding="utf-8") as handle:
                    handle.write(hashlib.sha256(blob).hexdigest() + "\n")
                _time.sleep(0.08)
                try:
                    with open(target, "r", encoding="utf-8") as handle:
                        back = handle.read()
                    if not back.strip():
                        raise ValueError("the file read back empty")
                    verified, readback = True, f"read back {len(back)} characters"
                except (OSError, ValueError) as exc:
                    verified, readback = False, f"could not read back: {exc}"
                    result["errors"] = [{"code": "readback_failed",
                                         "detail": readback}]
                result["outputs"] = [{"kind": "text", "path": target,
                                      "size_bytes": _os.path.getsize(target),
                                      "format": "txt", "language": None,
                                      "verified": verified, "readback": readback,
                                      "primary": True}]
                result["status"] = "ok" if verified else "failed"
                result["metrics"] = {
                    "wall_ms": docs.spec.measured(
                        round((_time.monotonic() - started) * 1000, 1), "ms",
                        "one read job", "state:costs.transform.txt")}
                result["report"] = {"schema": "conformance-fixture/decision/1",
                                    "ok": True, "detail": "hashed the image"}
                self._write_state({"last_run": {"job_id": job.get("job_id")}})
                return result
        return Engine
    if behaviour == "single_sample_cost":
        # the defect this build exists to catch: a cost envelope that says it is
        # measured, with one sample behind it against its own declared minimum of
        # three. Everything else in the row is arithmetically consistent, which is
        # why c06 cannot see it: a median of one and a spread of zero are correct
        # for one sample.
        class Engine(_Engine):
            def capabilities(self, live: bool = False) -> dict:
                doc = super().capabilities(live)
                doc["costs"] = [docs.spec.cost_entry([20.0])]
                return doc
        return Engine
    if behaviour == "unmeasured_cost":
        # the honest counterpart: no measurement claimed, so no sample floor
        # applies. This one must pass.
        class Engine(_Engine):
            def capabilities(self, live: bool = False) -> dict:
                doc = super().capabilities(live)
                row = docs.spec.cost_entry([20.0])
                row["cost"].update({
                    "basis": "policy", "sample": None, "source": None,
                    "sample_ref": None,
                    "derived_from": ["not measured: fewer than 3 ok runs, so no range "
                                     "is established and the number is not used"],
                })
                row["secondary_costs"] = []
                row["note"] = ("not measured yet: fewer than 3 ok runs, so no number "
                               "is offered")
                doc["costs"] = [row]
                return doc
        return Engine
    if behaviour == "accepts_mapping_inputs":
        # the engine that has not conformed: it takes the old 1.0 mapping shape
        # and says nothing about it, so a harness that kept sending it would pass
        # this engine for ever
        class Engine(_Engine):
            def run(self, job, progress=None, cancel=None) -> dict:
                inputs = job.get("inputs")
                if isinstance(inputs, dict):
                    job = dict(job)
                    kind, path = next(iter(inputs.items()), (None, None))
                    job["inputs"] = [{"kind": kind, "path": path}]
                return super().run(job, progress, cancel)
        return Engine
    # -- contract 1.2: output slots -------------------------------------
    if behaviour in ("two_primaries", "slot_without_primary",
                     "secondary_same_format", "primary_and_alternate"):
        # one slot, two files: the four ways an engine can get that right or wrong
        class Engine(_Engine):
            def run(self, job, progress=None, cancel=None) -> dict:
                result = super().run(job, progress, cancel)
                if result.get("status") != "ok" or "-corrupt" in str(job.get("job_id")):
                    return result
                first = result["outputs"][0]
                second_path = os.path.join(os.path.dirname(first["path"]), "out.md")
                with open(second_path, "w", encoding="utf-8") as handle:
                    handle.write("the same text, as markdown\n")
                second = dict(first, path=second_path, format="md",
                              size_bytes=os.path.getsize(second_path),
                              readback="read back the markdown")
                if behaviour == "two_primaries":
                    second["primary"] = True
                elif behaviour == "slot_without_primary":
                    first["primary"] = False
                    second["primary"] = False
                elif behaviour == "secondary_same_format":
                    second["format"] = "txt"   # same format as the primary
                    second["primary"] = False
                else:                      # primary_and_alternate: the honest case
                    second["primary"] = False
                result["outputs"] = [first, second]
                return result
        return Engine
    if behaviour == "undeclared_kind":
        # a file kind the contract names, which this operation never declared
        class Engine(_Engine):
            def run(self, job, progress=None, cancel=None) -> dict:
                result = super().run(job, progress, cancel)
                if result.get("status") == "ok":
                    result["outputs"][0]["kind"] = "image"
                return result
        return Engine
    if behaviour == "non_file_kind":
        # `report` is not a file kind: the document belongs in the run result, and a
        # file declared as a report reaches an app that cannot render it
        class Engine(_Engine):
            def manifest(self) -> dict:
                doc = docs.manifest()
                doc["operations"] = [{"id": "transform", "accepts": ["text"],
                                      "produces": ["report"]}]
                doc["produces"] = [{"kind": "report", "formats": ["txt"]}]
                return doc

            def build_manifest(self) -> dict:
                return self.manifest()

            def run(self, job, progress=None, cancel=None) -> dict:
                result = super().run(job, progress, cancel)
                if result.get("status") == "ok":
                    result["outputs"][0]["kind"] = "report"
                return result
        return Engine
    if behaviour == "output_outside":
        # a real file, the right size, written where the job did not ask for it
        class Engine(_Engine):
            def run(self, job, progress=None, cancel=None) -> dict:
                result = super().run(job, progress, cancel)
                if result.get("status") != "ok" or "-corrupt" in str(job.get("job_id")):
                    return result
                escape = os.path.join(os.path.dirname(job["outputs_dir"]), "escape")
                os.makedirs(escape, exist_ok=True)
                target = os.path.join(escape, "out.txt")
                with open(target, "w", encoding="utf-8") as handle:
                    handle.write("written outside the outputs directory\n")
                result["outputs"][0].update(
                    path=target, size_bytes=os.path.getsize(target))
                return result
        return Engine
    if behaviour == "output_directory":
        # a directory at the path, reported with the size the OS reports for it
        class Engine(_Engine):
            def run(self, job, progress=None, cancel=None) -> dict:
                result = super().run(job, progress, cancel)
                if result.get("status") != "ok" or "-corrupt" in str(job.get("job_id")):
                    return result
                target = os.path.join(job["outputs_dir"], "report-dir")
                os.makedirs(target, exist_ok=True)
                result["outputs"][0].update(
                    path=target, size_bytes=os.path.getsize(target))
                return result
        return Engine
    if behaviour == "two_kinds":
        # the same content as text and as structured: two kinds, two slots, both
        # primaries, and nothing for an app to guess
        class Engine(_Engine):
            def manifest(self) -> dict:
                doc = docs.manifest()
                doc["operations"] = [{"id": "transform", "accepts": ["text"],
                                      "produces": ["text", "structured"]}]
                doc["produces"] = [{"kind": "text", "formats": ["txt"]},
                                   {"kind": "structured", "formats": ["json"]}]
                return doc

            def build_manifest(self) -> dict:
                return self.manifest()

            def run(self, job, progress=None, cancel=None) -> dict:
                result = super().run(job, progress, cancel)
                if result.get("status") != "ok" or "-corrupt" in str(job.get("job_id")):
                    return result
                target = os.path.join(job["outputs_dir"], "out.json")
                with open(target, "w", encoding="utf-8") as handle:
                    json.dump({"text": "the gate speaks once"}, handle)
                result["outputs"].append({
                    "kind": "structured", "path": target,
                    "size_bytes": os.path.getsize(target), "format": "json",
                    "language": "en", "verified": True,
                    "readback": f"read back {os.path.getsize(target)} bytes",
                    "primary": True})
                return result
        return Engine
    if behaviour == "two_languages":
        # one kind, two languages: two slots, and language is what tells them apart
        class Engine(_Engine):
            def manifest(self) -> dict:
                doc = docs.manifest()
                doc["operations"] = [{"id": "transform", "accepts": ["text"],
                                      "produces": ["audio"]}]
                doc["produces"] = [{"kind": "audio", "formats": ["wav"]}]
                return doc

            def build_manifest(self) -> dict:
                return self.manifest()

            def run(self, job, progress=None, cancel=None) -> dict:
                result = super().run(job, progress, cancel)
                if result.get("status") != "ok" or "-corrupt" in str(job.get("job_id")):
                    return result
                outputs = []
                for language in ("en", "ar"):
                    target = os.path.join(job["outputs_dir"], f"out-{language}.wav")
                    with open(target, "wb") as handle:
                        handle.write(b"RIFF" + b"\x00" * 64)
                    outputs.append({
                        "kind": "audio", "path": target,
                        "size_bytes": os.path.getsize(target), "format": "wav",
                        "language": language, "verified": True,
                        "readback": f"read back {os.path.getsize(target)} bytes",
                        "primary": True})
                result["outputs"] = outputs
                return result
        return Engine
    if behaviour in ("two_alternates_same_format", "two_alternates_distinct"):
        # one primary and two alternates: the second alternate must be a third
        # format, not a second copy of the first alternate
        class Engine(_Engine):
            def manifest(self) -> dict:
                doc = docs.manifest()
                doc["operations"] = [{"id": "transform", "accepts": ["text"],
                                      "produces": ["audio"]}]
                doc["produces"] = [{"kind": "audio", "formats": ["wav"]}]
                return doc

            def build_manifest(self) -> dict:
                return self.manifest()

            def run(self, job, progress=None, cancel=None) -> dict:
                result = super().run(job, progress, cancel)
                if result.get("status") != "ok" or "-corrupt" in str(job.get("job_id")):
                    return result
                second_format = ("mp3" if behaviour == "two_alternates_same_format"
                                 else "flac")
                outputs = []
                for name, fmt, primary in (("out.wav", "wav", True),
                                           ("out.mp3", "mp3", False),
                                           (f"out.{second_format}", second_format, False)):
                    target = os.path.join(job["outputs_dir"], name)
                    with open(target, "wb") as handle:
                        handle.write(b"RIFF" + b"\x00" * 64)
                    outputs.append({
                        "kind": "audio", "path": target,
                        "size_bytes": os.path.getsize(target), "format": fmt,
                        "language": "en", "verified": True,
                        "readback": f"read back {os.path.getsize(target)} bytes",
                        "primary": primary})
                result["outputs"] = outputs
                return result
        return Engine
    if behaviour == "run_without_progress":
        # the call the app makes is run(job, progress=..., cancel=...)
        class Engine(_Engine):
            def run(self, job, cancel=None):
                return super().run(job, progress=None, cancel=cancel)
        return Engine
    return _Engine


Engine = _engine_class()


def engine(**kwargs) -> Engine:
    return Engine(**kwargs)
