"""Prove the gate works: the reference passes, every broken variant fails the
check it was built to fail, and nothing else fails with it."""
from __future__ import annotations

import json
import os
import shutil
import tempfile

from . import report as render, runner, spec
from .fixtures import build as fixtures
from .model import FAIL


def _nested_shape(destination: str, name: str, mutation: dict) -> None:
    """A conformant copy carrying one named behaviour."""
    import json
    import shutil
    target = os.path.join(destination, name)
    if os.path.exists(target):
        shutil.rmtree(target)
    shutil.copytree(fixtures.REFERENCE, target,
                    ignore=shutil.ignore_patterns("__pycache__", ".cache",
                                                  "mutation.json"))
    with open(os.path.join(target, "mutation.json"), "w", encoding="utf-8") as handle:
        json.dump(mutation, handle, indent=1)


def _run(engine, router_mode, allow_basis=None, input_shape="list",
         contract_versions=None, implemented_version=""):
    return runner.run_gate([{"id": engine["id"], "path": engine["path"]}],
                           absent=[], allow_network=False,
                           router_mode=router_mode, probe_timeout=300,
                           allowed_basis=allow_basis, input_shape=input_shape,
                           contract_versions=contract_versions
                           or list(spec.SUPPORTED_CONTRACT_VERSIONS),
                           implemented_version=implemented_version)


def _from_dict(data):
    """A Report rebuilt from its own dict, so the renderer is what is under test."""
    from .model import Check, EngineReport, Report
    out = Report(gate_version=data["gate_version"])
    out.generated_at = data["generated_at"]
    out.absent = data["absent"]
    for engine in data["engines"]:
        entry = EngineReport(id=engine["id"], status=engine["status"],
                             source=engine["source"], version=engine["version"])
        for check in engine["checks"]:
            built = Check(check["id"], check["title"])
            built.status = check["status"]
            built.applicable = check.get("applicable", True)
            built.suppressed = check.get("suppressed_findings", 0)
            built.notes = list(check["notes"])
            from .model import Finding
            built.findings = [Finding(**{k: f[k] for k in ("engine", "field",
                                                           "expected", "found",
                                                           "path", "check")})
                              for f in check["findings"]]
            entry.checks.append(built)
        out.engines.append(entry)
    return out


def _statuses(report):
    return {check.id: check.status for check in report.engines[0].checks}


def verdict_of(report):
    return report.to_dict()["summary"]["verdict"]


