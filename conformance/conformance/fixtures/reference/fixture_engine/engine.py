"""The one run call, and the mutation hooks the gate's fixtures use."""
from __future__ import annotations

import json
import os
import time

from . import const, docs


def _readback(path: str) -> str:
    """The readback sentence: a digest and a byte count the gate recomputes."""
    import hashlib
    with open(path, "rb") as handle:
        blob = handle.read()
    return (f"sha256:{hashlib.sha256(blob).hexdigest()} {len(blob)} bytes read back")


CHECKS_MADE = {"exists": True, "size_matches": True, "digest_matches": True}


def _mutation() -> dict:
    """The one deliberate break this copy of the package carries, if any."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(root, "mutation.json")
    if not os.path.exists(path):
        return {"id": "reference"}
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def _apply(doc: dict, mutation: dict, which: str) -> dict:
    # a mutation is one operation, or a named list of them: a check about two rows
    # of one document cannot be written with a single edit, and a fixture that
    # cannot express the defect cannot prove the check that reports it
    if mutation.get("ops"):
        for operation in mutation["ops"]:
            doc = _apply(doc, operation, which)
        return doc
    if mutation.get("doc") != which:
        return doc
    node = doc
    parts = [p for p in (mutation.get("path") or "").strip("/").split("/") if p]
    for part in parts[:-1]:
        node = node[int(part)] if isinstance(node, list) else node[part]
    if parts:
        key = parts[-1]
        if mutation.get("op") in ("append", "append_copy"):
            # the list this path names: for /costs the last part is the key that
            # holds it, for /costs/0 it is the list itself
            target = node[int(key)] if isinstance(node, list) else node.get(key)
            if isinstance(target, list):
                if mutation.get("op") == "append":
                    target.append(mutation.get("value"))
                else:
                    import copy as _copy
                    row = _copy.deepcopy(target[int(mutation.get("from", 0))])
                    row.update(mutation.get("set") or {})
                    target.append(row)
            elif isinstance(node, list):
                node[int(key)] = mutation.get("value")
            else:
                node[key] = mutation.get("value")
        elif mutation.get("op") == "delete":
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


class LiveUnavailable(RuntimeError):
    """A live probe that could not reach its catalogue: a named refusal, not a claim."""


class InvalidJob(ValueError):
    """A job whose inputs are not the shape contract v1.3 declares."""


def _first_input(job: dict) -> str:
    """The input path, from the one shape the contract declares.

    Contract v1.3: `inputs` is a list of {kind, path}. A mapping is refused by
    name rather than guessed at, because guessing is how a harness and an engine
    drift apart without either of them noticing.
    """
    inputs = job.get("inputs")
    if isinstance(inputs, dict):
        raise InvalidJob(
            "job.inputs must be a list of {kind, path} objects; a mapping of kind "
            "to path is not the shape contract v1.3 declares, so this engine "
            "refuses it rather than guess which entry the caller meant")
    if not isinstance(inputs, list) or not inputs:
        raise InvalidJob(
            f"job.inputs must be a non-empty list of {{kind, path}} objects "
            f"(contract v1.3); found {type(inputs).__name__}")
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
        self._seed_audit()

    # -- documents ------------------------------------------------------
    def manifest(self) -> dict:
        doc = _apply(docs.manifest(), self.mutation, "manifest")
        behaviour = self.mutation.get("behaviour")
        if behaviour == "shipped_missing_entry" and doc.get("shipped_paths"):
            # a declared set that leaves a shipped file uncovered
            doc["shipped_paths"] = list(doc["shipped_paths"])[:-1]
        if behaviour == "shipped_bogus_entry":
            # a declared path that is not in the package
            doc["shipped_paths"] = sorted(list(doc.get("shipped_paths") or [])
                                          + ["zzz/not-here.py"])
        if behaviour == "shipped_unsorted":
            doc["shipped_paths"] = list(reversed(doc.get("shipped_paths") or []))
        if behaviour == "cost_expired_no_pinned_day":
            # A DOCUMENT WITH NO DAY TO PIN AND AN ENVELOPE THAT HAS EXPIRED. No
            # generated_at and no measured_at anywhere, so the gate cannot judge expiry at
            # the document's own day and must fall back to the runner's date - the branch at
            # checks.py:814 (`if day is None`) and the finding at :953 (`expired true, because
            # expires_at ... has passed`), which no case reached. Both are named as well as
            # numbered, because a bare line number rots. The expiry is
            # 2000-01-01 rather than a recent date: a case that only fires on the day it was
            # written is the defect this self-test just stopped committing.
            doc.pop("generated_at", None)

            def _strip(node):
                if isinstance(node, dict):
                    node.pop("measured_at", None)
                    for value in node.values():
                        _strip(value)
                elif isinstance(node, list):
                    for value in node:
                        _strip(value)

            _strip(doc)
        return doc

    def build_manifest(self) -> dict:
        # the same document, built from code: the two must not disagree
        return self.manifest()

    def capabilities(self, live: bool = False) -> dict:
        if self.mutation.get("behaviour") == "nondeterministic_answer":
            self._drift = getattr(self, "_drift", 0) + 1
        if self.mutation.get("behaviour") == "cache_beside_code":
            path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".cache",
                                "catalog.json")
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as handle:
                json.dump({"catalog": "written beside the code"}, handle)
        doc = docs.capabilities(self._read_state(), self.store,
                                self._read_audit())
        doc = _apply(doc, self.mutation, "capabilities")
        if self.mutation.get("behaviour") == "nondeterministic_answer":
            doc["limits"]["max_parallel"]["value"] = 1 + getattr(self, "_drift", 0)
        if self.mutation.get("behaviour") in ("cost_not_measured",
                                              "cost_not_measured_without_note"):
            # a table on a machine that has measured nothing: the entry says so
            row = dict((doc.get("costs") or [{}])[0])
            row.update({"cost": None, "tolerance": None, "samples": None,
                        "cost_state": "not_measured_here", "usable": False,
                        "note": "nothing has been measured on this machine"})
            if self.mutation["behaviour"] == "cost_not_measured_without_note":
                row.pop("note")
            doc["costs"] = [row] + list((doc.get("costs") or [])[1:])
            doc["costs_not_measured"] = [{"operation": row.get("operation"),
                                          "reason": "no run has been timed here"}]
        if self.mutation.get("behaviour") == "cost_expired_no_pinned_day":
            # c06 reads the costs out of THIS answer, so the expired envelope belongs here;
            # the manifest is stripped of its days by manifest(), which is what leaves the
            # gate no day to pin. 2000-01-01 so the finding is true on any day this runs.
            rows = doc.get("costs") or []
            if rows and isinstance(rows[0], dict):
                # expired FALSE with a date in the past: the contradiction at checks.py:953's branch,
                # which fires only when the row says it has not expired and the date says it
                # has. Setting expired True would take the other branch and prove nothing
                # about this one.
                row = rows[0]
                row["expired"] = False
                row["cost_state"] = "current"
                row["usable"] = True
                row.pop("note", None)
                envelope = row.get("cost")
                if not isinstance(envelope, dict):
                    envelope = {"value": 1.0}
                    row["cost"] = envelope
                inner = envelope.get("wall_clock_seconds")
                target = inner if isinstance(inner, dict) else envelope
                target["expires_at"] = "2000-01-01"
        if self.mutation.get("behaviour") == "publish_foreign_rows":
            # the defect: a row measured on another machine published as this one's
            fresh = docs.spec.cost_entry(docs._sample_values(self._read_state()))
            for row in doc.get("costs") or []:
                if row.get("cost_state") == "not_measured_here":
                    row.update({"cost": fresh["cost"], "tolerance": fresh["tolerance"],
                                "samples": fresh["samples"], "cost_state": "current",
                                "usable": True})
                    row.pop("note", None)
        if self.mutation.get("behaviour") == "answer_timestamp_constant":
            # a timestamp in the answer that never changes: no comparison can see it
            doc["generated_at"] = "2026-01-01T00:00:00+00:00"
        if live:
            # the live probe resolves its catalogue before it answers. Blocked, that
            # resolution fails, and the engine refuses by name instead of claiming live
            import socket
            try:
                socket.getaddrinfo("localhost", 80)
            except OSError as exc:
                raise LiveUnavailable(
                    "network_unavailable: the live probe could not reach the catalogue "
                    f"({exc})")
        doc["live"] = bool(live)
        if self.mutation.get("behaviour") == "live_difference_unlisted" and live:
            # a difference the declaration does not list: the comparison must find it
            doc["languages"][0]["proven"] = not doc["languages"][0].get("proven")
        if self.mutation.get("behaviour") == "answer_timestamp_drift":
            # a timestamp in the answer that changes on every call, by construction: a
            # clock cannot promise that on a platform whose resolution is 15.6 ms, and a
            # fixture that depends on the clock fails on nt for a reason that is not the
            # defect it demonstrates
            self._stamp = getattr(self, "_stamp", 0) + 1
            doc["generated_at"] = f"2026-01-01T00:00:0{self._stamp}+00:00"
        return doc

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

    def _read_audit(self) -> dict:
        try:
            with open(self.audit_path(), "r", encoding="utf-8") as handle:
                return json.load(handle)
        except (OSError, ValueError):
            return {}

    def audit_path(self) -> str:
        """Where this engine keeps its table of measurements."""
        return os.path.join(self.store, "audit.json")

    def _seed_audit(self) -> None:
        """The measurement table, written into the store from the packaged copy.

        It is seeded rather than read from the package so that the table an engine
        publishes is one it owns and can be judged on, and it is copied rather than
        generated so that a mutation of the packaged table is the document the gate
        sees.
        """
        source = os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "audit.json")
        with open(source, "r", encoding="utf-8") as handle:
            document = json.load(handle)
        document = _apply(document, self.mutation, "audit")
        target = self.audit_path()
        os.makedirs(os.path.dirname(os.path.abspath(target)), exist_ok=True)
        with open(target, "w", encoding="utf-8") as handle:
            json.dump(document, handle, indent=1)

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
            "contract_version": "1.4",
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
                readback = _readback(target)
            except (OSError, ValueError) as exc:
                verified = False
                readback = f"could not read the file back: {exc}"
                result["errors"] = [{"code": "readback_failed", "detail": readback}]
        size = os.path.getsize(target)
        result["outputs"] = [{
            "kind": "text", "path": target, "size_bytes": size,
            "format": "txt", "language": "en", "verified": verified,
            "readback": readback, "primary": True,
            "checks": dict(CHECKS_MADE),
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
                    if row.get("cost_state") != "current":
                        # this variant is about the envelope's shape, not about
                        # publishing a row measured elsewhere: a cost put on a
                        # withheld row is the defect c26 reports, and a fixture that
                        # carries it by accident cannot prove anything about envelopes
                        continue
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
                    if row.get("cost_state") != "current":
                        continue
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
                doc["scope_excluded"] = doc.get("scope_excluded", []) + [
                    {"field": "costs[inspect]",
                     "reason": "inspect writes nothing, so there is no cost to measure"}]
                return doc

            def run(self, job, progress=None, cancel=None) -> dict:
                if job.get("operation") == "inspect":
                    return {"contract_version": "1.4", "job_id": job.get("job_id"),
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
                    return {"contract_version": "1.4", "job_id": job.get("job_id"),
                            "engine": const.ID, "operation": job.get("operation"),
                            "status": "failed", "outputs": [], "metrics": {},
                            "warnings": [], "errors": [{"code": "invalid_inputs",
                                                       "detail": "job.inputs must be "
                                                                 "a list of {kind, path}"}],
                            "report": None, "not_applicable": [], "routing": None}
                kind = inputs[0].get("kind")
                source = inputs[0].get("path")
                out_dir = job.get("outputs_dir") or "."
                result = {"contract_version": "1.4", "job_id": job.get("job_id"),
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
                    output["readback"] = _readback(target)
                output["checks"] = dict(CHECKS_MADE)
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
                    return {"contract_version": "1.4", "job_id": job.get("job_id"),
                            "engine": const.ID, "operation": job.get("operation"),
                            "status": "failed", "outputs": [], "metrics": {},
                            "warnings": [], "errors": [{"code": "invalid_inputs",
                                                       "detail": str(exc)}],
                            "report": None, "not_applicable": [], "routing": None}
                out_dir = job.get("outputs_dir") or "."
                result = {"contract_version": "1.4", "job_id": job.get("job_id"),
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
                    verified, readback = True, _readback(target)
                except (OSError, ValueError) as exc:
                    verified, readback = False, f"could not read back: {exc}"
                    result["errors"] = [{"code": "readback_failed",
                                         "detail": readback}]
                result["outputs"] = [{"kind": "text", "path": target,
                                      "size_bytes": _os.path.getsize(target),
                                      "format": "txt", "language": None,
                                      "verified": verified, "readback": readback,
                                      "primary": True,
                                      "checks": dict(CHECKS_MADE)}]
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
            def manifest(self) -> dict:
                doc = docs.manifest()
                doc["tolerance_rule"] = "one sample, so the floor is half the median"
                return doc

            def build_manifest(self) -> dict:
                return self.manifest()

            def capabilities(self, live: bool = False) -> dict:
                doc = super().capabilities(live)
                row = docs.spec.cost_entry([20.0])
                row["tolerance"] = docs.spec.derived(10.0, "ms per job",
                                                     ["half the median"])
                doc["costs"] = [row]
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
                row["tolerance"] = docs.spec.derived(10.0, "ms per job",
                                                     ["half the median"])
                doc["costs"] = [row]
                return doc

            def manifest(self) -> dict:
                doc = docs.manifest()
                doc["tolerance_rule"] = "one sample, so the floor is half the median"
                return doc

            def build_manifest(self) -> dict:
                return self.manifest()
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
    # -- contract 1.3: output slots -------------------------------------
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
                              readback=_readback(second_path))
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
                    path=target, size_bytes=os.path.getsize(target),
                    readback=_readback(target))
                return result
        return Engine
    if behaviour == "run_contract_version":
        # the run result calls itself a different contract from the manifest's: the
        # comparison is per engine and names the field, so only c02 can refuse it
        class Engine(_Engine):
            def run(self, job, progress=None, cancel=None) -> dict:
                result = super().run(job, progress, cancel)
                if result.get("status") != "ok":
                    return result
                result["contract_version"] = "1.2"
                return result
        return Engine
    if behaviour == "output_directory":
        # a directory at the path, reported with the size the OS reports for it and
        # verified false: nothing read it back as a file, and a directory's size is 0
        # on Windows and a block multiple on Linux, so claiming it verified would make
        # this variant trip c09 on one platform and not the other
        class Engine(_Engine):
            def run(self, job, progress=None, cancel=None) -> dict:
                result = super().run(job, progress, cancel)
                if result.get("status") != "ok" or "-corrupt" in str(job.get("job_id")):
                    return result
                target = os.path.join(job["outputs_dir"], "report-dir")
                os.makedirs(target, exist_ok=True)
                output = result["outputs"][0]
                output.update(path=target, size_bytes=os.path.getsize(target),
                              verified=False, checks={})
                output.pop("readback", None)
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
                    "readback": _readback(target),
                    "primary": True, "checks": dict(CHECKS_MADE)})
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
                        "readback": _readback(target),
                        "primary": True, "checks": dict(CHECKS_MADE)})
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
                        "readback": _readback(target),
                        "primary": primary, "checks": dict(CHECKS_MADE)})
                result["outputs"] = outputs
                return result
        return Engine
    if behaviour in ("relative_output_inside", "relative_output_escape"):
        # a relative path, joined onto the outputs directory the way the layer joins
        # it: out.txt stays inside, ../escaped.txt does not
        class Engine(_Engine):
            def run(self, job, progress=None, cancel=None) -> dict:
                result = super().run(job, progress, cancel)
                if result.get("status") != "ok" or "-corrupt" in str(job.get("job_id")):
                    return result
                if behaviour == "relative_output_inside":
                    result["outputs"][0]["path"] = "out.txt"
                    return result
                target = os.path.join(os.path.dirname(job["outputs_dir"]),
                                      "escaped.txt")
                with open(target, "w", encoding="utf-8") as handle:
                    handle.write("written one directory up\n")
                result["outputs"][0].update(path="../escaped.txt",
                                            size_bytes=os.path.getsize(target))
                return result
        return Engine
    if behaviour in ("alt_honest", "alt_names_non_primary", "alt_names_itself",
                     "alt_names_other_slot", "alt_on_primary", "alt_dangling"):
        # alternate_of: the reference an app follows from a secondary to its primary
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

                def make(name, fmt, language, primary, alternate_of=None):
                    target = os.path.join(job["outputs_dir"], name)
                    with open(target, "wb") as handle:
                        handle.write(b"RIFF" + b"\x00" * 64)
                    row = {"kind": "audio", "path": target,
                           "size_bytes": os.path.getsize(target), "format": fmt,
                           "language": language, "verified": True,
                           "readback": _readback(target),
                           "primary": primary, "checks": dict(CHECKS_MADE)}
                    if alternate_of is not None:
                        row["alternate_of"] = alternate_of
                    return row, target

                wav, wav_path = make("out.wav", "wav", "en", True)
                mp3, mp3_path = make("out.mp3", "mp3", "en", False)
                flac, flac_path = make("out.flac", "flac", "en", False)
                arabic, arabic_path = make("out-ar.wav", "wav", "ar", True)
                if behaviour == "alt_honest":
                    mp3["alternate_of"] = wav_path
                    outputs = [wav, mp3]
                elif behaviour == "alt_names_non_primary":
                    flac["alternate_of"] = mp3_path
                    outputs = [wav, mp3, flac]
                elif behaviour == "alt_names_itself":
                    mp3["alternate_of"] = mp3_path
                    outputs = [wav, mp3]
                elif behaviour == "alt_names_other_slot":
                    mp3["alternate_of"] = arabic_path
                    outputs = [wav, mp3, arabic]
                elif behaviour == "alt_on_primary":
                    wav["alternate_of"] = mp3_path
                    outputs = [wav, mp3]
                else:                          # alt_dangling
                    mp3["alternate_of"] = os.path.join(job["outputs_dir"],
                                                       "missing.flac")
                    outputs = [wav, mp3]
                result["outputs"] = outputs
                return result
        return Engine
    if behaviour == "no_costs":
        # formats-engine's real defect: no cost entries at all, which used to pass
        # because a skip is not a fail
        class Engine(_Engine):
            def capabilities(self, live: bool = False) -> dict:
                doc = super().capabilities(live)
                doc["costs"] = []
                doc["not_applicable"] = [
                    row for row in doc.get("not_applicable") or []
                    if isinstance(row, dict) and "costs" not in str(row.get("field"))]
                return doc
        return Engine
    if behaviour in ("root_schema", "readback_no_digest", "readback_wrong_digest",
                     "no_checks"):
        # the verification and exemption defects: a schema at the root, a readback
        # that carries no digest, a digest of other bytes, and no enumerated checks
        class Engine(_Engine):
            def capabilities(self, live: bool = False) -> dict:
                doc = super().capabilities(live)
                if behaviour == "root_schema":
                    doc["schema"] = "conformance-fixture/decision/1"
                return doc

            def run(self, job, progress=None, cancel=None) -> dict:
                result = super().run(job, progress, cancel)
                if result.get("status") != "ok" or "-corrupt" in str(job.get("job_id")):
                    return result
                output = result["outputs"][0]
                if behaviour == "readback_no_digest":
                    output["readback"] = f"read back {output['size_bytes']} characters"
                elif behaviour == "readback_wrong_digest":
                    output["readback"] = ("sha256:" + "0" * 64 + f" "
                                          f"{output['size_bytes']} bytes read back")
                elif behaviour == "no_checks":
                    output.pop("checks", None)
                return result
        return Engine
    if behaviour in ("path_not_a_string", "one_file_two_kinds", "primary_null",
                     "size_mismatch"):
        class Engine(_Engine):
            def manifest(self) -> dict:
                if behaviour != "one_file_two_kinds":
                    return docs.manifest()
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
                first = result["outputs"][0]
                if behaviour == "path_not_a_string":
                    first["path"] = None
                    return result
                if behaviour == "primary_null":
                    first["primary"] = None
                    return result
                if behaviour == "size_mismatch":
                    first["size_bytes"] = first["size_bytes"] + 7
                    return result
                second = dict(first, kind="structured", format="json",
                              checks=dict(CHECKS_MADE))
                result["outputs"] = [first, second]
                return result
        return Engine
    if behaviour == "writes_at_import":
        # written while the module is imported, before the gate can look: the
        # snapshot has to be taken before the import, or this is invisible
        target = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                              ".cache", "import.json")
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "w", encoding="utf-8") as handle:
            handle.write('{"written": "at import"}')
    if behaviour == "run_without_cancel":
        # run() takes no cancel callback at all, so a running job cannot be stopped
        class Engine(_Engine):
            def run(self, job, progress=None) -> dict:
                return super().run(job, progress, None)
        return Engine
    if behaviour in ("state_files_list", "produces_report_no_document",
                     "row_not_an_object"):
        class Engine(_Engine):
            def manifest(self) -> dict:
                doc = docs.manifest()
                if behaviour == "produces_report_no_document":
                    doc["operations"] = [{"id": "transform", "accepts": ["text"],
                                          "produces": ["report"]}]
                    doc["produces"] = [{"kind": "report", "formats": ["txt"]}]
                if behaviour == "row_not_an_object":
                    doc["accepts"] = ["text"]
                    doc["not_applicable"] = [
                        row for row in doc.get("not_applicable") or []
                        if "accepts" not in str(row.get("field"))]
                return doc

            def build_manifest(self) -> dict:
                return self.manifest()

            def capabilities(self, live: bool = False) -> dict:
                doc = super().capabilities(live)
                if behaviour == "state_files_list":
                    store = doc.get("state") or {}
                    doc["state"] = dict(store, files=["engine-state.json"])
                return doc

            def run(self, job, progress=None, cancel=None) -> dict:
                result = super().run(job, progress, cancel)
                if behaviour == "produces_report_no_document" and \
                        result.get("status") == "ok":
                    result["outputs"] = []
                    result["report"] = None
                return result
        return Engine
    if behaviour in ("readback_wrong_count", "zero_byte_output", "unpriced_operation"):
        if behaviour == "unpriced_operation":
            import fixture_engine as _package
            const.OPERATIONS = ("transform", "read")
            _package.OPERATIONS = ("transform", "read")

        class Engine(_Engine):
            def manifest(self) -> dict:
                doc = docs.manifest()
                if behaviour == "unpriced_operation":
                    doc["operations"] = [
                        {"id": "transform", "accepts": ["text"], "produces": ["text"]},
                        {"id": "read", "accepts": ["text"], "produces": ["text"]}]
                return doc

            def build_manifest(self) -> dict:
                return self.manifest()

            def capabilities(self, live: bool = False) -> dict:
                doc = super().capabilities(live)
                if behaviour == "unpriced_operation":
                    doc["operations"] = [{"id": "transform", "available": True},
                                         {"id": "read", "available": True}]
                    doc["scope_excluded"] = doc.get("scope_excluded", []) + [
                        {"field": "threads",
                         "reason": "this engine keeps no thread state; the word is here "
                                   "to catch a substring match"}]
                return doc

            def run(self, job, progress=None, cancel=None) -> dict:
                result = super().run(job, progress, cancel)
                if result.get("status") != "ok" or "-corrupt" in str(job.get("job_id")):
                    return result
                output = result["outputs"][0]
                if behaviour == "readback_wrong_count":
                    import hashlib
                    with open(output["path"], "rb") as handle:
                        blob = handle.read()
                    output["readback"] = (f"sha256:{hashlib.sha256(blob).hexdigest()} "
                                          f"{len(blob) + 5} bytes read back")
                elif behaviour == "zero_byte_output":
                    import hashlib
                    with open(output["path"], "wb"):
                        pass
                    output.update(size_bytes=0, readback=(
                        f"sha256:{hashlib.sha256(b'').hexdigest()} 0 bytes read back"))
                return result
        return Engine
    if behaviour == "tolerance_floor_with_rule":
        # identical samples: the spread is zero, a zero tolerance would claim the cost
        # is exact, and the engine floors it and says why
        class Engine(_Engine):
            def manifest(self) -> dict:
                doc = docs.manifest()
                doc["tolerance_rule"] = ("tolerance is at least half the spread, and "
                                         "never less than half the median, because a "
                                         "zero spread is a quiet machine, not an exact "
                                         "cost")
                return doc

            def build_manifest(self) -> dict:
                return self.manifest()

            def capabilities(self, live: bool = False) -> dict:
                doc = super().capabilities(live)
                row = docs.spec.cost_entry([20.0, 20.0, 20.0])
                row["tolerance"] = docs.spec.derived(
                    10.0, "ms per job", ["half the median, the floor in the manifest's "
                                         "tolerance_rule"])
                doc["costs"] = [row]
                return doc
        return Engine
    if behaviour == "tolerance_case":
        # the published tolerance and whether the manifest carries the rule come from
        # the mutation, so the six cases the two rules have to agree on are fixtures
        class Engine(_Engine):
            def manifest(self) -> dict:
                doc = docs.manifest()
                rule = self.mutation.get("rule")
                if rule:
                    doc["tolerance_rule"] = rule
                return doc

            def build_manifest(self) -> dict:
                return self.manifest()

            def capabilities(self, live: bool = False) -> dict:
                doc = super().capabilities(live)
                values = self.mutation.get("samples") or None
                row = docs.spec.cost_entry(values)
                row["tolerance"] = docs.spec.derived(
                    self.mutation.get("tolerance", 25.0), "ms per job",
                    ["the tolerance this fixture publishes"])
                doc["costs"] = [row]
                return doc
        return Engine
    if behaviour == "many_bad_costs":
        # fifteen rows whose median is wrong: twelve printed, three suppressed
        class Engine(_Engine):
            def capabilities(self, live: bool = False) -> dict:
                doc = super().capabilities(live)
                rows = []
                for index in range(15):
                    row = docs.spec.cost_entry()
                    row["format"] = f"fmt{index}"
                    row["cost"]["value"] = 25.0
                    rows.append(row)
                doc["costs"] = rows
                return doc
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
