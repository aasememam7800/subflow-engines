"""Prove the gate works: the reference passes, every broken variant fails the
check it was built to fail, and nothing else fails with it."""
from __future__ import annotations

import datetime
import json
import os
import shutil
import tempfile

from . import checks, probe, report as render, runner, spec
from .fixtures import build as fixtures
from .model import FAIL, PASS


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
    versions = contract_versions or list(spec.SUPPORTED_CONTRACT_VERSIONS)
    if isinstance(versions, str):
        versions = [part for part in versions.replace(",", " ").split() if part]
    return runner.run_gate([{"id": engine["id"], "path": engine["path"]}],
                           absent=[], allow_network=False,
                           router_mode=router_mode, probe_timeout=300,
                           allowed_basis=allow_basis, input_shape=input_shape,
                           contract_versions=versions,
                           implemented_version=implemented_version or versions[-1])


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
            # carried through, not re-derived: a report rebuilt from its own dict
            # must not turn an advisory finding into a red verdict, which is the
            # failure mode the flag exists to prevent
            built.advisory = check.get("advisory", False)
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
        handle.write("SUPPORTED = ('1.3', '1.4')\nIMPLEMENTED = '1.4'\n")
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

    old = os.path.join(destination, "c02d-previous-contract-version-1-3")
    report = runner.run_gate([{"id": "old", "path": old}], absent=[],
                             allow_network=False, probe_timeout=300,
                             contract_versions=["1.3", "1.4"],
                             implemented_version="1.4")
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
                             contract_versions="1.3,1.4", implemented_version="1.4")
    contract = report.to_dict().get("contract") or {}
    cases.append(("a-stated-implemented-version-is-used",
                  verdict_of(report) == "pass"
                  and tuple(contract.get("implemented") or ()) == (1, 4),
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
        handle.write("supported_contract_versions = ['1.3', '1.4']\n"
                     "implemented_contract_version = '1.3'\n")
    sys.path.insert(0, behind)
    try:
        report = runner.run_gate([{"id": "old",
                                   "path": os.path.join(destination,
                                                        "c02d-previous-contract-version-1-3")}],
                                 absent=[], allow_network=False,
                                 probe_timeout=300, layer="link")
    finally:
        sys.path.remove(behind)
        sys.modules.pop("link", None)
    cases.append(("a-runtime-behind-the-gate-is-judged-not-refused",
                  not report.gate_error,
                  f"verdict {verdict_of(report)}, gate_error "
                  f"{(report.gate_error or '')[:110]!r}"))

    # 3: what the run was told, who told it, and what it refused, in every report
    report = runner.run_gate(ref, absent=[], allow_network=False, probe_timeout=300,
                             contract_versions="1.0")
    text_out = render.text(report)
    cases.append(("a-version-this-gate-does-not-judge-is-refused-by-name",
                  verdict_of(report) != "pass"
                  and "no checks for 1.0" in (report.gate_error or "")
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
    os.environ["CONFORMANCE_CONTRACT_VERSIONS"] = "1.3,1.4"
    os.environ["CONFORMANCE_IMPLEMENTED_VERSION"] = "1.4"
    try:
        report = runner.run_gate(ref, absent=[], allow_network=False,
                                 probe_timeout=300)
    finally:
        os.environ.pop("CONFORMANCE_CONTRACT_VERSIONS", None)
        os.environ.pop("CONFORMANCE_IMPLEMENTED_VERSION", None)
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

    print("")
    print("contract 1.4: one variant per check, each must fail its own")
    fourteen = [
        ("c18-name-is-a-label", "c18_name_identifier",
         {"doc": "manifest", "path": "/name", "value": "Reference fixture engine"}),
        ("c19-no-live-volatile", "c19_live_volatile",
         {"doc": "manifest", "path": "/live_volatile", "op": "delete"}),
        ("c20-prose-purpose", "c20_free_text",
         {"doc": "manifest", "path": "/operations/0/purpose",
          "value": "Detect text regions in a scanned page so the app can highlight them"}),
        ("c19b-nondeterministic-answer", "c19_live_volatile",
         {"behaviour": "nondeterministic_answer"}),
        ("c21-build-not-the-tree", "c21_build_identity",
         {"doc": "manifest", "path": "/build", "value": "1.0.0+000000000000"}),
        ("c19c-timestamp-in-answer", "c19_live_volatile",
         {"behaviour": "answer_timestamp_constant"}),
        ("c19d-timestamp-drifts-between-calls", "c19_live_volatile",
         {"behaviour": "answer_timestamp_drift"}),
        # a measured envelope dated a day its own evidence does not record. This
        # variant also makes the document unreproducible at the day it then
        # claims, so c05 fails with it: the two checks read the same defect from
        # opposite sides, and c22 is the one that names the envelope.
        ("c22-measured-at-not-the-artefact", "c22_measurement_dates",
         {"doc": "manifest", "path": "/resources/ram_mb/measured_at",
          "value": "2020-01-01"}),
    ]
    for name, check_id, mutation in fourteen:
        _nested_shape(destination, name,
                      dict(mutation, name=name, check=check_id))
        path = os.path.join(destination, name)
        report = runner.run_gate([{"id": name, "path": path}], absent=[],
                                 allow_network=False, probe_timeout=300,
                                 contract_versions=list(spec.SUPPORTED_CONTRACT_VERSIONS),
                                 implemented_version=spec.SUPPORTED_CONTRACT_VERSIONS[-1])
        statuses = _statuses(report)
        ok = statuses.get(check_id) == "fail"
        cases.append((name + " -> " + check_id, ok,
                      f"{check_id} {statuses.get(check_id)}"))
    # c19 asserts two properties and each is shown red on its own: a timestamp whose
    # value never changes is reachable only by the name, a changing one by the two-call
    # comparison. A red check that fired the other finding proves neither
    for name, expected in (
            ("c19c-timestamp-in-answer",
             "no timestamp in the capability answer"),
            ("c19d-timestamp-drifts-between-calls",
             "the same answer on two live=False calls")):
        path = os.path.join(destination, name)
        report = runner.run_gate([{"id": name, "path": path}], absent=[],
                                 allow_network=False, probe_timeout=300,
                                 contract_versions=list(spec.SUPPORTED_CONTRACT_VERSIONS),
                                 implemented_version=spec.SUPPORTED_CONTRACT_VERSIONS[-1])
        found = [f for check in report.engines[0].checks
                 if check.id == "c19_live_volatile" for f in check.findings]
        hit = any(expected in (f.expected or "") for f in found)
        cases.append((name + " -> the finding that fired", hit,
                      f"{len(found)} findings, the named one "
                      f"{'present' if hit else 'absent'}"))
    # the live flag itself: the contract forbids declaring it and requires it to differ,
    # so the comparison excludes it by name and says so out loud
    report = runner.run_gate(ref, absent=[],
                             allow_network=True, probe_timeout=300,
                             contract_versions=list(spec.SUPPORTED_CONTRACT_VERSIONS),
                             implemented_version=spec.SUPPORTED_CONTRACT_VERSIONS[-1])
    notes = " ".join(n for c in report.engines[0].checks
                     if c.id == "c19_live_volatile" for n in c.notes)
    cases.append(("the-live-flag-differs-and-is-not-counted",
                  verdict_of(report) == "pass" and "$.live differs" in notes,
                  f"verdict {verdict_of(report)}, the note "
                  f"{'present' if '$.live differs' in notes else 'absent'}"))

    # an empty declaration is compared against both answers in full, never a manifest:
    # a difference the declaration does not list must be found
    _nested_shape(destination, "c19e-live-difference-unlisted",
                  {"name": "c19e-live-difference-unlisted",
                   "check": "c19_live_volatile",
                   "behaviour": "live_difference_unlisted"})
    report = runner.run_gate([{"id": "c19e",
                               "path": os.path.join(destination,
                                                    "c19e-live-difference-unlisted")}],
                             absent=[], allow_network=True, probe_timeout=300,
                             contract_versions=list(spec.SUPPORTED_CONTRACT_VERSIONS),
                             implemented_version=spec.SUPPORTED_CONTRACT_VERSIONS[-1])
    st = _statuses(report)
    found = [f for c in report.engines[0].checks if c.id == "c19_live_volatile"
             for f in c.findings]
    hit = any("a difference only inside live_volatile" in (f.expected or "")
              for f in found)
    cases.append(("c19e-live-difference-unlisted",
                  st.get("c19_live_volatile") == "fail" and hit,
                  f"c19 {st.get('c19_live_volatile')}, the unlisted difference "
                  f"{'named' if hit else 'not named'}"))

    # the contract's own test vector, run through the gate's implementation: two files,
    # every line ending in \n including the last, 3637ddbd6c31
    vector = os.path.join(destination, "build-vector")
    os.makedirs(os.path.join(vector, "b"), exist_ok=True)
    with open(os.path.join(vector, "a.txt"), "wb") as handle:
        handle.write(b"a\n")
    with open(os.path.join(vector, "b", "c.txt"), "wb") as handle:
        handle.write(b"b\n")
    got = checks.tree_build("1.0.0", vector, ["a.txt", "b/c.txt"])
    cases.append(("the-contract-test-vector",
                  got == "1.0.0+3637ddbd6c31", f"the gate computes {got}"))

    # the shipped set is the declaration when there is one: a file in the directory that
    # the declaration does not name is not hashed, and it is named in the notes
    with open(os.path.join(vector, "extra.txt"), "wb") as handle:
        handle.write(b"c\n")
    covered, missing = checks.expand_shipped(["a.txt", "b/c.txt"], vector)
    declared_build = checks.tree_build("1.0.0", vector, sorted(covered))
    walked_build = checks.tree_build("1.0.0", vector, checks.package_files(vector))
    uncovered = sorted(set(checks.package_files(vector)) - covered)
    cases.append(("a-declared-shipped-set-is-what-is-hashed",
                  declared_build == "1.0.0+3637ddbd6c31"
                  and walked_build != declared_build
                  and uncovered == ["extra.txt"],
                  f"declared {declared_build}, walk {walked_build}, "
                  f"uncovered {uncovered}"))
    covered_dir, _ = checks.expand_shipped(["b"], vector)
    cases.append(("a-directory-entry-names-its-subtree",
                  covered_dir == {"b/c.txt"}, f"expanded to {sorted(covered_dir)}"))

    # 1.4.18: the manifest exclusion is the package's OWN manifest - the file the build
    # value is written into - and not any file of that name at any depth. 1.4.17 dropped
    # them by bare name, so a corpus manifest inside a declared directory could change
    # without the build id moving, which is a build identity that does not cover the tree.
    nested = os.path.join(destination, "nested-manifest")
    os.makedirs(os.path.join(nested, "corpus"), exist_ok=True)
    with open(os.path.join(nested, "manifest.json"), "w", encoding="utf-8") as handle:
        handle.write('{"root": true}\n')
    with open(os.path.join(nested, "corpus", "manifest.json"), "w", encoding="utf-8") as handle:
        handle.write('{"pages": 1}\n')
    nested_walk = checks.package_files(nested)
    nested_before = checks.tree_build("1.0.0", nested, nested_walk)
    with open(os.path.join(nested, "corpus", "manifest.json"), "w", encoding="utf-8") as handle:
        handle.write('{"pages": 2}\n')
    nested_after = checks.tree_build("1.0.0", nested, checks.package_files(nested))
    cases.append(("a-manifest-in-a-declared-directory-is-hashed",
                  nested_walk == ["corpus/manifest.json"] and nested_before != nested_after,
                  f"walk {nested_walk}, build {nested_before} -> {nested_after}"))

    # `.cache` stays out of the hash: it is a tooling artefact, and making it a hash entry
    # would let a cache written during a run move the build id. Its PRESENCE as a shipped
    # directory is a separate question, open in GATE-ARCHIVE.txt rather than decided here.
    cached = os.path.join(destination, "shipped-cache")
    os.makedirs(os.path.join(cached, ".cache"), exist_ok=True)
    with open(os.path.join(cached, "a.txt"), "wb") as handle:
        handle.write(b"a\n")
    with open(os.path.join(cached, ".cache", "codes_seen.json"), "w",
              encoding="utf-8") as handle:
        handle.write('{"seen": 1}\n')
    cache_walk = checks.package_files(cached)
    cache_before = checks.tree_build("1.0.0", cached, cache_walk)
    with open(os.path.join(cached, ".cache", "codes_seen.json"), "w",
              encoding="utf-8") as handle:
        handle.write('{"seen": 2}\n')
    cache_after = checks.tree_build("1.0.0", cached, checks.package_files(cached))
    cases.append(("a-shipped-cache-does-not-move-the-build",
                  cache_walk == ["a.txt"] and cache_before == cache_after,
                  f"walk {cache_walk}, build {cache_before} -> {cache_after}"))

    # 1.4.18's closing pair, at the level the reviewer runs it: a package that ships a
    # manifest below its root. Declare the build the fixed gate recomputes and c21 passes;
    # declare the value the 1.4.17 walk produced - the one that dropped every manifest.json
    # at any depth - and c21 fails on the same tree. The second half is what 1.4.17 did to
    # a correct package: it was unsatisfiable, because neither value it could declare was
    # the one the gate wanted.

    # the three shipped_paths defects, each named on its own field
    for name, wanted in (
            ("c21c-shipped-bogus-entry", "a declared path that exists in the package"),
            ("c21d-shipped-missing-entry", "a declared path covering every shipped file"),
            ("c21e-shipped-unsorted", "sorted ascending")):
        behaviour = {"c21c-shipped-bogus-entry": "shipped_bogus_entry",
                     "c21d-shipped-missing-entry": "shipped_missing_entry",
                     "c21e-shipped-unsorted": "shipped_unsorted"}[name]
        _nested_shape(destination, name, {"name": name, "check": "c21_build_identity",
                                          "behaviour": behaviour})
        report = runner.run_gate([{"id": name, "path": os.path.join(destination, name)}],
                                 absent=[], allow_network=False, probe_timeout=300,
                                 contract_versions=list(spec.SUPPORTED_CONTRACT_VERSIONS),
                                 implemented_version=spec.SUPPORTED_CONTRACT_VERSIONS[-1])
        found = [f for c in report.engines[0].checks if c.id == "c21_build_identity"
                 for f in c.findings]
        hit = any(wanted in (f.expected or "") for f in found)
        cases.append((name, _statuses(report).get("c21_build_identity") == "fail" and hit,
                      f"c21 {_statuses(report).get('c21_build_identity')}, "
                      f"{'named' if hit else 'NOT named'}"))

    # a cost entry that declares itself unmeasured is exempt from cost, tolerance and
    # samples; the same entry without its note is not
    for name, wanted in (("c06f-cost-not-measured", "pass"),
                         ("c06g-cost-not-measured-without-note", "fail")):
        behaviour = {"c06f-cost-not-measured": "cost_not_measured",
                     "c06g-cost-not-measured-without-note":
                         "cost_not_measured_without_note"}[name]
        _nested_shape(destination, name, {"name": name, "check": "c06_cost_arithmetic",
                                          "behaviour": behaviour})
        report = runner.run_gate([{"id": name, "path": os.path.join(destination, name)}],
                                 absent=[], allow_network=False, probe_timeout=300,
                                 contract_versions=list(spec.SUPPORTED_CONTRACT_VERSIONS),
                                 implemented_version=spec.SUPPORTED_CONTRACT_VERSIONS[-1])
        st = _statuses(report)
        cases.append((name, st.get("c06_cost_arithmetic") == wanted,
                      f"c06 {st.get('c06_cost_arithmetic')}, wanted {wanted}"))

    # THE EXPIRY BRANCH NO CASE REACHED. A document with no generated_at and no measured_at
    # leaves the gate no day to pin, so expiry is judged at the runner's date - a fact about
    # the run rather than about the bytes - and an envelope that has expired must still be a
    # finding there. The expiry in the fixture is 2000-01-01, so the finding is true on every
    # date this case could ever run on; a case whose outcome depended on which day it ran is
    # the defect this change removes, not one it adds.
    name = "c06h-cost-expired-with-no-day-to-pin"
    _nested_shape(destination, name, {"name": name, "check": "c06_cost_arithmetic",
                                      "behaviour": "cost_expired_no_pinned_day"})
    report = runner.run_gate([{"id": name, "path": os.path.join(destination, name)}],
                             absent=[], allow_network=False, probe_timeout=300,
                             contract_versions=list(spec.SUPPORTED_CONTRACT_VERSIONS),
                             implemented_version=spec.SUPPORTED_CONTRACT_VERSIONS[-1])
    st = _statuses(report)
    _row = [c for c in report.engines[0].checks if c.id == "c06_cost_arithmetic"]
    _named = any("expired" in (f.field or "") for c in _row for f in c.findings)
    cases.append((name, st.get("c06_cost_arithmetic") == "fail" and _named,
                  f"c06 {st.get('c06_cost_arithmetic')}, "
                  f"{'named the expired envelope' if _named else 'did NOT name it'}"))

    # c26, built by hand rather than through the engine: the construction the reference
    # package cannot express. An engine re-stamps the rows it publishes, so every row it
    # serves is attributable and judged, and a mutation of it can never reach a table the
    # leg reads and cannot judge. This ev is read by the check exactly as a probe's is.
    #
    # Two failures, and they are different statements. Thirty rows carrying a record id
    # and nothing this leg joins on cannot be judged at all, so they are counted and
    # reported once. Seven published costs with no verified row behind any of them are
    # the answer publishing work no table accounts for, which is the reconciliation the
    # row accounting cannot make: those thirty rows are all accounted for, and the answer
    # is still wrong.
    import tempfile as _tempfile
    shaped = _tempfile.mkdtemp(dir=destination)
    os.makedirs(os.path.join(shaped, "state"), exist_ok=True)
    # the declaration's path is relative to the root the probe hands the engine, which
    # is what _table_for falls back to: the state documents it reads first are the ones
    # in the full ev, and here the table is the one at the declared path under that root
    state_path = os.path.join(shaped, "state", "measurements.json")
    with open(state_path, "w", encoding="utf-8") as handle:
        json.dump({"build": {"identity": "a-machine-that-is-not-this-one"},
                   "rows": [{"record": f"rec-{n:03d}"} for n in range(30)]}, handle)
    ev = {
        "engine_id": "ocr-shaped",
        "manifest": {"measurement_table": {"path": "state/measurements.json",
                                           "kind": "host-read"}},
        # the answer is the one the foreign probe took: c26 reads it from the probe's
        # own calls, which is why the seven costs live here and not at the top level
        "foreign": {"load": {"ok": True, "root": shaped,
                             "declared_identity": "this-machine"},
                    "construction": "a hand-built table",
                    "calls": {"capabilities_after_run": {"value": {"costs": [
                        {"format": f"fmt{n}", "intent": "transform",
                         "cost": 0.5 + n, "cost_state": "current"}
                        for n in range(7)]}}}},

        "foreign_construction": "a hand-built table",
        # says which wording the finding uses: a fixture-built table was never served by
        # an engine, and the sentence must not claim it was
        "foreign_built_by_fixture": True,
        "calls": {
            "manifest": {"value": {"measurement_table":
                                   {"path": "state/measurements.json"}}},
            "capabilities_live_false": {"value":
                                        {"state": {"files": {"measurements": state_path}}}},
            "capabilities_after_run": {"value": {
                "state": {"files": {"measurements": state_path}},
                "costs": [{"format": f"fmt{n}", "intent": "transform",
                           "cost": 0.5 + n, "cost_state": "current"}
                          for n in range(7)]}},
        },
        "load": {"declared_identity": "this-machine"},
    }
    check = checks.Check("c26_foreign_table",
                         "an engine publishes no cost for a table it did not measure")
    checks.foreign_table(ev, {}, check)
    unreadable_hits = [f for f in check.findings if f.field == "measurement_table.rows"]
    answer_hits = [f for f in check.findings
                   if (f.expected or "").startswith("a published cost with a verified row")]
    # The verdict is the answer's, not the row count's: 30 entries the leg cannot join on
    # are a limit of the enumeration, printed as a note with the top-level keys, and the
    # finding is that seven costs are published with no verified row behind any of them.
    # A count that decided the verdict would red a shape the engine is entitled to serve.
    cases.append(("c26-a-table-of-rows-the-leg-cannot-read",
                  check.status == FAIL
                  and not unreadable_hits
                  and len(answer_hits) == 1
                  and "7 cost(s)" in (answer_hits[0].found or "")
                  and any("carrying none of the fields" in n for n in check.notes)
                  and check.suppressed == 0,
                  f"{len(unreadable_hits)} row-count finding, "
                  f"{len(answer_hits)} answer-side, {check.suppressed} suppressed"))
    # and the other half: the same table with nothing published is a pass with the limit
    # named, because the engine withheld every cost from a table it did not measure
    silent = json.loads(json.dumps(ev))
    silent["foreign"]["calls"]["capabilities_after_run"]["value"]["costs"] = []
    silent["calls"]["capabilities_after_run"]["value"]["costs"] = []
    check = checks.Check("c26_foreign_table",
                         "an engine publishes no cost for a table it did not measure")
    checks.foreign_table(silent, {}, check)
    cases.append(("c26-unjoinable-table-publishing-nothing-passes",
                  check.status == PASS and not check.findings
                  and any("carrying none of the fields" in n for n in check.notes),
                  f"c26 {check.status}, {len(check.findings)} finding(s)"))
    # and the reference still passes with its rows judged: the fixture above proves the
    # two failures fire, this proves the change that made them fire did not red a table
    # the engine really measured
    report = runner.run_gate([{"id": "reference", "path": fixtures.REFERENCE}], absent=[],
                             allow_network=False, probe_timeout=300,
                             contract_versions=list(spec.SUPPORTED_CONTRACT_VERSIONS),
                             implemented_version=spec.SUPPORTED_CONTRACT_VERSIONS[-1])
    reference_c26 = [c for c in report.engines[0].checks
                     if c.id == "c26_foreign_table"][0]
    judged = [n for n in reference_c26.notes if "must sum to it" in n]
    cases.append(("c26-reference-passes-with-its-rows-judged",
                  reference_c26.status == "pass" and not reference_c26.findings
                  and bool(judged) and " 2 judged" in judged[0],
                  f"c26 {reference_c26.status}, {len(reference_c26.findings)} finding(s), "
                  f"{(judged[0][:90] if judged else 'no accounting note')}"))

    # c26 on the shared key, built by hand for the same reason: two rows carrying one
    # (format, intent) key, one verified on this machine and one not, and a published
    # cost that cites the record it came from. This is formats r50's four rows in
    # miniature. The rule these cases prove is the one that replaced counting them as
    # unattributable: the key cannot say whose measurement the cost is, the citation can,
    # so the citation is resolved and judged - and every way it can be wrong is a case
    # below, because a check that has never been seen to fail is a comment.
    def _shared_key_ev(ref, value, records, local="this-machine"):
        root = _tempfile.mkdtemp(dir=destination)
        os.makedirs(os.path.join(root, "state"), exist_ok=True)
        table_path = os.path.join(root, "state", "measurements.json")
        with open(table_path, "w", encoding="utf-8") as handle:
            json.dump({"build": {"identity": local}, "rows": [
                {"format": "bin", "intent": "audio", "status": "verified",
                 "measured_on": local},
                {"format": "bin", "intent": "audio", "status": "written_unreadable",
                 "measured_on": local},
            ]}, handle)
        with open(os.path.join(root, "measurements.json"), "w", encoding="utf-8") as handle:
            json.dump({"records": records}, handle)
        cost = {"value": value, "unit": "s", "basis": "measured",
                "measured_at": "2026-12-27",
                "sample": "audit row argo_asf/audio, 0.4 s synthetic source",
                "sample_ref": ref}
        answer = {"costs": [{"format": "bin", "intent": "audio", "cost": cost,
                             "cost_state": "current", "usable": True}]}
        return {
            "engine_id": "formats-shaped",
            "manifest": {"measurement_table": {"path": "state/measurements.json",
                                               "kind": "host-read"}},
            "foreign": {"load": {"ok": True, "root": root,
                                 "declared_identity": local},
                        "construction": "a hand-built table",
                        "calls": {"capabilities_after_run": {"value": answer}}},
            "foreign_construction": "a hand-built table",
            "foreign_built_by_fixture": True,
            "calls": {
                "manifest": {"value": {"measurement_table":
                                       {"path": "state/measurements.json"}}},
                "capabilities_live_false": {"value": {
                    "state": {"files": {"measurements": table_path}}}},
                "capabilities_after_run": {"value": answer},
            },
            "load": {"declared_identity": local},
        }

    def _cited(record, ref="file:measurements.json#records.audit-argo_asf-audio",
               value=0.02):
        check = checks.Check("c26_foreign_table",
                             "an engine publishes no cost for a table it did not measure")
        checks.foreign_table(_shared_key_ev(ref, value, record), {}, check)
        return check

    good_record = {"audit-argo_asf-audio": {
        "recorded_at": "2026-12-27",
        "evidence": "audit row argo_asf/audio: verified",
        "how_to_reproduce": "python3 -m formats_engine.cli audit --shard i/8",
        "wall_clock_seconds": 0.02, "output_bytes": 9428}}
    # the row stays visible when it passes: a fix that makes the four rows disappear
    # hides the reason the fix was needed
    cited = _cited(good_record)
    cases.append(("c26-shared-key-cites-the-verified-row",
                  cited.status == PASS and not cited.findings
                  and any("attributable to the verified measurement" in n
                          for n in cited.notes),
                  f"c26 {cited.status}, {len(cited.findings)} finding(s), "
                  f"{len(cited.notes)} note(s)"))
    # an even sample set's median need not be one of its numbers: ocr's cost.read.named
    # is the median of 80 runs and appears nowhere in the list it came from. This is the
    # case that made the rule "derived from" rather than "equal to one of".
    even = dict(good_record["audit-argo_asf-audio"])
    even.pop("wall_clock_seconds")
    even["values"] = [1.0] * 40 + [620.0] * 40
    cited = _cited({"audit-argo_asf-audio": even}, value=310.5)
    cases.append(("c26-shared-key-cites-an-even-sample-median",
                  cited.status == PASS and not cited.findings,
                  f"c26 {cited.status}, {len(cited.findings)} finding(s)"))
    foreign = dict(good_record["audit-argo_asf-audio"], measured_on="another-machine")
    cited = _cited({"audit-argo_asf-audio": foreign})
    cases.append(("c26-shared-key-cites-a-foreign-record",
                  cited.status == FAIL
                  and any("not this machine" in (f.found or "") for f in cited.findings),
                  f"c26 {cited.status}, "
                  f"{(cited.findings[0].found[:60] if cited.findings else 'no finding')}"))
    unverified = dict(good_record["audit-argo_asf-audio"], status="failed")
    cited = _cited({"audit-argo_asf-audio": unverified})
    cases.append(("c26-shared-key-cites-a-failed-record",
                  cited.status == FAIL
                  and any("own status is 'failed'" in (f.found or "")
                          for f in cited.findings),
                  f"c26 {cited.status}, "
                  f"{(cited.findings[0].found[:60] if cited.findings else 'no finding')}"))
    wrong = dict(good_record["audit-argo_asf-audio"], wall_clock_seconds=9.99)
    cited = _cited({"audit-argo_asf-audio": wrong})
    cases.append(("c26-shared-key-cites-a-record-without-the-number",
                  cited.status == FAIL
                  and any("neither one of" in (f.found or "") for f in cited.findings),
                  f"c26 {cited.status}, "
                  f"{(cited.findings[0].found[:60] if cited.findings else 'no finding')}"))
    stale = dict(good_record["audit-argo_asf-audio"], recorded_at="2026-11-02")
    cited = _cited({"audit-argo_asf-audio": stale})
    cases.append(("c26-shared-key-cites-a-stale-record",
                  cited.status == FAIL
                  and any("recorded 2026-11-02" in (f.found or "") for f in cited.findings),
                  f"c26 {cited.status}, "
                  f"{(cited.findings[0].found[:60] if cited.findings else 'no finding')}"))
    cited = _cited(good_record, ref=None)
    cases.append(("c26-shared-key-cites-nothing",
                  cited.status == FAIL
                  and any((f.expected or "").startswith("a cost that names the row")
                          for f in cited.findings),
                  f"c26 {cited.status}, "
                  f"{(cited.findings[0].expected[:60] if cited.findings else 'no finding')}"))
    cited = _cited(good_record, ref="file:measurements.json#records.audit-nothing")
    cases.append(("c26-shared-key-cites-a-record-that-is-not-there",
                  cited.status == FAIL
                  and any((f.expected or "").startswith("a cost.sample_ref that resolves")
                          for f in cited.findings),
                  f"c26 {cited.status}, "
                  f"{(cited.findings[0].expected[:60] if cited.findings else 'no finding')}"))

    # c26's row enumeration: a table keyed by record id is a table of rows, and a
    # document the gate cannot enumerate must be reported as the gate's limit rather than
    # as a fact about the package. tts r60 is the first shape and it was reported as the
    # second, which is how a correct cut nearly went back.
    keyed = _shared_key_ev("file:measurements.json#records.audit-argo_asf-audio", 0.02,
                           good_record)
    table_path = keyed["calls"]["capabilities_live_false"]["value"]["state"]["files"][
        "measurements"]
    with open(table_path, "w", encoding="utf-8") as handle:
        json.dump({"build": {"identity": "this-machine"},
                   "records": {"r1": {"format": "bin", "intent": "audio",
                                      "status": "verified", "measured_on": "this-machine"},
                               "r2": {"format": "bin", "intent": "audio",
                                      "status": "written_unreadable",
                                      "measured_on": "this-machine"}}}, handle)
    check = checks.Check("c26_foreign_table",
                         "an engine publishes no cost for a table it did not measure")
    checks.foreign_table(keyed, {}, check)
    cases.append(("c26-object-keyed-table-is-enumerated",
                  check.status == PASS and not check.findings,
                  f"c26 {check.status}, {len(check.findings)} finding(s)"))
    opaque = _shared_key_ev("file:measurements.json#records.audit-argo_asf-audio", 0.02,
                            good_record)
    table_path = opaque["calls"]["capabilities_live_false"]["value"]["state"]["files"][
        "measurements"]
    with open(table_path, "w", encoding="utf-8") as handle:
        json.dump({"build": {"identity": "this-machine"},
                   "prose": "a table in a shape no enumeration reaches",
                   "counts": [1, 2, 3]}, handle)
    check = checks.Check("c26_foreign_table",
                         "an engine publishes no cost for a table it did not measure")
    checks.foreign_table(opaque, {}, check)
    cases.append(("c26-unenumerable-table-is-the-gates-limit",
                  check.status == FAIL
                  and any("the gate could not enumerate rows" in (f.found or "")
                          for f in check.findings)
                  and not any("served no table" in (f.found or "")
                              for f in check.findings),
                  f"c26 {check.status}, "
                  f"{(check.findings[0].found[:60] if check.findings else 'no finding')}"))

    # c05's scoping: build_identity records the machine's own binaries, so a regeneration
    # on another machine cannot reproduce it and comparing it across machines reports a
    # machine difference as a code difference - tts r58's only c05 finding. The exclusion is
    # named in the report, and a difference anywhere else still fails.
    served = {"version": "1.0", "operations": [{"id": "convert"}],
              "build_identity": {"binaries": [{"name": "ffmpeg", "sha256": "aaa"}]}}
    same_machine = {"version": "1.0", "operations": [{"id": "convert"}],
                    "build_identity": {"binaries": [{"name": "ffmpeg",
                                                     "sha256": "bbb"}]}}
    left, right, blocks, excluded = probe.partition_machine_relative(served, same_machine)
    cases.append(("c05-build-identity-is-excluded-and-named",
                  left == right and blocks == ["build_identity"]
                  and len(excluded) == 1
                  and excluded[0]["served"] == "aaa" and excluded[0]["generated"] == "bbb",
                  f"{len(excluded)} leaf/leaves set aside, blocks {blocks}"))
    other = {"version": "1.0", "operations": [{"id": "transform"}],
             "build_identity": {"binaries": [{"name": "ffmpeg", "sha256": "bbb"}]}}
    left2, right2, _b, _e = probe.partition_machine_relative(served, other)
    cases.append(("c05-another-block-still-differs",
                  left2 != right2, "operations difference survives the partition"))
    ev = {"engine_id": "scoped", "calls": {"manifest": {"value": served}},
          "perturbation": {"regenerated": {"ok": True, "value": same_machine},
                           "equal_to_served": left == right,
                           "scope_excluded_blocks": blocks,
                           "scope_excluded_leaves": excluded,
                           "experiment": {"changed": True}},
          "code_facts": {}}
    check = checks.Check("c05_manifest_from_code", "the manifest is generated from code")
    checks.manifest_from_code(ev, {}, check)
    cases.append(("c05-scoped-comparison-passes-and-prints-the-field",
                  check.status == PASS and not check.findings
                  and any("build_identity excluded from the regeneration comparison" in n
                          and "aaa" in n and "bbb" in n for n in check.notes),
                  f"c05 {check.status}, {len(check.findings)} finding(s), "
                  f"{len(check.notes)} note(s)"))

    # c04's pin: the list shape is required, and a reason is a sentence. A mapping of
    # field to code is not an explanation, and "cli-step" is not a reason - the defect was
    # a check that asked only for non-empty and so accepted both.
    def _c04(not_applicable_value):
        doc = {"not_applicable": not_applicable_value}
        ev = {"engine_id": "c04-shaped", "calls": {
            "manifest": {"value": doc},
            "capabilities_live_false": {"value": {}}}}
        check = checks.Check("c04_not_applicable",
                             "a field that does not apply is null and explained")
        checks.not_applicable(ev, {}, check)
        return check

    mapped = _c04({"limits.max_minutes": "cli-step"})
    cases.append(("c04-mapping-is-refused-by-name",
                  mapped.status == FAIL
                  and any("a list of {field, reason} rows" in (f.expected or "")
                          for f in mapped.findings),
                  f"c04 {mapped.status}, "
                  f"{(mapped.findings[0].expected[:60] if mapped.findings else 'no finding')}"))
    token = _c04([{"field": "limits.max_minutes", "reason": "cli-step"}])
    cases.append(("c04-a-bare-token-is-not-a-reason",
                  token.status == FAIL
                  and any("a sentence saying why" in (f.expected or "")
                          for f in token.findings),
                  f"c04 {token.status}, "
                  f"{(token.findings[0].expected[:60] if token.findings else 'no finding')}"))
    sentence = _c04([{"field": "limits.max_minutes",
                      "reason": "the fixture does not limit input length; the caller does"}])
    cases.append(("c04-a-sentence-passes",
                  not any((f.expected or "").startswith(("a list of", "a sentence saying"))
                          for f in sentence.findings),
                  f"c04 {sentence.status}, "
                  f"{len([f for f in sentence.findings if 'sentence' in (f.expected or '')])} "
                  f"sentence finding(s)"))

    # c12's shipped-evidence rule: a cut may cite only what it ships. A reference that
    # resolves inside the package is not enough - if the artefact is not a shipped member,
    # a holder of the archive cannot open the evidence behind the number.
    def _c12(shipped):
        root = _tempfile.mkdtemp(dir=destination)
        with open(os.path.join(root, "measurements.json"), "w", encoding="utf-8") as h:
            json.dump({"records": {"r1": {
                "recorded_at": "2026-12-27", "evidence": "one run",
                "how_to_reproduce": "python -m engine measure"}}}, h)
        envelope = {"value": 1.0, "unit": "s", "basis": "measured",
                    "measured_at": "2026-12-27", "sample": "median of 3 ok runs",
                    "sample_ref": "file:measurements.json#records.r1"}
        ev = {"engine_id": "cited", "load": {"root": root},
              "calls": {"manifest": {"value": {"shipped_paths": shipped,
                                               "cost": envelope}},
                        "capabilities_live_false": {"value": {}}},
              "state": {}}
        check = checks.Check("c12_sample_provenance",
                             "every measured number names an artefact that resolves")
        checks.sample_provenance(ev, {}, check)
        return check

    outside = _c12(["manifest.json"])
    cases.append(("c12-a-cited-artefact-that-does-not-ship",
                  outside.status == FAIL
                  and any("is not a member of the shipped set" in (f.found or "")
                          for f in outside.findings),
                  f"c12 {outside.status}, "
                  f"{(outside.findings[0].found[:60] if outside.findings else 'no finding')}"))
    inside = _c12(["manifest.json", "measurements.json"])
    cases.append(("c12-a-cited-artefact-that-ships",
                  not any("is not a member of the shipped set" in (f.found or "")
                          for f in inside.findings),
                  f"c12 {inside.status}, "
                  f"{len([f for f in inside.findings if 'shipped set' in (f.found or '')])} "
                  f"shipped-set finding(s)"))

    # The declared pointer is read, and read before any guessed field name. tts r65 declared
    # build_pointer /provenance/build_identity and carried c38e12ba37806f94 there, and c26
    # reported "the local document names no rendering machine" - the row finder's defect one
    # field over, and worse, because the contract provides the mechanism and the check ignored
    # it.
    declared_doc = {"provenance": {"build_identity": "c38e12ba37806f94"},
                    "artefacts": {"a": {"kind": "cost_samples"}}}
    value, where = checks._machine_of(declared_doc, "/provenance/build_identity")
    cases.append(("pointer-declared-and-populated-is-read",
                  value == "c38e12ba37806f94" and where == "/provenance/build_identity",
                  f"{value!r} at {where!r}"))
    empty_doc = {"provenance": {"build_identity": None},
                 "artefacts": {"a": {"kind": "cost_samples"}}}
    value, where = checks._machine_of(empty_doc, "/provenance/build_identity")
    cases.append(("pointer-declared-and-null-names-the-pointer",
                  value is None and "declared" in where
                  and "/provenance/build_identity" in where,
                  f"{value!r} at {where!r}"))
    guessed_doc = {"build": {"identity": "424aaf08a1a1fbff"}}
    value, where = checks._machine_of(guessed_doc, "")
    cases.append(("no-declaration-falls-back-to-the-known-names",
                  value == "424aaf08a1a1fbff" and where == "build.identity",
                  f"{value!r} at {where!r}"))
    # and the declared path is read before a state document that also has rows: that was the
    # second half of the bug, because the pointer belongs to the document the declaration
    # names and resolving it against a state document is how a correct declaration still read
    # as empty
    root = _tempfile.mkdtemp(dir=destination)
    os.makedirs(os.path.join(root, "data"), exist_ok=True)
    with open(os.path.join(root, "data", "audit.json"), "w", encoding="utf-8") as h:
        json.dump({"build": {"identity": "c38e12ba37806f94"},
                   "rows": [{"format": "mp3", "intent": "dub", "status": "verified",
                             "measured_on": "c38e12ba37806f94"}]}, h)
    state_path = os.path.join(root, "state.json")
    with open(state_path, "w", encoding="utf-8") as h:
        json.dump({"rows": [{"format": "mp3", "intent": "dub", "status": "verified",
                             "measured_on": "c38e12ba37806f94"}]}, h)
    ev = {"engine_id": "declared",
          "load": {"root": root},
          "calls": {"manifest": {"value": {"measurement_table": {
                        "path": "data/audit.json", "kind": "packaged",
                        "build_pointer": "/build/identity"}}},
                    "capabilities_live_false": {"value": {
                        "state": {"files": {"measurements": state_path}}}}},
          "state": {}}
    where, host_where, host, rows = checks._measurement_table(ev)
    cases.append(("the-declared-path-is-read-before-a-state-document",
                  where == "data/audit.json" and host == "c38e12ba37806f94"
                  and host_where == "/build/identity" and len(rows) == 1,
                  f"{where!r} {host!r} at {host_where!r}, {len(rows)} row(s)"))

    # c25 requires the declaration rather than checking it when present: an engine that
    # publishes a cost as current claims this machine measured it, and that claim needs a
    # declared place where the machine is named.
    def _c25(declaration):
        root = _tempfile.mkdtemp(dir=destination)
        table = os.path.join(root, "audit.json")
        with open(table, "w", encoding="utf-8") as h:
            json.dump({"build": {"identity": "424aaf08a1a1fbff"},
                       "rows": [{"format": "mp3", "intent": "dub", "status": "verified",
                                 "measured_on": "424aaf08a1a1fbff"}]}, h)
        man = {"measurement_table": declaration} if declaration is not None else {}
        ev = {"engine_id": "undeclared", "load": {"root": root,
                                                  "declared_identity": "424aaf08a1a1fbff"},
              "calls": {"manifest": {"value": man},
                        "capabilities_live_false": {"value": {
                            "state": {"files": {"audit": table}},
                            "costs": [{"format": "mp3", "intent": "dub",
                                       "cost_state": "current",
                                       "cost": {"value": 1.0, "basis": "measured"}}]}}},
              "state": {}}
        check = checks.Check("c25_published_build", "a cost row published as current "
                                                    "belongs to the machine rendering it")
        checks.published_build(ev, {}, check)
        return check

    without = _c25({"path": "audit.json", "kind": "packaged"})
    cases.append(("c25-a-current-cost-needs-a-declared-pointer",
                  without.status == FAIL
                  and any((f.expected or "").startswith("a declared pointer naming where")
                          for f in without.findings),
                  f"c25 {without.status}, "
                  f"{(without.findings[0].expected[:60] if without.findings else 'no finding')}"))
    with_pointer = _c25({"path": "audit.json", "kind": "packaged",
                         "build_pointer": "/build/identity"})
    cases.append(("c25-a-declared-pointer-satisfies-it",
                  not any((f.expected or "").startswith("a declared pointer naming where")
                          for f in with_pointer.findings),
                  f"c25 {with_pointer.status}, "
                  f"{len([f for f in with_pointer.findings if 'declared pointer' in (f.expected or '')])} "
                  f"declaration finding(s)"))

    # c28 identifies the contract text a package ships and compares the fleet.
    def _c28(declared, fleet=None):
        root = _tempfile.mkdtemp(dir=destination)
        body = "# contract\n\nbody text that is the contract\n"
        import hashlib as _h
        digest = _h.sha256(body.rstrip().encode("utf-8")).hexdigest()[:12]
        line = declared(digest) if callable(declared) else declared
        with open(os.path.join(root, "CONTRACT.md"), "w", encoding="utf-8") as h:
            h.write("contract_version: 1.4\n" + (f"contract_text: {line}\n" if line else "")
                    + "\n" + body)
        ev = {"engine_id": "ships-a-contract", "load": {"root": root}}
        check = checks.Check("c28_contract_text", "the contract a package ships is "
                                                  "identified by its own digest")
        checks.contract_text(ev, {"fleet_contract_texts": fleet or {}}, check)
        return check, digest

    one, digest = _c28(lambda d: d)
    cases.append(("c28-a-correct-line-on-one-package-says-the-comparison-did-not-run",
                  one.status != FAIL
                  and any("did not run" in note for note in one.notes),
                  f"c28 {one.status}, {digest}"))
    wrong, _ = _c28("0123456789ab")
    cases.append(("c28-a-line-that-does-not-describe-its-own-text",
                  wrong.status == FAIL
                  and any(f.field == "contract_text" for f in wrong.findings),
                  f"c28 {wrong.status}, "
                  f"{(wrong.findings[0].found[:70] if wrong.findings else 'no finding')}"))
    same, _ = _c28(lambda d: d, {"other": "aaaaaaaaaaaa"})
    cases.append(("c28-two-packages-with-different-text",
                  same.status == FAIL
                  and any("different text" in (f.found or "") for f in same.findings),
                  f"c28 {same.status}, "
                  f"{(same.findings[0].found[:60] if same.findings else 'no finding')}"))

    # c29: a published unit parses into a rate, or the row may not be usable or current
    def _c29(unit, usable=True, state="current"):
        root = _tempfile.mkdtemp(dir=destination)
        man = {"costs": [{"operation": "transform", "usable": usable,
                          "cost_state": state,
                          "cost": {"unit": unit, "value": 10.0, "basis": "measured",
                                   "sample_ref": "state:costs.transform.txt"}}]}
        ev = {"engine_id": "says-ms-per-ten-seconds", "load": {"root": root},
              "calls": {"manifest": {"value": {}},
                        "capabilities_live_false": {"value": man}}}
        check = checks.Check("c29_unit_grammar", "a published unit parses into a rate")
        checks.unit_grammar(ev, {}, check)
        return check

    parses = [("s", True), ("ms", True), ("ms per image", True), ("ms per page", True),
              ("ms per 10 s clip", True), ("ms/10s", False), ("furlongs", False)]
    bad = [(unit, checks.unit_parses(unit)[0]) for unit, want in parses
           if checks.unit_parses(unit)[0] != want]
    cases.append(("c29-the-grammar-parses-what-it-says-and-nothing-else", not bad,
                  f"{len(parses) - len(bad)}/{len(parses)} as expected" +
                  (f", wrong: {bad}" if bad else "")))
    slash = _c29("ms/10s")
    cases.append(("c29-a-usable-row-with-ms-10s-fails",
                  slash.status == FAIL
                  and any("is not a unit token" in (f.found or "")
                          for f in slash.findings),
                  f"c29 {slash.status}, "
                  f"{(slash.findings[0].found[:60] if slash.findings else 'no finding')}"))
    idle = _c29("ms/10s", usable=False, state="unknown")
    cases.append(("c29-the-same-unit-on-a-row-that-publishes-nothing-is-a-note",
                  idle.status != FAIL,
                  f"c29 {idle.status}, {len(idle.findings)} finding(s)"))

    # the closed list must carry every measure and denominator the grammar accepts. The
    # grammar and the list were written independently and overlapped partly, so a unit the
    # grammar accepts could be judged prose by c20 while the row publishing it passed c29.
    # Containment is asserted here, in the direction that matters, so that adding a
    # denominator to the grammar without adding its token fails this self-test before any
    # engine sees the list, and the two cannot drift again.
    contract = checks._free_text_list()
    tokens = contract["tokens"]["values"]
    known = {token.lower() for token in tokens}
    wanted = (list(checks.UNIT_MEASURES) + list(checks.UNIT_DENOMINATORS)
              + list(checks.UNIT_CLIP_TOKENS))
    absent = sorted({token for token in wanted if token.lower() not in known})
    cases.append(("c29-the-closed-list-carries-every-token-the-grammar-accepts",
                  not absent,
                  f"{len(set(wanted)) - len(absent)}/{len(set(wanted))} present, list "
                  f"version {contract.get('version')}"
                  + (f", absent: {absent}" if absent else "")))

    # ...and the assertion that decides whether an engine can satisfy both checks: every
    # string c29 accepts must be a RECORD under the closed list, compared the way c20
    # compares it. A token-presence test with both sides lowercased passed while the two
    # checks disagreed on 'kb per page', because c29 lowercases a unit and c20 does not.
    accepted = []
    for measure in checks.UNIT_MEASURES:
        accepted.append(measure)
        accepted += [f"{measure}/{d}" for d in checks.UNIT_DENOMINATORS]
        accepted += [f"{measure} per {d}" for d in checks.UNIT_DENOMINATORS]
        accepted += [f"{measure} per {n} s {c}" for n in ("10", "30")
                     for c in checks.UNIT_CLIP_TOKENS]
    pool = set(tokens)
    disagree = [unit for unit in accepted
                if checks.unit_parses(unit)[0] and not checks._is_record(unit, pool)]
    cases.append(("c29-every-unit-the-grammar-accepts-is-a-record-under-the-closed-list",
                  not disagree,
                  f"{len(accepted)} form(s) generated from the grammar, "
                  f"{len(disagree)} not a record"
                  + (f": {disagree[:6]}" if disagree else "")))

    # c21's shipped-build leg and c31: the two defects the reviewer found on 1.4.14 - a
    # shipped build compared to nothing, and every other shipped field compared to nothing.
    def _package(shipped_build, answered_build, shipped_extra=None):
        root = _tempfile.mkdtemp(dir=destination)
        doc = {"contract_version": "1.4", "version": "1.0.0", "build": shipped_build,
               "shipped_paths": []}
        if shipped_extra:
            doc.update(shipped_extra)
        with open(os.path.join(root, "manifest.json"), "w", encoding="utf-8") as handle:
            json.dump(doc, handle)
        answered = {"contract_version": "1.4", "version": "1.0.0", "build": answered_build,
                    "shipped_paths": []}
        if shipped_extra:
            answered.update(shipped_extra)
        return root, {"engine_id": "ships-a-manifest", "load": {"root": root},
                      "source": root,
                      "calls": {"manifest": {"value": answered},
                                "capabilities_live_false": {"value": {"costs": []}}}}

    empty_build = "1.0.0+e3b0c44298fc"      # the digest of an empty declared set
    # THE DAY THIS SELF-TEST IS JUDGED AT, FIXED, AND THE FIXTURES BUILT RELATIVE TO IT.
    # The gate forbids a clock in a verdict; its own self-test read the clock and a fixture
    # written with a fixed 2026-12-27 expired on 2026-12-28, turning the signed gate's
    # self-test red everywhere on that day. A date written into a fixture rots by arithmetic
    # nobody re-reads, so no fixture below carries one: they carry offsets from this day.
    selftest_today = datetime.date(2026, 12, 28)

    def _day(offset):
        return (selftest_today + datetime.timedelta(days=offset)).isoformat()

    root, ev = _package("1.0.0+deadbeefcafe", empty_build)
    check = checks.Check("c21_build_identity", "build names the tree it was packed from")
    checks.build_identity(ev, {}, check)
    cases.append(("c21-a-shipped-build-that-is-not-the-tree-fails",
                  check.status == FAIL
                  and any(f.field == "manifest.json.build" for f in check.findings),
                  f"c21 {check.status}, "
                  f"{(check.findings[0].found if check.findings else 'no finding')}"))
    root, ev = _package(empty_build, empty_build)
    check = checks.Check("c21_build_identity", "build names the tree it was packed from")
    checks.build_identity(ev, {}, check)
    cases.append(("c21-a-shipped-build-that-is-the-tree-passes-and-says-so",
                  check.status == PASS
                  and any("produces exactly that" in note for note in check.notes),
                  f"c21 {check.status}, {len(check.notes)} note(s)"))
    root, ev = _package(empty_build, empty_build, {"name": "answered-name"})
    with open(os.path.join(root, "manifest.json"), "w", encoding="utf-8") as handle:
        json.dump({"contract_version": "1.4", "version": "1.0.0", "build": empty_build,
                   "shipped_paths": [], "name": "shipped-name"}, handle)
    check = checks.Check("c31_shipped_manifest", "the manifest answered is the one shipped")
    checks.shipped_manifest_matches(ev, {}, check)
    cases.append(("c31-a-field-that-differs-between-shipped-and-answered-names-it",
                  check.status == FAIL
                  and any(f.field == "manifest.json.name" for f in check.findings),
                  f"c31 {check.status}, "
                  f"{(check.findings[0].found[:50] if check.findings else 'no finding')}"))
    root, ev = _package(empty_build, empty_build)
    check = checks.Check("c31_shipped_manifest", "the manifest answered is the one shipped")
    checks.shipped_manifest_matches(ev, {}, check)
    cases.append(("c31-a-shipped-manifest-that-is-the-answer-passes",
                  check.status == PASS, f"c31 {check.status}"))
    # c31 on a machine that is not the packing machine: the engine says, in its own answer,
    # that its measurement rows are not current here (a build_identity_reason token), and the
    # envelope leaves it derives from that fact - the expiry, the sample sentence, the note -
    # are statements about THIS machine. The shipped manifest is a statement about the packing
    # machine. Comparing them raw called a signed package broken on the first Windows run of
    # this gate, so those leaves are excluded, named with both values, and counted; every
    # other field is still compared, which the second case here proves.
    foreign = {"frame_region": {"values": [
        {"cost": {"expires_at": _day(90), "sample": "median of 3 ok runs: 12.5 ms"}}]},
        "measurement_table": {"build_identity_reason": "binary_missing"}}
    root, ev = _package(empty_build, empty_build, foreign)
    with open(os.path.join(root, "manifest.json"), "w", encoding="utf-8") as handle:
        json.dump({"contract_version": "1.4", "version": "1.0.0", "build": empty_build,
                   "shipped_paths": [],
                   "frame_region": {"values": [
                       {"cost": {"expires_at": _day(30), "sample": "one pass: 11.9 ms"}}]},
                   "measurement_table": {"build_identity_reason": "binary_missing"}}, handle)
    check = checks.Check("c31_shipped_manifest", "the manifest answered is the one shipped")
    checks.shipped_manifest_matches(ev, {}, check, today=selftest_today.isoformat())
    cases.append(("c31-a-foreign-machine-s-envelope-is-excluded-and-counted",
                  check.status == PASS
                  and any("excluded as machine-relative" in note for note in check.notes)
                  and any("2 excluded as machine-relative" in note for note in check.notes),
                  f"c31 {check.status}, {len(check.findings)} finding(s), "
                  f"{[n[:60] for n in check.notes][:2]}"))
    stale_root = _tempfile.mkdtemp(dir=destination)
    with open(os.path.join(stale_root, "manifest.json"), "w", encoding="utf-8") as handle:
        json.dump({"contract_version": "1.4", "version": "1.0.0", "build": empty_build,
                   "shipped_paths": [], "name": "shipped-name",
                   "frame_region": {"values": [{"cost": {
                       "expires_at": _day(-1), "sample": "one pass: 11.9 ms"}}]},
                   "measurement_table": {"build_identity_reason": "binary_missing"}}, handle)
    stale_ev = {"engine_id": "ships-a-manifest", "load": {"root": stale_root},
                "source": stale_root,
                "calls": {"manifest": {"value": {
                    "contract_version": "1.4", "version": "1.0.0", "build": empty_build,
                    "shipped_paths": [], "name": "answered-name",
                    "frame_region": {"values": [{"cost": {
                        "expires_at": _day(-1), "sample": "one pass: 11.9 ms"}}]},
                    "measurement_table": {"build_identity_reason": "binary_missing"}}}}}
    check = checks.Check("c31_shipped_manifest", "the manifest answered is the one shipped")
    checks.shipped_manifest_matches(stale_ev, {}, check, today=selftest_today.isoformat())
    cases.append(("c31-a-stale-field-still-fails-on-a-foreign-machine",
                  check.status == FAIL
                  and any(f.field == "manifest.json.name" for f in check.findings)
                  and not any(f.field.endswith("expires_at") for f in check.findings),
                  f"c31 {check.status}, "
                  f"{[f.field for f in check.findings][:3]}"))
    # and the case nobody had tested: a clock-derived leaf with no day to pin. It must not be
    # compared at the runner's date - a correct package would red from the second day - and it
    # must not be silently passed either, so it is excluded as undatable, named, and counted.
    # a machine-relative leaf can be stale by its OWN terms: an expiry that has passed on
    # every machine, and a sample naming a record the package does not carry. The partition
    # is by leaf name, so without these two the check would pass a shipped value that is
    # wrong everywhere.
    # THE PROOF THE FIX ASKS FOR, IN ONE TEST: the same question of the same bytes at three
    # todays, one before the judged day, one on it, and one well after. The fixture is built
    # relative to the day it is judged at, which is the whole point - a fixture with a fixed
    # date in it rots the moment that date passes, and that is what turned this self-test red
    # everywhere on 2026-12-28. If these three disagree, the fix has demonstrated nothing
    # about the class of defect it was written for.
    three = []
    for offset in (-400, 0, 400):
        day = (selftest_today + datetime.timedelta(days=offset)).isoformat()

        def _relative(base, days):
            return (datetime.date.fromisoformat(base) + datetime.timedelta(days=days)).isoformat()

        answered_extra = {"frame_region": {"values": [
            {"cost": {"expires_at": _relative(day, 90),
                      "sample": "median of 3 ok runs: 12.5 ms"}}]},
            "measurement_table": {"build_identity_reason": "binary_missing"}}
        shipped_extra = {"frame_region": {"values": [
            {"cost": {"expires_at": _relative(day, 30),
                      "sample": "one pass: 11.9 ms"}}]},
            "measurement_table": {"build_identity_reason": "binary_missing"}}
        probe_root, probe_ev = _package(empty_build, empty_build, answered_extra)
        with open(os.path.join(probe_root, "manifest.json"), "w", encoding="utf-8") as handle:
            doc = {"contract_version": "1.4", "version": "1.0.0", "build": empty_build,
                   "shipped_paths": []}
            doc.update(shipped_extra)
            json.dump(doc, handle)
        probe_check = checks.Check("c31_shipped_manifest",
                                   "the manifest answered is the one shipped")
        checks.shipped_manifest_matches(probe_ev, {}, probe_check, today=day)
        three.append((probe_check.status, len(probe_check.findings)))
    cases.append(("c31-the-same-bytes-answer-the-same-at-three-todays",
                  len(set(three)) == 1 and three[0][0] == PASS,
                  f"{three} at offsets -400, 0, +400 from {selftest_today.isoformat()}"))

    stale_root = _tempfile.mkdtemp(dir=destination)
    with open(os.path.join(stale_root, "manifest.json"), "w", encoding="utf-8") as handle:
        json.dump({"contract_version": "1.4", "version": "1.0.0", "build": empty_build,
                   "shipped_paths": [],
                   "frame_region": {"values": [{"cost": {"expires_at": _day(-365)}}]},
                   "measurement_table": {"build_identity_reason": "binary_missing"}}, handle)
    stale_ev = {"engine_id": "ships-a-manifest", "load": {"root": stale_root},
                "source": stale_root,
                "calls": {"manifest": {"value": {
                    "contract_version": "1.4", "version": "1.0.0", "build": empty_build,
                    "shipped_paths": [],
                    "frame_region": {"values": [{"cost": {"expires_at": _day(-30)}}]},
                    "measurement_table": {"build_identity_reason": "binary_missing"}}}}}
    check = checks.Check("c31_shipped_manifest", "the manifest answered is the one shipped")
    checks.shipped_manifest_matches(stale_ev, {}, check, today=selftest_today.isoformat())
    cases.append(("c31-a-shipped-date-that-expired-everywhere-fails-on-a-foreign-machine",
                  check.status == FAIL
                  and any(f.field.endswith("expires_at") for f in check.findings),
                  f"c31 {check.status}, "
                  f"{(check.findings[0].found[:90] if check.findings else 'no finding')}"))
    sample_root = _tempfile.mkdtemp(dir=destination)
    with open(os.path.join(sample_root, "manifest.json"), "w", encoding="utf-8") as handle:
        json.dump({"contract_version": "1.4", "version": "1.0.0", "build": empty_build,
                   "shipped_paths": [],
                   "frame_region": {"values": [{"cost": {
                       "sample": "median of 3 ok runs: 12.5 ms",
                       "sample_ref": "file:measurements.json#cost.gone"}}]},
                   "measurement_table": {"build_identity_reason": "binary_missing"}}, handle)
    sample_ev = {"engine_id": "ships-a-manifest", "load": {"root": sample_root},
                 "source": sample_root,
                 "calls": {"manifest": {"value": {
                     "contract_version": "1.4", "version": "1.0.0", "build": empty_build,
                     "shipped_paths": [],
                     "frame_region": {"values": [{"cost": {
                         "sample": "median of 3 ok runs: 11.1 ms",
                         "sample_ref": "file:measurements.json#cost.gone"}}]},
                     "measurement_table": {"build_identity_reason": "binary_missing"}}}}}
    check = checks.Check("c31_shipped_manifest", "the manifest answered is the one shipped")
    checks.shipped_manifest_matches(sample_ev, {}, check)
    # the shapes a measurement file can keep its records in. Each of these is a CORRECT
    # package whose sample_ref resolves, and every one of them was red by an earlier version
    # of this rule: the rule now searches every shape and answers "unknown" rather than
    # "absent" when it does not recognise one, because an unknown shape is not evidence of
    # staleness.
    _shape_cases = (
        ("a-record-nested-two-levels-down", {"a": {"b": {"rec-1": {}}}}, "#rec-1"),
        ("an-id-in-a-field-not-called-id", {"records": [{"name": "rec-1"}]}, "#rec-1"),
        ("a-capitalised-records-key", {"Records": [{"id": "rec-1"}]}, "#rec-1"),
        ("a-list-of-records-with-integer-ids", {"records": [{"id": 1}]}, "#1"),
        ("a-document-carrying-both-shapes", {"records": [{"id": "other"}], "rec-1": {"v": 1}},
         "#rec-1"),
        ("a-bare-list-of-records", [{"id": "rec-1"}], "#rec-1"),
        ("records-as-a-dict-keyed-by-id", {"records": {"rec-1": {"v": 1}}}, "#rec-1"),
        ("a-flat-dotted-key", {"rec.1": {"v": 1}}, "#rec.1"),
    )
    for _label, _doc, _frag in _shape_cases:
        _root = _tempfile.mkdtemp(dir=destination)
        with open(os.path.join(_root, "measurements.json"), "w", encoding="utf-8") as _h:
            json.dump(_doc, _h)
        _ref = "file:measurements.json" + _frag
        _shipped = {"contract_version": "1.4", "version": "1.0.0", "build": empty_build,
                    "shipped_paths": [], "frame_region": {"values": [{"cost": {
                        "sample": "median of 3 ok runs: 12.5 ms", "sample_ref": _ref}}]},
                    "measurement_table": {"build_identity_reason": "binary_missing"}}
        _answered = {"contract_version": "1.4", "version": "1.0.0", "build": empty_build,
                     "shipped_paths": [], "frame_region": {"values": [{"cost": {
                         "sample": "median of 3 ok runs: 11.1 ms", "sample_ref": _ref}}]},
                     "measurement_table": {"build_identity_reason": "binary_missing"}}
        with open(os.path.join(_root, "manifest.json"), "w", encoding="utf-8") as _h:
            json.dump(_shipped, _h)
        _ev = {"engine_id": "ships-a-manifest", "load": {"root": _root}, "source": _root,
               "calls": {"manifest": {"value": _answered}}}
        check = checks.Check("c31_shipped_manifest", "the manifest answered is the one shipped")
        checks.shipped_manifest_matches(_ev, {}, check)
        cases.append((f"c31-a-sample-ref-that-resolves-in-{_label}-is-not-stale",
                      check.status == PASS,
                      f"c31 {check.status}, "
                      f"{[f.field for f in check.findings][:2]}"))
    _unknown_root = _tempfile.mkdtemp(dir=destination)
    with open(os.path.join(_unknown_root, "measurements.json"), "w", encoding="utf-8") as _h:
        _h.write('"just a string"\n')   # valid JSON, and a shape no rule recognises
    _unknown_shipped = {"contract_version": "1.4", "version": "1.0.0", "build": empty_build,
                        "shipped_paths": [], "frame_region": {"values": [{"cost": {
                            "sample": "median of 3 ok runs: 12.5 ms",
                            "sample_ref": "file:measurements.json#cost.read"}}]},
                        "measurement_table": {"build_identity_reason": "binary_missing"}}
    _unknown_answered = dict(_unknown_shipped, frame_region={"values": [{"cost": {
        "sample": "median of 3 ok runs: 11.1 ms",
        "sample_ref": "file:measurements.json#cost.read"}}]})
    with open(os.path.join(_unknown_root, "manifest.json"), "w", encoding="utf-8") as _h:
        json.dump(_unknown_shipped, _h)
    check = checks.Check("c31_shipped_manifest", "the manifest answered is the one shipped")
    checks.shipped_manifest_matches({"engine_id": "ships-a-manifest",
                                     "load": {"root": _unknown_root}, "source": _unknown_root,
                                     "calls": {"manifest": {"value": _unknown_answered}}},
                                    {}, check)
    cases.append(("c31-a-shape-the-rule-cannot-read-is-counted-and-named-not-silent",
                  check.status == PASS
                  and any("could not check staleness" in note for note in check.notes)
                  and any("1 sample_ref(s) could not be checked at all" in note
                          for note in check.notes),
                  f"c31 {check.status}, {[n[:70] for n in check.notes][:2]}"))
    _root = _tempfile.mkdtemp(dir=destination)
    with open(os.path.join(_root, "measurements.json"), "w", encoding="utf-8") as _h:
        json.dump({"records": [{"id": "other"}]}, _h)
    _shipped = {"contract_version": "1.4", "version": "1.0.0", "build": empty_build,
                "shipped_paths": [], "frame_region": {"values": [{"cost": {
                    "sample": "median of 3 ok runs: 12.5 ms",
                    "sample_ref": "file:measurements.json#cost.gone"}}]},
                "measurement_table": {"build_identity_reason": "binary_missing"}}
    _answered = dict(_shipped, frame_region={"values": [{"cost": {
        "sample": "median of 3 ok runs: 11.1 ms",
        "sample_ref": "file:measurements.json#cost.gone"}}]})
    with open(os.path.join(_root, "manifest.json"), "w", encoding="utf-8") as _h:
        json.dump(_shipped, _h)
    check = checks.Check("c31_shipped_manifest", "the manifest answered is the one shipped")
    checks.shipped_manifest_matches({"engine_id": "ships-a-manifest", "load": {"root": _root},
                                     "source": _root,
                                     "calls": {"manifest": {"value": _answered}}}, {}, check)
    cases.append(("c31-a-sample-ref-that-names-no-record-in-any-shape-fails",
                  check.status == FAIL
                  and any(f.field.endswith(".sample") for f in check.findings),
                  f"c31 {check.status}, "
                  f"{(check.findings[0].found[:90] if check.findings else 'no finding')}"))
    cases.append(("c31-a-shipped-sample-naming-a-record-the-package-lacks-fails",
                  check.status == FAIL
                  and any(f.field.endswith(".sample") for f in check.findings),
                  f"c31 {check.status}, "
                  f"{(check.findings[0].found[:90] if check.findings else 'no finding')}"))
    root = _tempfile.mkdtemp(dir=destination)
    shipped_doc = {"contract_version": "1.4", "version": "1.0.0", "build": empty_build,
                   "shipped_paths": [],
                   "frame_region": {"values": [{"cost": {"expires_at": _day(30)}}]}}
    answered_doc = {"contract_version": "1.4", "version": "1.0.0", "build": empty_build,
                    "shipped_paths": [],
                    "frame_region": {"values": [{"cost": {"expires_at": _day(90)}}]}}
    with open(os.path.join(root, "manifest.json"), "w", encoding="utf-8") as handle:
        json.dump(shipped_doc, handle)
    ev = {"engine_id": "ships-a-manifest", "load": {"root": root}, "source": root,
          "calls": {"manifest": {"value": answered_doc}}}
    check = checks.Check("c31_shipped_manifest", "the manifest answered is the one shipped")
    checks.shipped_manifest_matches(ev, {}, check, today=selftest_today.isoformat())
    cases.append(("c31-a-clock-derived-leaf-with-no-pinned-day-is-excluded-as-undatable",
                  check.status == PASS
                  and any("excluded as undatable" in note for note in check.notes)
                  and any("1 excluded as undatable" in note for note in check.notes),
                  f"c31 {check.status}, {[n[:70] for n in check.notes][:2]}"))

    # the c30 flip, machine-checked rather than written: c30 is advisory only while the
    # gate's own list is the version at which it went advisory. The next bump of that
    # version fails this assertion, which forces the question instead of relying on someone
    # rereading the ADVISORY comment. R30 in RULES.md is the prose half of the same rule.
    C30_ADVISORY_LIST_VERSION = "1.3"
    list_version = checks._free_text_list().get("version")
    # c30 is hard now: the flip was wired by taking it out of ADVISORY, so this asserts the
    # state rather than a version match. If someone puts it back, this says so.
    cases.append(("c30-is-hard-not-advisory",
                  "c30_free_text_copy" not in checks.ADVISORY,
                  f"list {list_version}, c30 advisory "
                  f"{'c30_free_text_copy' in checks.ADVISORY}"))

    # c30: a package's copy of the closed list is the gate's list
    def _c30(mutate=None, ships=True):
        root = _tempfile.mkdtemp(dir=destination)
        gate = checks._free_text_list()
        copy = json.loads(json.dumps(gate))
        if mutate:
            mutate(copy)
        if ships:
            os.makedirs(os.path.join(root, "docs"), exist_ok=True)
            with open(os.path.join(root, "docs", "contract-free-text.json"), "w",
                      encoding="utf-8") as handle:
                json.dump(copy, handle)
        ev = {"engine_id": "ships-a-copy", "load": {"root": root},
              "calls": {"manifest": {"value": {"contract_version": "1.4"}}}}
        check = checks.Check("c30_free_text_copy", "a package's copy is the gate's list")
        checks.free_text_copy(ev, {}, check)
        return check

    same = _c30()
    cases.append(("c30-a-copy-that-is-the-gate-s-list-passes-and-says-so",
                  same.status == PASS
                  and any("is the gate's list" in note for note in same.notes),
                  f"c30 {same.status}, {len(same.notes)} note(s)"))
    dropped = _c30(lambda c: c["tokens"]["values"].remove("image"))
    cases.append(("c30-a-copy-missing-a-grammar-token-names-it",
                  dropped.status == FAIL
                  and any("image" in (f.found or "") for f in dropped.findings),
                  f"c30 {dropped.status}, "
                  f"{(dropped.findings[0].found[:60] if dropped.findings else 'no finding')}"))
    old_version = _c30(lambda c: c.__setitem__("version", "1.1"))
    cases.append(("c30-a-copy-at-an-older-list-version-fails",
                  old_version.status == FAIL
                  and any(f.field.endswith(".version") for f in old_version.findings),
                  f"c30 {old_version.status}, "
                  f"{(old_version.findings[0].found if old_version.findings else 'no finding')}"))
    none = _c30(ships=False)
    cases.append(("c30-a-package-with-no-copy-is-not-applicable-and-not-a-pass",
                  none.status == "not_applicable",
                  f"c30 {none.status}"))

    for name, ok, detail in cases:
        print(f"  {name:<52}{'yes' if ok else 'NO'}   {detail}")
        ok_all = ok_all and ok
    return ok_all, [{"case": name, "ok": bool(ok), "detail": detail}
                    for name, ok, detail in cases]


def record_header(version: str, generated_at: str, data: dict) -> list:
    """The header of the self-test record, written from the tree rather than by the packer.

    The packer used to write these lines, which made "produced from this tree" true of the
    case list and false of the sentence summarising it: the strings below existed in no file
    a holder of the archive has, so nobody holding the archive could regenerate the record
    and nobody could catch a wrong summary by running anything. A record whose summary is
    written by a tool outside the archive is a record that only its builder can check.

    The counts, stated so that a reader cannot take one for the other: the headline is the
    run's own count, which is the INLINE ASSERTIONS. The fixture rows are listed beside it
    and are not included in that number - 1.4.19's first header said the total "includes
    both", which was false about two numbers that were each right.
    """
    cases = data.get("cases") or []
    assertions = data.get("assertions") or []
    not_exercised = [row.get("case") for row in cases if not row.get("ok")]
    lines = [f"conformance gate {version} self-test",
             f"generated_at: {generated_at}",
             f"cases: {len(assertions)}   cases_ok: "
             f"{sum(1 for a in assertions if a.get('ok'))}   "
             f"cases_not_exercised: {len(not_exercised)}",
             f"fixture_cases: {len(cases)}   inline_assertions: {len(assertions)}",
             "the run's own count above is the inline assertions; the fixture rows are "
             "listed separately and are not part of it"]
    if not_exercised:
        lines.append("not exercised: " + ", ".join(str(c) for c in not_exercised))
    lines.append("fixtures: <path>/gate-fixtures (every machine path in this file is a "
                 "shape: the last two components under <path>)")
    return lines


def shape_paths(text: str) -> str:
    """Every absolute machine path in the record becomes a shape.

    A record travels inside the archive and is read on machines that are not this one, so a
    temp directory name in it is a fact about the box that built the cut and not about the
    gate. The packer used to do this to a record it had written itself; now the tree writes
    the record, so the tree shapes the paths - which also keeps the record reproducible,
    because a holder running the same command gets the same shapes.
    """
    import re
    pattern = re.compile(r"(?<![\w/])/(?:[\w.\-]+/)+[\w.\-]+")

    def shape(match):
        parts = [part for part in match.group(0).split("/") if part]
        return "<path>/" + "/".join(parts[-2:]) if len(parts) >= 2 else match.group(0)

    return pattern.sub(shape, text)


def record_stamp(root: str) -> str:
    """The day the record says it was generated.

    Read from the tree when the tree carries one, so that a holder of the archive can
    regenerate the record and get the same bytes back; the clock otherwise, which is what a
    tree that has never been packed gets.
    """
    import datetime
    path = os.path.join(root, "record-stamp.txt")
    try:
        with open(path, encoding="utf-8") as handle:
            stamp = handle.read().strip()
        if stamp:
            return stamp
    except OSError:
        pass
    return datetime.datetime.now(datetime.timezone.utc).replace(
        microsecond=0).isoformat()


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
    # the advisory contract: a failing advisory check reports and does not move the
    # verdict. An advisory check that quietly turns a run red is the failure mode the
    # word exists to prevent, so the non-effect is pinned here and not only described
    advisory = runner.run_gate(
        [{"id": "c23", "path": os.path.join(destination,
                                            "c23-window-wider-than-declared")}],
        absent=[], allow_network=False, probe_timeout=300,
        contract_versions=list(spec.SUPPORTED_CONTRACT_VERSIONS),
        implemented_version=spec.SUPPORTED_CONTRACT_VERSIONS[-1])
    advisory_data = advisory.to_dict()
    advisory_findings = [f for check in advisory.engines[0].checks
                         if check.id == "c23_refresh_window" for f in check.findings]
    cases.append({"id": "c23-advisory-does-not-move-the-verdict",
                  "path": os.path.join(destination, "c23-window-wider-than-declared"),
                  "check": None,
                  "expect_advisory": {"verdict": "pass", "advisory_failures": 1,
                                      "findings": len(advisory_findings)},
                  "note": "a failing advisory check reports its finding and leaves "
                          "the verdict alone"})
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
        advisory_expected = case.get("expect_advisory")
        if advisory_expected:
            summary = report.to_dict()["summary"]
            got = {"verdict": summary["verdict"],
                   "advisory_failures": summary.get("advisory_failures"),
                   "findings": len([f for check in report.engines[0].checks
                                    if check.id == "c23_refresh_window"
                                    for f in check.findings])}
            ok = got == advisory_expected
            if not ok:
                print(f"{case['id']}: the advisory check moved something it must not: "
                      f"expected {advisory_expected}, got {got}")
        elif expected is None:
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
                want = ("N/A" if check["status"] == "not_applicable"
                        or (check["status"] == "pass"
                            and not check.get("applicable", True))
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
    ok_all, assertions = _set_cases(destination, ok_all)
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as handle:
            # the inline assertions are cases too: they are printed above and they decide
            # ok_all, so a record carrying only the fixture rows states a case count that
            # does not cover its own table. They go in the json with their verdicts, and
            # the generator's header counts both.
            json.dump({"cases": rows, "assertions": assertions, "all_ok": ok_all},
                      handle, indent=1, ensure_ascii=False)
    print("")
    print(f"assertions: {len(assertions)} cases, "
          f"{len([a for a in assertions if a['ok']])} ok")
    print("result:", "every check was seen to fail on its own variant"
          if ok_all else "SOME CASES DID NOT BEHAVE AS EXPECTED")
    if not args.keep:
        shutil.rmtree(destination, ignore_errors=True)
    return 0 if ok_all else 1
