"""Gather evidence from one engine, in its own process.

Every contract call is attempted and its outcome recorded. A call that raises
is evidence, not a lost run: the checks read what happened and name it. The
probe never edits an engine's code; the one mutation it performs is on a
module attribute it restores immediately, to prove the manifest follows the
code.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as _dt
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import traceback

from . import jobs, loader


def _safe(record: dict, key: str, func, *args, **kwargs):
    try:
        value = func(*args, **kwargs)
        record[key] = {"ok": True, "value": value}
        return value
    except Exception as exc:
        record[key] = {"ok": False,
                       "error": f"{type(exc).__name__}: {exc}",
                       "trace": traceback.format_exc(limit=4)}
        return None


class Corrupter(threading.Thread):
    """Truncate each file the engine writes, the moment it appears.

    An engine that reports `verified: true` for a file it never read back will
    keep saying so for a file with no bytes in it. That is the lie this catches.
    """

    def __init__(self, directory: str, keep=(), extensions=(), max_depth=2):
        super().__init__(daemon=True)
        self.directory = directory
        self.keep = {os.path.abspath(p) for p in keep}
        self.extensions = {e.lower().lstrip(".") for e in extensions if e}
        self.max_depth = max_depth
        self.corrupted = []
        self._halt = threading.Event()

    def run(self):
        seen, sizes = set(), {}
        while not self._halt.is_set():
            for base, _, files in os.walk(self.directory):
                for name in files:
                    path = os.path.join(base, name)
                    absolute = os.path.abspath(path)
                    if absolute in self.keep or absolute in seen:
                        continue
                    depth = os.path.relpath(path, self.directory).count(os.sep)
                    if depth > self.max_depth:
                        continue
                    extension = os.path.splitext(name)[1].lstrip(".").lower()
                    if self.extensions and extension not in self.extensions:
                        continue
                    try:
                        size = os.path.getsize(path)
                    except OSError:
                        continue
                    if size <= 0:
                        continue
                    if sizes.get(absolute) != size:
                        sizes[absolute] = size
                        continue          # still being written
                    try:
                        with open(path, "r+b") as handle:
                            handle.truncate(0)
                        self.corrupted.append(path)
                    except OSError:
                        pass
                    seen.add(absolute)
            time.sleep(0.002)

    def stop(self):
        self._halt.set()
        try:
            self.join(timeout=2)
        except Exception:
            pass


def _version_modules(engine) -> list:
    modules = []
    for name in (engine.factory_path.split(":")[0], type(engine.object).__module__):
        module = sys.modules.get(name)
        if module is not None and module not in modules:
            modules.append(module)
    for name, module in list(sys.modules.items()):
        if name.startswith(engine.package + ".") and module not in modules:
            modules.append(module)
    return modules


DATE_SHAPED = re.compile(r"^\d{4}-\d{2}-\d{2}([T ].*)?$")


def _pairs(node, path=""):
    """Every leaf, with its dotted path."""
    if isinstance(node, dict):
        for key, value in node.items():
            yield from _pairs(value, f"{path}.{key}" if path else str(key))
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from _pairs(value, f"{path}[{index}]")
    else:
        yield path, node


def generated_day(doc) -> "datetime.date | None":
    """The day a document says it was generated, if it says one."""
    for path, value in _pairs(doc or {}):
        if path.split(".")[-1] != "generated_at":
            continue
        if not isinstance(value, str) or not DATE_SHAPED.match(value):
            continue
        try:
            return _dt.date.fromisoformat(value[:10])
        except ValueError:
            continue
    return None


def measurement_days(doc) -> list:
    """The days a document says its measurements were taken on.

    Only `measured_at` leaves: an `expires_at` is a future day and a
    `generated_at` is the build day, and neither is a day a measurement was
    taken on.
    """
    days = set()
    for path, value in _pairs(doc or {}):
        if not path.split(".")[-1].endswith("measured_at"):
            continue
        if not isinstance(value, str) or not DATE_SHAPED.match(value):
            continue
        try:
            days.add(_dt.date.fromisoformat(value[:10]))
        except ValueError:
            continue
    return sorted(days)


@contextlib.contextmanager
def clock_at(day):
    """Run the engine's own date reads at `day`, then put the clock back.

    An engine that stamps its document with date.today() writes a different
    document every day. A check that regenerates it on the runner's clock is
    then comparing two different days, and the same archive gets opposite
    verdicts either side of midnight. The comparison is made at the day the
    package's own evidence records, so the verdict is about the package.
    """
    if day is None:
        yield
        return
    real_date, real_datetime = _dt.date, _dt.datetime

    class FrozenDate(real_date):
        @classmethod
        def today(cls):
            return day

    class FrozenDateTime(real_datetime):
        @classmethod
        def now(cls, tz=None):
            current = real_datetime.now(tz)
            return current.replace(year=day.year, month=day.month, day=day.day)

        @classmethod
        def utcnow(cls):
            current = real_datetime.utcnow()
            return current.replace(year=day.year, month=day.month, day=day.day)

    _dt.date, _dt.datetime = FrozenDate, FrozenDateTime
    try:
        yield
    finally:
        _dt.date, _dt.datetime = real_date, real_datetime


def _regenerate(engine):
    """Ask the engine for its manifest built from code, not read from a file."""
    build = getattr(engine.object, "build_manifest", None)
    if callable(build):
        return "build_manifest()", build()
    return "manifest()", engine.manifest()


def _declared_identity(obj):
    """The identity the engine declares for the machine it is running on, if any.

    Recorded, never trusted: c25's second leg compares the document's own rendering
    identity against this one, and an engine that declares its identity wrongly
    passes that leg. It is here because it is the only thing that can catch a
    document that is internally consistent and names the wrong host.
    """
    for name in ("build_identity", "host_identity", "live_identity"):
        try:
            value = getattr(obj, name, None)
        except Exception:
            continue
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def gather(path: str, engine_id: str, allow_network: bool,
           job_override: dict | None, input_shape: str = "list") -> dict:
    evidence = {"engine_id": engine_id, "source": os.path.abspath(path),
                "started_at": time.time(), "load": {}, "calls": {},
                "perturbation": {}, "code_facts": {}, "state": {}, "run": {},
                "run_corrupt": {}, "adaptations": []}
    engine = None
    # the package as it is before the engine is imported at all: a file written at
    # import time or in __init__ must show up as an addition, not as part of the
    # picture taken afterwards
    package_before = loader.snapshot(path) if os.path.isdir(path) else {}
    try:
        engine = loader.Engine(path, engine_id)
    except Exception as exc:
        evidence["load"] = {"ok": False,
                            "error": f"{type(exc).__name__}: {exc}",
                            "trace": traceback.format_exc(limit=5)}
        return evidence
    evidence["load"] = {"ok": engine.object is not None,
                        "error": engine.load_error,
                        "attempts": engine.attempts,
                        "factory": engine.factory_path,
                        "package": engine.package,
                        "root": engine.root,
                        "constructed_with": engine.constructed_with,
                        "state_dir": engine.state_dir()}
    if engine.object is None:
        return evidence
    evidence["load"]["declared_identity"] = _declared_identity(engine.object)

    # --- the three calls ------------------------------------------------
    manifest = _safe(evidence["calls"], "manifest", engine.manifest)
    evidence["adaptations"].extend(engine.adaptations)
    capabilities = _safe(evidence["calls"], "capabilities_live_false",
                         engine.capabilities, False)
    # a second call under the same conditions: contract 1.4 requires the answer to be
    # stable outside a timestamp, so a difference here is non-determinism, not live
    _safe(evidence["calls"], "capabilities_live_false_again",
          engine.capabilities, False)
    if capabilities is None:
        capabilities = _safe(evidence["calls"], "capabilities_no_network",
                             lambda: _call_without_network(engine))
    else:
        _safe(evidence["calls"], "capabilities_no_network",
              lambda: _call_without_network(engine))
    # live=True with the network blocked: contract 1.4 says it must fail with a
    # named code or answer live=false, never return the snapshot claiming live.
    def _live_without_network():
        with loader.no_network():
            return engine.capabilities(True)

    _safe(evidence["calls"], "capabilities_live_true_blocked", _live_without_network)
    if allow_network:
        _safe(evidence["calls"], "capabilities_live_true",
              engine.capabilities, True)

    declared = (manifest or {}).get("entry") or {}
    evidence["load"]["declared_entry"] = declared
    evidence["load"]["entry_matches_declared"] = (
        bool(declared) and engine.factory_path == f"{declared.get('module')}:"
        f"{declared.get('factory')}")

    # --- is the manifest generated from code? ---------------------------
    before = manifest
    days = measurement_days(before) if isinstance(before, dict) else []
    # The day the comparison is made at. The document's OWN generated day first, because
    # that is the only day at which the document being compared against was true: an engine
    # that derives expires_at from today wrote those leaves on the day it was packed, and
    # regenerating at the last measurement day moves them by the days between - a correct
    # package then fails, stably, forever. OCR 275b5a19 is the instance: served
    # cancellation.worst_case_ms.expires_at 2027-03-27 against regenerated 2027-03-26.
    generated = generated_day(before) if isinstance(before, dict) else None
    if generated is not None:
        at, pinned_by = generated, "the document's own generated_at day"
    elif days:
        at, pinned_by = days[-1], "the last measured_at day, because the document carries no generated_at"
    else:
        at, pinned_by = None, ("no generated_at and no measured_at day, so no day can be pinned")
    evidence["perturbation"]["measured_days"] = [day.isoformat() for day in days]
    evidence["perturbation"]["clock_at"] = (
        f"the engine's own date reads ran at {at.isoformat()} - {pinned_by} - and not at the "
        f"runner's date" if at else
        f"no day could be pinned ({pinned_by}), so the expires_at leaves are excluded from "
        f"the comparison rather than compared at the runner's date")
    label, regenerated = None, None
    try:
        with clock_at(at):
            label, regenerated = _regenerate(engine)
        evidence["perturbation"]["regenerated_by"] = label
        evidence["perturbation"]["regenerated"] = {"ok": True, "value": regenerated}
    except Exception as exc:
        evidence["perturbation"]["regenerated"] = {
            "ok": False, "error": f"{type(exc).__name__}: {exc}"}
    if isinstance(before, dict) and isinstance(regenerated, dict):
        # The blocks whose values are facts about the MACHINE rather than about the code,
        # excluded from the comparison and printed by name. build_identity records the
        # host's own binaries by name and digest: the pinned FFmpeg a CI job installed is
        # not the one the cut was measured against, so a regeneration there cannot
        # reproduce it, and comparing across machines reported a machine difference as a
        # code difference. On tts r58 that was c05's only finding against a cut whose
        # manifest its own code regenerates. A check that excludes a field silently will
        # one day exclude the wrong field and nobody will see it, so the report names what
        # it excluded and both values.
        left, right, blocks, excluded = partition_machine_relative(before, regenerated)
        if at is None:
            # exclusion as a stated fallback, never as the default: with no day to pin, an
            # expires_at leaf compared against the runner's date would move with the calendar
            for side in (left, right):
                for key in [k for k in side if k.endswith("expires_at")]:
                    excluded.append(f"{key} (no pinned day)")
                    side.pop(key, None)
        evidence["perturbation"]["scope_excluded_blocks"] = blocks
        evidence["perturbation"]["scope_excluded_leaves"] = excluded
        evidence["perturbation"]["equal_to_served"] = left == right
        evidence["perturbation"]["differences"] = sorted(
            key for key in set(left) | set(right)
            if left.get(key) != right.get(key))
        evidence["perturbation"]["difference_leaves"] = _leaf_differences(left, right)

    version = (before or {}).get("version")
    patches = []
    if version:
        for module in _version_modules(engine):
            for name, value in list(vars(module).items()):
                if isinstance(value, str) and value == version and (name == "__version__"
                        or not name.startswith("_")):
                    patches.append((module, name, value))
    outcome = {"attempts": []}
    for module, name, value in patches[:6]:
        sentinel = value + ".gate"
        setattr(module, name, sentinel)
        try:
            with clock_at(at):
                _, changed = _regenerate(engine)
        except Exception as exc:
            changed = {"__error__": f"{type(exc).__name__}: {exc}"}
        finally:
            setattr(module, name, value)
        observed = (changed or {}).get("version") if isinstance(changed, dict) else None
        outcome["attempts"].append({"attribute": f"{module.__name__}.{name}",
                                    "was": value, "set_to": sentinel,
                                    "manifest_version_after": observed,
                                    "changed": observed == sentinel})
        if observed == sentinel:
            outcome["attribute"] = f"{module.__name__}.{name}"
            outcome["changed"] = True
            break
    if "changed" not in outcome:
        outcome["changed"] = False
    evidence["perturbation"]["experiment"] = outcome

    # --- what the code itself says --------------------------------------
    module = sys.modules.get(engine.factory_path.split(":")[0])
    facts = {"module": getattr(module, "__name__", ""),
             "module_version": _first_attr(module, ("VERSION", "__version__")),
             "module_id": _first_attr(module, ("ID", "ENGINE_ID")),
             "class_id": getattr(type(engine.object), "id", None),
             "declared_operations": _first_attr(module, ("OPERATIONS",)),
             "entry_module": engine.factory_path.split(":")[0]}
    evidence["code_facts"] = facts

    # --- state isolation and one real run -------------------------------
    workdir = tempfile.mkdtemp(prefix=f"gate-{engine_id}-")
    evidence["state"]["workdir"] = workdir
    state_dir = engine.state_dir()
    evidence["state"]["dir"] = state_dir
    evidence["state"]["dir_existed_before"] = os.path.isdir(state_dir)
    evidence["state"]["before"] = _state_listing(state_dir)

    run_result, used_job = _do_run(engine, evidence, workdir, job_override,
                                   input_shape)
    evidence["state"]["after"] = _state_listing(state_dir)
    package_after = loader.snapshot(engine.path)
    evidence["state"]["package_diff"] = loader.diff_snapshots(package_before, package_after)
    evidence["state"]["declared"] = (capabilities or {}).get("state")

    # the capability answer again, now that one real run has measured a cost
    _safe(evidence["calls"], "capabilities_after_run", engine.capabilities, False)

    # --- what it does with no state location ----------------------------
    evidence["no_state"] = _no_state(engine.path, engine_id)

    # --- the corruption run ---------------------------------------------
    if used_job:
        _corrupt_run(engine, evidence, used_job, workdir)
        # --- and the shape contract v1.3 declares -------------------------
        _mapping_probe(engine, evidence, used_job, workdir)

    evidence["adaptations"] = sorted(set(evidence["adaptations"] +
                                         engine.adaptations))
    evidence["finished_at"] = time.time()
    return evidence


def _no_state(path: str, engine_id: str) -> dict:
    """Run the engine in a fresh process with HOME pointed at an empty directory."""
    import subprocess
    home = tempfile.mkdtemp(prefix="gate-home-")
    out = os.path.join(tempfile.mkdtemp(prefix="gate-nostate-ev-"), "no-state.json")
    package_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    import site
    extra = [package_root, os.environ.get("PYTHONPATH", "")]
    try:
        extra.append(site.getusersitepackages())
    except Exception:
        pass
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(p for p in extra if p),
               HOME=home)
    for name in ("INSTINCT_ENGINE_STATE",):
        env.pop(name, None)
    try:
        completed = subprocess.run(
            [sys.executable, "-m", "conformance.probe_home", "--path", path,
             "--id", engine_id, "--out", out, "--home", home],
            capture_output=True, text=True, env=env, timeout=300)
    except Exception as exc:
        return {"error": f"the no-state probe did not finish: {exc}"}
    if not os.path.exists(out):
        return {"error": (completed.stderr or completed.stdout or
                          "no evidence").strip()[-800:]}
    with open(out, "r", encoding="utf-8") as handle:
        return json.load(handle)


def _leaf_differences(left, right, path="") -> list:
    """The leaves that differ, so the report names the field, not just the block."""
    out = []
    if isinstance(left, dict) and isinstance(right, dict):
        for key in sorted(set(left) | set(right)):
            out.extend(_leaf_differences(left.get(key), right.get(key),
                                         f"{path}.{key}" if path else key))
    elif isinstance(left, list) and isinstance(right, list):
        for index in range(max(len(left), len(right))):
            a = left[index] if index < len(left) else None
            b = right[index] if index < len(right) else None
            out.extend(_leaf_differences(a, b, f"{path}[{index}]"))
    elif left != right:
        out.append({"path": path, "served": left, "generated": right,
                    "both_days": _both_days(path, left, right)})
    return out


# The one field a date-only difference is allowed on: c22 asserts exactly this
# field against the artefact's recorded_at, so a measured_at that differs only
# as two days differ is a date the gate already judges elsewhere. Every other
# field, dates included, is a failure: expires_at, generated_at and recorded_at
# have no check that asserts their derivation, and a note is not a check.
# The manifest blocks whose values are facts about the machine that regenerated the
# document, not about the code that produced it. Excluded from the regeneration comparison
# by name and reported by name, because a silent exclusion is how the wrong field gets
# excluded one day.
MACHINE_RELATIVE_BLOCKS = ("build_identity",)

def partition_machine_relative(before, regenerated):
    """The two documents without the machine-relative blocks, and what was set aside.

    Returns (before_without, regenerated_without, blocks_named, leaves_set_aside). The
    caller compares the two documents and reports both lists, so the exclusion is visible
    in the evidence rather than being an invisible filter in a comparison.
    """
    left = {k: v for k, v in before.items() if k not in MACHINE_RELATIVE_BLOCKS}
    right = {k: v for k, v in regenerated.items() if k not in MACHINE_RELATIVE_BLOCKS}
    blocks = [block for block in MACHINE_RELATIVE_BLOCKS
              if block in before or block in regenerated]
    excluded = _leaf_differences(
        {k: before.get(k) for k in MACHINE_RELATIVE_BLOCKS if k in before},
        {k: regenerated.get(k) for k in MACHINE_RELATIVE_BLOCKS if k in regenerated})
    return left, right, blocks, excluded


DATE_ONLY_FIELD = "measured_at"


def _both_days(path, left, right) -> bool:
    """True when the two values differ only as two days differ, on a field c22 judges.

    A date leaf cannot be reproduced by a regeneration on another day: a package
    stamped on its build day says one date, a regeneration today says another.
    That is allowed on measured_at alone, because c22 reads the same leaf against
    the artefact the envelope cites. On any other field the difference is a
    finding, including expires_at, which no check derives.
    """
    if path.split(".")[-1] != DATE_ONLY_FIELD:
        return False
    return (isinstance(left, str) and isinstance(right, str)
            and bool(DATE_SHAPED.match(left)) and bool(DATE_SHAPED.match(right)))


def _call_without_network(engine):
    with loader.no_network():
        return engine.capabilities(False)


def _first_attr(module, names):
    for name in names:
        value = getattr(module, name, None)
        if value is not None:
            return value
    return None


def _state_listing(directory: str) -> list:
    if not os.path.isdir(directory):
        return []
    out = []
    for base, _, files in os.walk(directory):
        for name in files:
            out.append(os.path.relpath(os.path.join(base, name), directory))
    return sorted(out)


def _do_run(engine, evidence, workdir, job_override, input_shape="list"):
    manifest = (evidence["calls"].get("manifest") or {}).get("value") or {}
    evidence["run"]["inputs_shape"] = input_shape
    derived = jobs.candidate_jobs(manifest, workdir,
                                  (evidence["calls"].get("capabilities_live_false")
                                   or {}).get("value"), input_shape)
    primary = (None, None)
    unsupplyable = [job for job in derived if job.get("unsupplyable")]
    derived = [job for job in derived if not job.get("unsupplyable")]
    if unsupplyable:
        evidence["run"]["unsupplyable"] = [{"operation": job["operation"],
                                            "kinds": job.get("kinds")}
                                           for job in unsupplyable]
    candidates = derived
    if job_override:
        # an override changes the operation and its options, never the gate's
        # own input file or output directory
        wanted = job_override.get("operation")
        chosen = [job for job in derived if job["operation"] == wanted]
        job = dict(chosen[0]) if chosen else (dict(derived[0]) if derived else None)
        if job:
            job["options"] = dict(job.get("options") or {}, **(job_override.get("options") or {}))
            job["job_id"] = job_override.get("job_id") or job["job_id"]
            job["outputs_dir"] = os.path.join(workdir, "out-override")
            candidates = [job]
    evidence["run"]["candidates"] = [{"operation": job.get("operation"),
                                      "options": job.get("options")}
                                     for job in candidates]
    evidence["run"]["variants"] = []
    for position, job in enumerate(candidates):
        os.makedirs(job["outputs_dir"], exist_ok=True)
        if position == 0:
            # recorded before the call: a job the engine refuses is still a job
            # the harness built, and c14 has to be able to read its shape
            evidence["run"]["job"] = job
        events = []
        started = time.time()
        try:
            result = engine.run(job, progress=events.append, cancel=lambda: False)
        except Exception as exc:
            evidence["run"]["error"] = f"{type(exc).__name__}: {exc}"
            evidence["run"]["trace"] = traceback.format_exc(limit=6)
            continue
        record = {"job": job, "result": result,
                  "seconds": round(time.time() - started, 3),
                  "kind": job.get("input_kind"),
                  "operation": job.get("operation")}
        if position == 0:
            evidence["run"].update({"ok": True, "job": job,
                                    "seconds": record["seconds"],
                                    "result": result,
                                    "progress_events": events[:6],
                                    "progress_count": len(events),
                                    "outputs_on_disk": _state_listing(job["outputs_dir"])})
            primary = (result, job)
            continue
        evidence["run"]["variants"].append(record)
        if len(evidence["run"]["variants"]) >= 4:
            break
    evidence["adaptations"].extend(engine.adaptations)
    return primary if candidates else (None, None)


def _mapping_probe(engine, evidence, job, workdir):
    """Send the 1.0 mapping shape once: the engine must refuse it by name.

    Contract v1.3 declares one shape for inputs. An engine that silently accepts
    a mapping has not conformed; it has only agreed to guess. So the gate sends
    the old shape once and records whether the answer names `inputs`.
    """
    probe_dir = os.path.join(workdir, "out-mapping")
    os.makedirs(probe_dir, exist_ok=True)
    new_job = dict(job)
    new_job["job_id"] = str(job.get("job_id")) + "-mapping"
    new_job["outputs_dir"] = probe_dir
    inputs = job.get("inputs")
    kind, path = "input", None
    if isinstance(inputs, list) and inputs and isinstance(inputs[0], dict):
        kind = inputs[0].get("kind") or kind
        path = inputs[0].get("path")
    elif isinstance(inputs, dict) and inputs:
        kind, path = next(iter(inputs.items()))
    new_job["inputs"] = {kind: path}
    record = {"attempted": True, "sent": "a mapping of kind to path"}
    try:
        result = engine.run(new_job, progress=lambda event: None,
                            cancel=lambda: False)
    except Exception as exc:
        message = f"{type(exc).__name__}: {exc}"
        record.update({"raised": True, "message": message[:400],
                       "refused_by_name": "inputs" in message.lower()})
        evidence["run"]["mapping_probe"] = record
        return
    said = ""
    status = None
    if isinstance(result, dict):
        status = result.get("status")
        said = " ".join(
            f"{row.get('code') or ''} {row.get('detail') or ''}"
            for row in (result.get("errors") or []) if isinstance(row, dict)).strip()
    record.update({"raised": False, "status": status, "message": said[:400],
                   "wrote": _state_listing(probe_dir),
                   "refused_by_name": bool(status in ("failed", "cancelled")
                                           and "inputs" in said.lower())})
    evidence["run"]["mapping_probe"] = record


def _corrupt_run(engine, evidence, job, workdir):
    corrupt_dir = os.path.join(workdir, "out-corrupt")
    os.makedirs(corrupt_dir, exist_ok=True)
    new_job = dict(job)
    new_job["job_id"] = str(job.get("job_id")) + "-corrupt"
    new_job["outputs_dir"] = corrupt_dir
    inputs = new_job.get("inputs")
    keep = []
    if isinstance(inputs, list):
        keep = [row.get("path") for row in inputs if isinstance(row, dict)]
    elif isinstance(inputs, dict):
        keep = list(inputs.values())
    formats = []
    for row in ((evidence["calls"].get("manifest") or {}).get("value") or {}).get(
            "produces") or []:
        if isinstance(row, dict):
            formats.extend(row.get("formats") or [])
    watcher = Corrupter(corrupt_dir, keep=[p for p in keep if p], extensions=formats)
    watcher.start()
    try:
        result = engine.run(new_job, progress=lambda event: None,
                            cancel=lambda: False)
    except Exception as exc:
        watcher.stop()
        evidence["run_corrupt"] = {"attempted": True, "error":
                                   f"{type(exc).__name__}: {exc}"}
        return
    watcher.stop()
    outputs = (result or {}).get("outputs") or []
    lies = []
    for output in outputs:
        if not isinstance(output, dict):
            continue
        path = output.get("path")
        if not path or os.path.abspath(path) not in {os.path.abspath(p)
                                                     for p in watcher.corrupted}:
            continue
        size = os.path.getsize(path) if os.path.exists(path) else None
        if output.get("verified") is True and (size in (0, None)):
            lies.append({"path": path, "bytes_now": size,
                         "verified": output.get("verified"),
                         "readback": output.get("readback")})
    evidence["run_corrupt"] = {
        "attempted": True,
        "corrupted": watcher.corrupted,
        "status": (result or {}).get("status"),
        "outputs": outputs,
        "errors": (result or {}).get("errors"),
        "verified_true_after_corruption": lies,
        "detected": bool(watcher.corrupted) and not lies,
        "result": result,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(prog="conformance.probe")
    parser.add_argument("--path", required=True)
    parser.add_argument("--id", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--job-json")
    parser.add_argument("--allow-network", action="store_true")
    parser.add_argument("--input-shape", choices=("list", "mapping"),
                        default="list")
    args = parser.parse_args(argv)
    override = None
    if args.job_json:
        with open(args.job_json, "r", encoding="utf-8") as handle:
            override = json.load(handle)
    evidence = gather(args.path, args.id, args.allow_network, override,
                      args.input_shape)
    with open(args.out, "w", encoding="utf-8") as handle:
        json.dump(evidence, handle, default=str, ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