def _set_cases(destination, ok_all):
    import sys
    print("")
    print("the contract set and the layer:")
    cases = []
    ref = [{"id": "reference", "path": fixtures.REFERENCE}]

    report = runner.run_gate([], absent=[], allow_network=False, probe_timeout=60,
                             contract_versions=list(spec.SUPPORTED_CONTRACT_VERSIONS))
    cases.append(("no-engine-no-layer-is-not-a-pass",
                  verdict_of(report) != "pass" and bool(report.gate_error),
                  f"verdict {verdict_of(report)}, gate_error "
                  f"{report.gate_error!r}"))

    report = runner.run_gate([], absent=[], allow_network=False, probe_timeout=60,
                             contract_versions="1.3,nonsense")
    cases.append(("unreadable-contract-versions-is-refused",
                  verdict_of(report) != "pass"
                  and "not a dotted two-integer version" in (report.gate_error or ""),
                  f"verdict {verdict_of(report)}, gate_error "
                  f"{report.gate_error!r}"))

    decoy = os.path.join(destination, "decoy-layer")
    os.makedirs(decoy, exist_ok=True)
    with open(os.path.join(decoy, "link.py"), "w", encoding="utf-8") as handle:
        handle.write("SUPPORTED = ['1.3']\n")
    sys.path.insert(0, decoy)
    sys.modules.pop("link", None)
    try:
        report = runner.run_gate(ref, absent=[], allow_network=False,
                                 probe_timeout=300)
    finally:
        sys.path.remove(decoy)
        sys.modules.pop("link", None)
    cases.append(("a-stray-module-called-link-is-never-consulted",
                  verdict_of(report) != "pass" and bool(report.gate_error)
                  and "no --layer was named" in (report.gate_error or ""),
                  f"verdict {verdict_of(report)}, gate_error "
                  f"{(report.gate_error or '')[:110]!r}"))

    sys.path.insert(0, decoy)
    try:
        report = runner.run_gate(ref, absent=[], allow_network=False,
                                 probe_timeout=300, layer="link")
    finally:
        sys.path.remove(decoy)
        sys.modules.pop("link", None)
    cases.append(("a-named-module-that-is-not-the-layer-is-refused",
                  verdict_of(report) != "pass" and bool(report.gate_error)
                  and "is not the integration layer" in (report.gate_error or ""),
                  f"verdict {verdict_of(report)}, gate_error "
                  f"{(report.gate_error or '')[:110]!r}"))

    ahead = os.path.join(destination, "ahead-layer")
    os.makedirs(ahead, exist_ok=True)
    with open(os.path.join(ahead, "link.py"), "w", encoding="utf-8") as handle:
        handle.write("supported_contract_versions = ['1.4', '1.5']\n"
                     "implemented_contract_version = '1.5'\n"
                     "def below_implemented_contract(*a, **k):\n    return []\n")
    sys.path.insert(0, ahead)
    try:
        report = runner.run_gate(ref, absent=[], allow_network=False,
                                 probe_timeout=300, layer="link")
    finally:
        sys.path.remove(ahead)
        sys.modules.pop("link", None)
    cases.append(("a-runtime-ahead-of-the-gate-is-a-gate-error",
                  verdict_of(report) != "pass" and bool(report.gate_error)
                  and "ahead of the gate" in (report.gate_error or ""),
                  f"verdict {verdict_of(report)}, gate_error "
                  f"{(report.gate_error or '')[:110]!r}"))

    # a layer shaped like the real one: a package, relative imports, so it can only
    # be imported as a package. This is the case the runner found missing.
    repo = os.path.join(destination, "layer-repo")
    package = os.path.join(repo, "engine_link")
    os.makedirs(package, exist_ok=True)
    with open(os.path.join(package, "__init__.py"), "w", encoding="utf-8") as handle:
        handle.write("from . import link  # noqa: F401\n")
    with open(os.path.join(package, "versions.py"), "w", encoding="utf-8") as handle:
        handle.write("SUPPORTED = ('1.3',)\nIMPLEMENTED = '1.3'\n")
    with open(os.path.join(package, "link.py"), "w", encoding="utf-8") as handle:
        handle.write("from .versions import IMPLEMENTED, SUPPORTED\n\n"
                     "supported_contract_versions = list(SUPPORTED)\n"
                     "implemented_contract_version = IMPLEMENTED\n\n\n"
                     "def below_implemented_contract(handles=None):\n"
                     "    return []\n")
    report = runner.run_gate(ref, absent=[], allow_network=False, probe_timeout=300,
                             layer="engine_link.link", layer_root=repo)
    source = (report.to_dict().get("contract") or {}).get("source", "")
    cases.append(("a-package-layer-with-relative-imports-is-consulted",
                  verdict_of(report) == "pass"
                  and "asked the integration layer" in source,
                  f"verdict {verdict_of(report)}, source {source!r}"))

    # the shape engine-link 1.3.10 has today: the numbers are the uppercase constants
    # in its contract module and properties on EngineLink, not module attributes of
    # link. The gate does not read that surface; it says which names it looked for.
    constants = os.path.join(destination, "constants-repo")
    cpackage = os.path.join(constants, "layer_consts")
    os.makedirs(cpackage, exist_ok=True)
    with open(os.path.join(cpackage, "__init__.py"), "w", encoding="utf-8") as handle:
        handle.write("")
    with open(os.path.join(cpackage, "contract.py"), "w", encoding="utf-8") as handle:
        handle.write('SUPPORTED_CONTRACT_VERSIONS = ("1.3",)\n'
                     'IMPLEMENTED_CONTRACT_VERSION = "1.3"\n')
    with open(os.path.join(cpackage, "link.py"), "w", encoding="utf-8") as handle:
        handle.write("from . import contract\n")
    report = runner.run_gate(ref, absent=[], allow_network=False, probe_timeout=300,
                             layer="layer_consts.link", layer_root=constants)
    error = report.gate_error or ""
    cases.append(("a-layer-without-the-lowercase-pair-is-refused-by-name",
                  verdict_of(report) != "pass"
                  and "missing supported_contract_versions, "
                      "implemented_contract_version" in error
                  and "does carry contract" in error,
                  f"gate_error {error[:150]!r}"))

    report = runner.run_gate(ref, absent=[], allow_network=False, probe_timeout=300,
                             layer=package)
    source = (report.to_dict().get("contract") or {}).get("source", "")
    cases.append(("a-package-directory-names-the-same-layer",
                  verdict_of(report) == "pass"
                  and "asked the integration layer" in source,
                  f"verdict {verdict_of(report)}, source {source!r}"))

    with open(os.path.join(package, "single.py"), "w", encoding="utf-8") as handle:
        handle.write("supported_contract_versions = ['1.3']\n")
    report = runner.run_gate(ref, absent=[], allow_network=False, probe_timeout=300,
                             layer=os.path.join(package, "single.py"))
    cases.append(("a-single-file-layer-is-refused-by-name",
                  verdict_of(report) != "pass"
                  and "has to be imported as a package" in (report.gate_error or ""),
                  f"verdict {verdict_of(report)}, gate_error "
                  f"{(report.gate_error or '')[:110]!r}"))

    old = os.path.join(destination, "c02b-old-contract-version")
    report = runner.run_gate([{"id": "old", "path": old}], absent=[],
                             allow_network=False, probe_timeout=300,
                             contract_versions=["1.0", "1.3"],
                             implemented_version="1.3")
    named = [f.field for check in report.engines[0].checks
             for f in check.findings if check.id == "c02_required_fields"]
    below = [f.expected for check in report.engines[0].checks
             for f in check.findings if f.field == "contract_version"
             and "not one below it" in (f.expected or "")]
    cases.append(("below-the-implemented-contract-fails-c02",
                  verdict_of(report) == "fail" and bool(below),
                  f"verdict {verdict_of(report)}, c02 named {named}, "
                  f"below-implemented findings {len(below)}"))

    # 2: the implemented version is stated, never the order of a flag
    report = runner.run_gate(ref, absent=[], allow_network=False, probe_timeout=300,
                             contract_versions="1.3,1.2")
    cases.append(("two-versions-with-no-implemented-version-is-refused",
                  verdict_of(report) != "pass"
                  and "not the order of a list" in (report.gate_error or ""),
                  f"verdict {verdict_of(report)}, gate_error "
                  f"{(report.gate_error or '')[:110]!r}"))

    # the last element is 1.2, so a gate that read the order would call the runtime
    # behind itself and refuse; the stated 1.3 is what must be used
    report = runner.run_gate(ref, absent=[], allow_network=False, probe_timeout=300,
                             contract_versions="1.3,1.2", implemented_version="1.3")
    contract = report.to_dict().get("contract") or {}
    cases.append(("a-stated-implemented-version-is-used",
                  verdict_of(report) == "pass"
                  and tuple(contract.get("implemented") or ()) == (1, 3),
                  f"verdict {verdict_of(report)}, implemented "
                  f"{contract.get('implemented')!r}"))

    report = runner.run_gate(ref, absent=[], allow_network=False, probe_timeout=300,
                             contract_versions="1.3", implemented_version="1.2")
    cases.append(("an-implemented-version-outside-the-set-is-refused",
                  verdict_of(report) != "pass"
                  and "is not one of the versions" in (report.gate_error or ""),
                  f"verdict {verdict_of(report)}, gate_error "
                  f"{(report.gate_error or '')[:110]!r}"))

    # 4: the mirror of the ahead case
    behind = os.path.join(destination, "behind-layer")
    os.makedirs(behind, exist_ok=True)
    with open(os.path.join(behind, "link.py"), "w", encoding="utf-8") as handle:
        handle.write("supported_contract_versions = ['1.2', '1.3']\n"
                     "implemented_contract_version = '1.2'\n")
    sys.path.insert(0, behind)
    try:
        report = runner.run_gate(ref, absent=[], allow_network=False,
                                 probe_timeout=300, layer="link")
    finally:
        sys.path.remove(behind)
        sys.modules.pop("link", None)
    cases.append(("a-runtime-behind-the-gate-is-a-gate-error",
                  verdict_of(report) != "pass" and bool(report.gate_error)
                  and "behind the gate" in (report.gate_error or ""),
                  f"verdict {verdict_of(report)}, gate_error "
                  f"{(report.gate_error or '')[:110]!r}"))

    # 3: what the run was told, who told it, and what it refused, in every report
    report = runner.run_gate(ref, absent=[], allow_network=False, probe_timeout=300,
                             contract_versions="1.0")
    text_out = render.text(report)
    cases.append(("an-older-set-is-a-gate-error-that-says-so",
                  verdict_of(report) != "pass"
                  and "behind the gate" in (report.gate_error or "")
                  and "contract set:" in text_out,
                  f"verdict {verdict_of(report)}, gate_error "
                  f"{(report.gate_error or '')[:100]!r}"))

    # 1: the run result's version is compared, on the field, per engine
    lie = os.path.join(destination, "c02c-run-result-version")
    report = runner.run_gate([{"id": "lie", "path": lie}], absent=[],
                             allow_network=False, probe_timeout=300,
                             contract_versions=["1.3"])
    named = [f.field for check in report.engines[0].checks
             for f in check.findings if check.id == "c02_required_fields"]
    cases.append(("a-run-result-version-differing-from-the-manifest-fails-c02",
                  verdict_of(report) == "fail"
                  and any("run.contract_version" in (f or "") for f in named),
                  f"verdict {verdict_of(report)}, c02 named {named}"))

    # the four review fixes of 1.3.6
    os.environ["CONFORMANCE_CONTRACT_VERSIONS"] = "1.3"
    try:
        report = runner.run_gate(ref, absent=[], allow_network=False,
                                 probe_timeout=300)
    finally:
        os.environ.pop("CONFORMANCE_CONTRACT_VERSIONS", None)
    source = (report.to_dict().get("contract") or {}).get("source", "")
    cases.append(("an-environment-set-names-the-environment",
                  verdict_of(report) == "pass"
                  and "told by CONFORMANCE_CONTRACT_VERSIONS" in source,
                  f"source {source[:100]!r}"))

    report = runner.run_gate(ref, absent=[], allow_network=False, probe_timeout=300,
                             layer="engine_link.link", layer_root=repo,
                             implemented_version="1.2")
    cases.append(("a-stated-implemented-version-that-disagrees-with-the-layer-is-refused",
                  verdict_of(report) != "pass"
                  and "cannot both be right" in (report.gate_error or ""),
                  f"verdict {verdict_of(report)}, gate_error "
                  f"{(report.gate_error or '')[:100]!r}"))

    report = runner.run_gate(ref, absent=[], allow_network=False, probe_timeout=300,
                             layer="engine_link.link", layer_root=repo,
                             implemented_version="nonsense")
    cases.append(("an-unreadable-implemented-version-with-a-layer-is-refused",
                  verdict_of(report) != "pass"
                  and "not a dotted two-integer version" in (report.gate_error or ""),
                  f"verdict {verdict_of(report)}, gate_error "
                  f"{(report.gate_error or '')[:100]!r}"))

    report = runner.run_gate(ref, absent=[], allow_network=False, probe_timeout=300,
                             layer="engine_link.link", layer_root=repo)
    source = (report.to_dict().get("contract") or {}).get("source", "")
    cases.append(("the-layer-line-names-its-file",
                  "link.py" in source,
                  f"source {source[:120]!r}"))

    for name, ok, detail in cases:
        print(f"  {name:<52}{'yes' if ok else 'NO'}   {detail}")
        ok_all = ok_all and ok
    return ok_all


