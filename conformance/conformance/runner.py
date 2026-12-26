"""Running the gate: one probe per engine, then the eleven checks."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile

from . import checks, contract as contract_mod, spec
from .model import SKIP, ABSENT, ERROR, FAIL, EngineReport, Report
from .report import text


def probe(path: str, engine_id: str, job_json: str | None, allow_network: bool,
          timeout: int = 600, input_shape: str = "list") -> dict:
    out = os.path.join(tempfile.mkdtemp(prefix="gate-evidence-"), "evidence.json")
    package_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = dict(os.environ, PYTHONPATH=package_root + os.pathsep + os.environ.get(
        "PYTHONPATH", ""),
        # the package is read, never written to: no bytecode appears inside it because
        # the gate imported it, so bytecode found there is the package's own
        PYTHONDONTWRITEBYTECODE="1")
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
             input_shape: str = "list", contract_versions: list | None = None,
             layer: str = "", layer_root: str = "",
             implemented_version: str = "") -> Report:
    """`engines` is a list of {id, path}. `evidence` skips the probing when the
    caller already has it (the self-test does)."""
    report = Report(gate_version=spec.GATE_VERSION)
    evidence = dict(evidence or {})
    job_overrides = job_overrides or {}
    # the environment names the same things as the flags, for a caller that cannot
    # pass them (a test harness that calls run_gate directly); the guard is identical
    layer = layer or os.environ.get("CONFORMANCE_LAYER", "")
    layer_root = layer_root or os.environ.get("CONFORMANCE_LAYER_ROOT", "")
    implemented_version = (implemented_version
                           or os.environ.get("CONFORMANCE_IMPLEMENTED_VERSION", ""))
    channel = "--contract-versions"
    if not contract_versions:
        from_env = os.environ.get("CONFORMANCE_CONTRACT_VERSIONS", "")
        if from_env:
            contract_versions = from_env
            channel = "CONFORMANCE_CONTRACT_VERSIONS"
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
    resolved = contract_mod.resolve(contract_versions, layer=layer or "",
                                    layer_root=layer_root or "",
                                    implemented=implemented_version or "",
                                    channel=channel)
    behind = contract_mod.behind_the_gate(resolved) if resolved.get("available") else ""
    if behind:
        resolved = dict(resolved, available=False, source=behind)
    if not resolved.get("available"):
        # no set, no judgement: the gate cannot judge without being told, and a
        # silent fallback would be green on a machine without the layer
        report = Report(gate_version=spec.GATE_VERSION)
        report.contract = dict(resolved,
                           older_than_the_gate=contract_mod.older_than_the_gate(resolved))
        report.gate_error = resolved["source"]
        for engine in engines:
            entry = EngineReport(id=engine["id"], status=ERROR, source=engine["path"])
            entry.checks.append(checks.Check("c00_contract_set", "the contract set is known"))
            entry.checks[0].status = ERROR
            entry.checks[0].note(resolved["source"])
            report.engines.append(entry)
        for item in absent or []:
            report.absent.append({"id": item["id"], "reason": item["reason"]})
        return report
    implemented = resolved.get("implemented")
    context_contract = dict(resolved,
                            implemented_text=(f"{implemented[0]}.{implemented[1]}"
                                              if implemented else ""))
    report.contract = dict(resolved,
                           older_than_the_gate=contract_mod.older_than_the_gate(resolved))
    run_versions = {name: (ev.get("run") or {}).get("result", {}).get("contract_version")
                    for name, ev in evidence.items()
                    if isinstance((ev.get("run") or {}).get("result"), dict)}
    context = {"contract": context_contract, "fleet_versions": fleet_versions,
               "fleet_manifests": manifests,
               "run_versions": {k: v for k, v in run_versions.items() if v},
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
            check = checks.Check(check_id, title,
                                 advisory=check_id in checks.ADVISORY)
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
        absent_module = checks.missing_module(ev)
        if absent_module:
            # the package never loaded: every other check would be judging a document
            # that does not exist, and a missing dependency is not a defect in the bytes
            entry.status = "unjudged"
            for check in entry.checks:
                if check.id == "c01_calls_exist":
                    continue
                check.status = SKIP
                check.findings = []
                check.suppressed = 0
                check.note(f"not judged: the package could not be imported (No module "
                           f"named '{absent_module}')")
        elif any(c.status == FAIL and not c.advisory for c in entry.checks):
            entry.status = FAIL
        elif any(c.status == ERROR for c in entry.checks):
            entry.status = ERROR
        report.engines.append(entry)
    for item in absent or []:
        report.absent.append({"id": item["id"], "reason": item["reason"]})
    if not report.engines and not report.absent and not report.gate_error:
        report.gate_error = ("no engine was given and no engine was recorded absent: a "
                             "run that judged nothing is not a pass")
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
                      input_shape=getattr(args, "input_shape", "list"),
                      contract_versions=args.contract_versions,
                      implemented_version=getattr(args, "implemented_version", ""),
                      layer=getattr(args, "layer", ""),
                      layer_root=getattr(args, "layer_root", ""))
    print(text(report), end="")
    from .report import package_roots, record
    roots = package_roots(report.to_dict())
    if roots:
        print("package roots, printed here and not written into the record: "
              + ", ".join(roots))
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as handle:
            json.dump(record(report), handle, indent=1, ensure_ascii=False)
    if args.md_out:
        from .report import markdown
        with open(args.md_out, "w", encoding="utf-8") as handle:
            handle.write(markdown(report))
    data = report.to_dict()
    if data.get("gate_error"):
        return 2
    return 0 if data["summary"]["verdict"] == "pass" else 1
