"""Running the gate: one probe per engine, then the eleven checks."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile

from . import checks, spec
from .model import ABSENT, ERROR, FAIL, EngineReport, Report
from .report import text


def probe(path: str, engine_id: str, job_json: str | None, allow_network: bool,
          timeout: int = 600, input_shape: str = "list") -> dict:
    out = os.path.join(tempfile.mkdtemp(prefix="gate-evidence-"), "evidence.json")
    package_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = dict(os.environ, PYTHONPATH=package_root + os.pathsep + os.environ.get(
        "PYTHONPATH", ""))
    command = [sys.executable, "-m", "conformance.probe", "--path", path,
               "--id", engine_id, "--out", out]
    if job_json:
        command += ["--job-json", job_json]
    if allow_network:
        command.append("--allow-network")
    if input_shape and input_shape != "list":
        command += ["--input-shape", input_shape]
    completed = subprocess.run(command, capture_output=True, text=True, env=env,
                               timeout=timeout)
    if not os.path.exists(out):
        return {"engine_id": engine_id, "source": path,
                "load": {"ok": False,
                         "error": (completed.stderr or completed.stdout or
                                   "the probe produced no evidence").strip()[-1500:]},
                "calls": {}, "run": {}, "state": {}, "perturbation": {},
                "code_facts": {}, "run_corrupt": {}}
    with open(out, "r", encoding="utf-8") as handle:
        evidence = json.load(handle)
    if completed.returncode != 0:
        evidence.setdefault("probe_stderr", completed.stderr[-1500:])
    return evidence


def allowed_basis_set(extra=None) -> tuple:
    """The contract's basis values plus whatever a caller adds.

    Additive on purpose: a flag must never be able to narrow the set and turn a
    conformant engine into a failing one just because the caller was specific.
    """
    values = list(spec.BASIS_ALLOWED)
    for value in extra or []:
        if value not in values:
            values.append(value)
    return tuple(values)


def shared_requests(manifests: dict) -> list:
    """Where two engines in this run declare the same work."""
    shared = []
    ids = sorted(manifests)
    for i, left in enumerate(ids):
        for right in ids[i + 1:]:
            a, b = manifests[left] or {}, manifests[right] or {}
            ops_a = {op.get("id") for op in a.get("operations") or [] if isinstance(op, dict)}
            ops_b = {op.get("id") for op in b.get("operations") or [] if isinstance(op, dict)}
            for operation in sorted(ops_a & ops_b):
                shared.append(f"{left} and {right} both declare operation {operation!r}")
            kinds_a = {row.get("kind") for row in a.get("accepts") or [] if isinstance(row, dict)}
            kinds_b = {row.get("kind") for row in b.get("accepts") or [] if isinstance(row, dict)}
            for kind in sorted(kinds_a & kinds_b):
                shared.append(f"{left} and {right} both accept {kind!r}")
    return shared


def declared_surfaces(manifests: dict) -> list:
    """What each engine in the run takes and produces, as one readable line.

    This is the evidence behind the c11 fleet note: the three engines' surfaces
    are disjoint by design, so no request can reach two of them.
    """
    lines = []
    for name in sorted(manifests):
        doc = manifests[name] or {}
        accepts = [row.get("kind") for row in doc.get("accepts") or []
                   if isinstance(row, dict) and row.get("kind")]
        produces = [row.get("kind") for row in doc.get("produces") or []
                    if isinstance(row, dict) and row.get("kind")]
        lines.append(f"{name} takes {'/'.join(accepts) or 'nothing declared'} and "
                     f"produces {'/'.join(produces) or 'nothing declared'}")
    return lines


def routing_pair(path: str | None = None) -> dict:
    if path is None:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "fixtures", "routing", "pair.json")
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def run_gate(engines: list, absent: list | None = None, allow_network: bool = False,
             router_mode: str = "correct", routing_pair_path: str | None = None,
             job_overrides: dict | None = None, evidence: dict | None = None,
             probe_timeout: int = 600, allowed_basis: list | None = None,
             input_shape: str = "list") -> Report:
    """`engines` is a list of {id, path}. `evidence` skips the probing when the
    caller already has it (the self-test does)."""
    report = Report(gate_version=spec.GATE_VERSION)
    evidence = dict(evidence or {})
    job_overrides = job_overrides or {}
    for engine in engines:
        if engine["id"] not in evidence:
            evidence[engine["id"]] = probe(engine["path"], engine["id"],
                                           job_overrides.get(engine["id"]),
                                           allow_network, probe_timeout,
                                           input_shape)
    manifests = {name: ((ev.get("calls", {}).get("manifest") or {}).get("value") or {})
                 for name, ev in evidence.items()}
    fleet_versions = {name: (doc or {}).get("contract_version")
                      for name, doc in manifests.items()}
    context = {"fleet_versions": fleet_versions,
               "allowed_basis": allowed_basis_set(allowed_basis),
               "router_mode": router_mode,
               "routing_pair": routing_pair(routing_pair_path),
               "fleet_shared_requests": shared_requests(manifests),
               "fleet_surfaces": declared_surfaces(manifests)}
    for engine in engines:
        ev = evidence[engine["id"]]
        entry = EngineReport(id=engine["id"],
                             status="pass" if ev.get("load", {}).get("ok") else ERROR,
                             source=engine["path"],
                             version=(manifests.get(engine["id"]) or {}).get("version", ""))
        for check_id, title, function in checks.ALL:
            check = checks.Check(check_id, title)
            try:
                function(ev, context, check)
            except Exception as exc:  # a check that crashes is a gate error
                import traceback
                frame = traceback.extract_tb(exc.__traceback__)[-1]
                check.status = ERROR
                check.note(f"the check itself raised {type(exc).__name__}: {exc} "
                           f"(at {frame.filename.split('/')[-1]}:{frame.lineno} in "
                           f"{frame.name})")
            entry.checks.append(check)
        if any(c.status == FAIL for c in entry.checks):
            entry.status = FAIL
        elif any(c.status == ERROR for c in entry.checks):
            entry.status = ERROR
        report.engines.append(entry)
    for item in absent or []:
        report.absent.append({"id": item["id"], "reason": item["reason"]})
    return report


def main_run(args) -> int:
    engines = []
    for spec_text in args.engine:
        path, _, engine_id = spec_text.partition(":")
        engines.append({"id": engine_id or os.path.basename(path.rstrip("/")),
                        "path": path})
    absent = []
    for text_value in args.absent or []:
        name, _, reason = text_value.partition("=")
        absent.append({"id": name, "reason": reason or "not supplied"})
    jobs = {}
    for text_value in args.job or []:
        name, _, path = text_value.partition("=")
        jobs[name] = path
    report = run_gate(engines, absent, args.allow_network, args.router_mode,
                      args.routing_pair, jobs, probe_timeout=args.probe_timeout,
                      allowed_basis=args.allow_basis,
                      input_shape=getattr(args, "input_shape", "list"))
    print(text(report), end="")
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as handle:
            json.dump(report.to_dict(), handle, indent=1, ensure_ascii=False)
    if args.md_out:
        from .report import markdown
        with open(args.md_out, "w", encoding="utf-8") as handle:
            handle.write(markdown(report))
    data = report.to_dict()
    return 0 if data["summary"]["verdict"] == "pass" else 1