def main(args) -> int:
    destination = args.keep or tempfile.mkdtemp(prefix="gate-fixtures-")
    cases = [fixtures.reference()] + fixtures.build(destination)
    _nested_shape(destination, "schema-inside-decision",
                  {"name": "schema-inside-decision", "check": None,
                   "behaviour": "schema_inside_decision",
                   "note": "the nested decision document carries its own schema"})
    _nested_shape(destination, "decision-only",
                  {"name": "decision-only", "check": None,
                   "behaviour": "decision_only",
                   "note": "produces a decision, not a file"})
    _nested_shape(destination, "populated-codecs",
                  {"name": "populated-codecs", "check": None,
                   "behaviour": "populated_codecs",
                   "note": "populated codecs and scalar envelope members"})
    _nested_shape(destination, "scalar-envelope",
                  {"name": "scalar-envelope", "check": None,
                   "behaviour": "scalar_envelope",
                   "note": "an envelope whose members are scalars"})
    _nested_shape(destination, "probe-operation",
                  {"name": "probe-operation", "check": None,
                   "behaviour": "probe_and_convert",
                   "note": "a probe operation that correctly writes nothing"})
    _nested_shape(destination, "windows-state-path",
                  {"name": "windows-state-path", "check": None,
                   "behaviour": "windows_state_path",
                   "note": "Windows-style state paths on a Linux run"})
    _nested_shape(destination, "image-only",
                  {"name": "image-only", "check": None,
                   "behaviour": "image_engine",
                   "note": "an engine that reads images and nothing else"})
    cases.append(dict(fixtures.ROUTER_MUTATION, path=fixtures.REFERENCE,
                      id=fixtures.ROUTER_MUTATION["name"]))
    # the second half of check 14: the gate's own harness regresses to the 1.0
    # mapping shape, and the check has to see that, not only a lenient engine
    cases.append({"id": "c14b-harness-sends-mapping",
                  "path": os.path.join(destination, "c14-job-inputs-mapping"),
                  "check": "c14_job_inputs", "input_shape": "mapping",
                  "note": "the harness builds a mapping instead of the declared list: "
                          "the check must see the shape the gate itself sent"})
    cases.append({"id": "reference-schema-inside-decision",
                  "path": os.path.join(destination, "schema-inside-decision"),
                  "check": None,
                  "note": "the nested decision carries its own schema, with no "
                          "wrapper: it must validate and pass"})
    cases.append({"id": "reference-image-only-engine",
                  "path": os.path.join(destination, "image-only"),
                  "check": None,
                  "note": "an engine that reads images and nothing else: the "
                          "harness must supply a real PNG and the corruption test "
                          "must be exercised"})
    cases.append({"id": "reference-windows-state-path",
                  "path": os.path.join(destination, "windows-state-path"),
                  "check": None,
                  "note": "declared state.files in Windows style, run on Linux: the "
                          "path comparison must not fail a correct engine"})
    cases.append({"id": "reference-probe-operation",
                  "path": os.path.join(destination, "probe-operation"),
                  "check": None,
                  "note": "one operation that produces and one that declares no "
                          "produces: the second must not be failed for writing "
                          "nothing"})
    cases.append({"id": "reference-decision-only",
                  "path": os.path.join(destination, "decision-only"),
                  "check": None,
                  "note": "an operation whose produces is a decision, not a file: no "
                          "file output is required and the document is the delivery"})
    cases.append({"id": "reference-populated-codecs",
                  "path": os.path.join(destination, "populated-codecs"),
                  "check": None,
                  "note": "a cost row whose codecs is populated (one codec name, two "
                          "nulls) and whose envelope members are scalars"})
    cases.append({"id": "reference-envelope-scalars",
                  "path": os.path.join(destination, "scalar-envelope"),
                  "check": None,
                  "note": "a cost envelope whose members are string unit, string "
                          "basis, sentence sample, null derived_from and a dict range"})
    # the flag must add to the contract's set, never narrow it: a conformant
    # engine run with an explicit flag must still pass everything
    _nested_shape(destination, "unmeasured-cost",
                  {"name": "unmeasured-cost", "check": None,
                   "behaviour": "unmeasured_cost",
                   "note": "a cost the engine has not measured, and says so"})
    cases.append({"id": "reference-unmeasured-cost",
                  "path": os.path.join(destination, "unmeasured-cost"),
                  "check": None,
                  "note": "a cost envelope that says it is not measured, with one "
                          "sample behind it: c15 must pass it, because lacking data "
                          "is not the defect"})
    _nested_shape(destination, "two-kinds",
                  {"name": "two-kinds", "check": None, "behaviour": "two_kinds",
                   "note": "text and structured from one content: two kinds, two "
                           "slots, both primaries"})
    _nested_shape(destination, "two-languages",
                  {"name": "two-languages", "check": None, "behaviour": "two_languages",
                   "note": "audio in two languages: one kind, two slots, and language "
                           "is what tells them apart"})
    _nested_shape(destination, "primary-and-alternate",
                  {"name": "primary-and-alternate", "check": None,
                   "behaviour": "primary_and_alternate",
                   "note": "one file primary and a second format beside it: the case "
                           "the rule must not be a rule against"})
    _nested_shape(destination, "two-alternates",
                  {"name": "two-alternates", "check": None,
                   "behaviour": "two_alternates_distinct",
                   "note": "one primary and two alternates in different formats"})
    cases.append({"id": "c02b-old-contract-version-against-a-layer",
                  "path": os.path.join(destination, "c02b-old-contract-version"),
                  "check": "c02_required_fields",
                  "contract_versions": ["1.3"],
                  "note": "the same engine against a contract set resolved the way the "
                          "layer resolves it: the finding must name 1.3"})
    cases.append({"id": "reference-two-alternates",
                  "path": os.path.join(destination, "two-alternates"),
                  "check": None,
                  "note": "primary wav plus mp3 and flac: more than one alternate is "
                          "allowed when each is a different format"})
    _nested_shape(destination, "relative-output",
                  {"name": "relative-output", "check": None,
                   "behaviour": "relative_output_inside",
                   "note": "a relative out.txt, joined onto the outputs directory: inside"})
    _nested_shape(destination, "alternate-of",
                  {"name": "alternate-of", "check": None, "behaviour": "alt_honest",
                   "note": "a secondary carrying alternate_of, naming its primary"})
    _nested_shape(destination, "tolerance-floor",
                  {"name": "tolerance-floor", "check": None,
                   "behaviour": "tolerance_floor_with_rule",
                   "note": "identical samples, a floored tolerance and the rule"})
    for name, tolerance, rule, samples in (
            ("tolerance-25-no-rule", 25.0, None, None),
            ("tolerance-26-rule", 26.0, "half the spread is a floor, not the number",
             None),
            ("tolerance-40-rule", 40.0, "the machine was noisy during the runs", None)):
        _nested_shape(destination, name,
                      {"name": name, "check": None, "behaviour": "tolerance_case",
                       "tolerance": tolerance, "rule": rule, "samples": samples,
                       "note": f"tolerance {tolerance}, rule {bool(rule)}"})
        cases.append({"id": "reference-" + name,
                      "path": os.path.join(destination, name), "check": None,
                      "note": f"tolerance {tolerance} with "
                              f"{'a' if rule else 'no'} stated rule"})
    cases.append({"id": "reference-tolerance-floor",
                  "path": os.path.join(destination, "tolerance-floor"),
                  "check": None,
                  "note": "zero spread, a tolerance floored at half the median, and a "
                          "tolerance_rule saying why: passes"})
    cases.append({"id": "reference-alternate-of",
                  "path": os.path.join(destination, "alternate-of"),
                  "check": None,
                  "note": "wav primary plus mp3 alternate whose alternate_of names the "
                          "wav: an app can find the file to read"})
    cases.append({"id": "reference-relative-output",
                  "path": os.path.join(destination, "relative-output"),
                  "check": None,
                  "note": "a relative path that stays inside the outputs directory: "
                          "joined, resolved, accepted"})
    cases.append({"id": "reference-two-kinds",
                  "path": os.path.join(destination, "two-kinds"),
                  "check": None,
                  "note": "one run emitting text and structured from the same "
                          "content: both pass"})
    cases.append({"id": "reference-two-languages",
                  "path": os.path.join(destination, "two-languages"),
                  "check": None,
                  "note": "one run emitting audio in two languages: both pass"})
    cases.append({"id": "reference-primary-and-alternate",
                  "path": os.path.join(destination, "primary-and-alternate"),
                  "check": None,
                  "note": "one file primary plus a second format of it: passes"})
    cases.append({"id": "reference-with-allow-basis", "path": fixtures.REFERENCE,
                  "check": None, "allow_basis": ["policy"],
                  "note": "the conformant engine run with --allow-basis policy"})
    rows, ok_all = [], True
    print(f"conformance gate {spec.GATE_VERSION} self-test")
    print(f"fixtures: {destination}")
    print("")
    header = f"{'case':<34}{'expects':<28}{'failing checks':<40}ok"
    print(header)
    print("-" * len(header))
    for case in cases:
        report = _run(case, case.get("router_mode", "correct"),
                      case.get("allow_basis"), case.get("input_shape", "list"),
                      case.get("contract_versions"),
                      case.get("implemented_version", ""))
        statuses = _statuses(report)
        failing = sorted(name for name, status in statuses.items() if status == FAIL)
        expected = case["check"]
        if expected is None:
            ok = not failing
        else:
            wanted = sorted({expected} | set(case.get("expect_failing") or []))
            ok = failing == wanted
        wanted_field = fixtures.EXPECTED_FIELDS.get(case["id"])
        if ok and expected and wanted_field:
            named = [f.field for check in report.engines[0].checks
                     if check.id == expected for f in check.findings]
            if not any(wanted_field in (field or "") for field in named):
                ok = False
                print(f"{case['id']}: {expected} failed without naming "
                      f"{wanted_field!r}; it named {named}")
        ok_all = ok_all and ok
        rows.append({"case": case["id"], "expected": expected or "none",
                     "expect_failing": case.get("expect_failing") or [],
                     "failing": failing, "ok": ok,
                     "findings": [{"check": f.check, "engine": f.engine,
                                   "field": f.field, "path": f.path,
                                   "expected": f.expected, "found": f.found}
                                  for check in report.engines[0].checks
                                  for f in check.findings],
                     "report": report.to_dict()})
        print(f"{case['id']:<34}{(expected or 'no failures'):<28}"
              f"{(', '.join(failing) or 'none'):<40}{'yes' if ok else 'NO'}")
    print("")
    for row in rows:
        if row["ok"] or not row["expected"] or row["expected"] == "none":
            continue
        print(f"{row['case']}: expected {row['expected']} to be the only failure, "
              f"saw {row['failing']}")
    print("")
    print("what each broken variant made the gate say:")
    for row in rows:
        if not row["expected"] or row["expected"] == "none":
            continue
        print(f"\n  {row['case']}  ->  {row['expected']}")
        shown = False
        for finding in row["findings"]:
            if finding["check"] != row["expected"]:
                continue
            shown = True
            where = f" at={finding['path']}" if finding["path"] else ""
            print(f"    {finding['check']}: {finding['engine']} "
                  f"field={finding['field']}{where}")
            print(f"      expected {finding['expected']}")
            print(f"      found    {finding['found']}")
        if not shown:
            print("    (no finding: the check failed without naming a field)")
    # the rendered artefacts are the ones a person reads, so they are asserted here
    # and not only in a test runner the package does not require
    for row in rows:
        data = row["report"]
        text_out = render.text(_from_dict(data))
        md_out = render.markdown(_from_dict(data))
        summary = data["summary"]
        for engine in data["engines"]:
            for check in engine["checks"]:
                want = ("N/A" if check["status"] == "pass"
                        and not check.get("applicable", True)
                        else check["status"].upper())
                md_row = [line for line in md_out.splitlines()
                          if line.startswith(f"| {check['id']} |")]
                txt_row = [line for line in text_out.splitlines()
                           if line.strip().startswith(check["id"] + " ")]
                if not md_row or md_row[0].split("|")[2].strip() != want:
                    ok_all = False
                    print(f"render: {row['case']} {check['id']} markdown mark is not "
                          f"{want}")
                if not txt_row or txt_row[0].split()[1] != want:
                    ok_all = False
                    print(f"render: {row['case']} {check['id']} text mark is not {want}")
                for finding in check["findings"]:
                    if finding["field"] and finding["field"] not in md_out:
                        ok_all = False
                        print(f"render: {row['case']} {check['id']} finding "
                              f"{finding['field']!r} is missing from markdown")
                    if finding["field"] and finding["field"] not in text_out:
                        ok_all = False
                        print(f"render: {row['case']} {check['id']} finding "
                              f"{finding['field']!r} is missing from the text report")
                if check.get("suppressed_findings") and "suppressed" not in md_out:
                    ok_all = False
                    print(f"render: {row['case']} {check['id']} suppressed count is "
                          f"missing from markdown")
        for field in ("pass", "fail", "skip", "absent", "not_applicable"):
            value = summary.get(field, 0)
            if f"{field.replace('_', ' ')} {value}" not in text_out:
                ok_all = False
                print(f"render: {row['case']} text report does not carry {field} {value}")
    ok_all = _set_cases(destination, ok_all)
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as handle:
            json.dump({"cases": rows, "all_ok": ok_all}, handle, indent=1,
                      ensure_ascii=False)
    print("")
    print("result:", "every check was seen to fail on its own variant"
          if ok_all else "SOME CASES DID NOT BEHAVE AS EXPECTED")
    if not args.keep:
        shutil.rmtree(destination, ignore_errors=True)
    return 0 if ok_all else 1
