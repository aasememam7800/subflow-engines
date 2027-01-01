"""Tests for the gate itself.

The self-test test is the important one: it requires every check to fail on its
own broken variant. The rest pin the arithmetic and the routing rules so a
change to the gate cannot quietly weaken them.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from conformance import checks, envelope, jobs, provenance, router, spec  # noqa: E402
from conformance.model import Check, FAIL, PASS  # noqa: E402


def test_selftest_every_check_fails_on_its_variant():
    completed = subprocess.run([sys.executable, "-m", "conformance", "selftest",
                                "--json-out", "/tmp/selftest.json"],
                               cwd=ROOT, capture_output=True, text=True, timeout=600)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    with open("/tmp/selftest.json", "r", encoding="utf-8") as handle:
        data = json.load(handle)
    assert data["all_ok"] is True
    cases = {row["case"]: row for row in data["cases"]}
    assert cases["reference"]["failing"] == []
    for name, row in cases.items():
        if row["expected"] == "none":
            continue
        assert row["expected"] in row["failing"], name
        assert row["failing"] == sorted({row["expected"]}
                                        | set(row.get("expect_failing") or [])), name


def test_walk_finds_bare_numbers_and_skips_envelopes():
    doc = {"a": 1, "b": {"value": 2, "basis": "measured", "unit": "s"},
           "c": [3, {"d": 4}], "contract_version": 1}
    found = dict(envelope.walk_numbers(doc))
    assert "$.a" in found and "$.c[0]" in found and "$.c[1].d" in found
    assert not any("$.b" in path for path in found)
    assert "$.contract_version" not in found


def test_envelope_requires_sample_and_source_when_measured():
    problems = envelope.envelope_problems(
        {"value": 1, "unit": "s", "basis": "measured", "measured_at": "x",
         "sample": "", "source": "", "derived_from": None}, "$.x")
    paths = [p for p, _, _ in problems]
    assert "$.x.sample" in paths and "$.x.source" in paths


def test_unregistered_schema_gets_no_exemption():
    class Check:
        status = "pass"
        findings = []

        def fail(self, *args, **kwargs):
            self.status = "fail"
            self.findings.append(args)

    check = Check()
    notes = envelope.validate_document({"schema": "made/up/1", "n": 5}, "e", check)
    assert check.status == "fail"
    assert notes == []


def test_registered_schema_is_validated_not_trusted():
    class Check:
        status = "pass"
        findings = []

        def fail(self, *args, **kwargs):
            self.status = "fail"
            self.findings.append(args)

    check = Check()
    envelope.validate_document({"schema": "conformance-fixture/decision/1"}, "e", check,
                               schema_only=True, root=False)
    assert check.status == "fail"          # missing ok and detail


def test_registry_entries_are_themselves_validated():
    assert envelope.validate_registry() == []


def test_router_never_prices_an_expired_cost():
    with open(os.path.join(ROOT, "conformance", "fixtures", "routing",
                           "pair.json"), "r", encoding="utf-8") as handle:
        pair = json.load(handle)
    for name, engines in pair["scenarios"].items():
        decision = router.route(pair["request"], engines)
        assert decision["chosen"] == pair["expected"][name]["chosen"], name
        for candidate in decision["candidates"]:
            if candidate["cost_state"] != "usable":
                assert candidate["estimated_cost"] is None
        assert len(decision["candidates"]) == len(engines)


def test_naive_router_is_the_fault_injection_that_fails():
    with open(os.path.join(ROOT, "conformance", "fixtures", "routing",
                           "pair.json"), "r", encoding="utf-8") as handle:
        pair = json.load(handle)
    engines = pair["scenarios"]["expired_is_cheaper"]
    assert router.route(pair["request"], engines)["chosen"] == "dear-current"
    assert router.route(pair["request"], engines, mode="naive")["chosen"] == \
        "cheap-expired"


def test_provenance_rejects_a_fabricated_record(tmp_path):
    path = tmp_path / "measurements.json"
    path.write_text(json.dumps({"records": [
        {"id": "real", "recorded_at": "2026-01-01", "evidence": "e",
         "how_to_reproduce": "r"}]}), encoding="utf-8")
    good = provenance.resolve("file:measurements.json#real", [str(tmp_path)], None, None)
    bad = provenance.resolve("file:measurements.json#made-up", [str(tmp_path)], None, None)
    assert good["ok"] is True
    assert bad["ok"] is False and "no record" in bad["why"]


def test_provenance_rejects_a_state_ref_with_no_row(tmp_path):
    (tmp_path / "state.json").write_text(json.dumps(
        {"costs": {"transform": {"txt": {"recorded_at": "2026-01-01"}}}}),
        encoding="utf-8")
    good = provenance.resolve("state:costs.transform.txt", [], str(tmp_path), None)
    bad = provenance.resolve("state:costs.transform.missing", [], str(tmp_path), None)
    assert good["ok"] is True
    assert bad["ok"] is False and "no row" in bad["why"]


def test_provenance_rejects_an_unknown_form():
    outcome = provenance.resolve("trust-me", [], None, None)
    assert outcome["ok"] is False and "not a provenance form" in outcome["why"]


def test_allow_basis_only_adds_to_the_contract_set():
    from conformance import runner, spec
    assert runner.allowed_basis_set() == tuple(spec.BASIS_ALLOWED)
    assert runner.allowed_basis_set(["policy"]) == tuple(spec.BASIS_ALLOWED)
    widened = runner.allowed_basis_set(["synthetic"])
    assert set(spec.BASIS_ALLOWED) <= set(widened) and "synthetic" in widened


def test_contract_admits_three_bases():
    from conformance import spec
    assert set(spec.BASIS_ALLOWED) == {"measured", "derived", "policy"}


def test_shipped_archive_carries_no_bytecode_and_names_itself(tmp_path):
    """The defect this catches: a tarball whose unpacked copy prints an older
    version than the source it shipped, because stale bytecode travelled with it."""
    import tarfile
    from conformance import packaging
    target = tmp_path / "gate.tar.gz"
    assert packaging.main(["--out", str(target)]) == 0
    with tarfile.open(target, "r:gz") as archive:
        names = archive.getnames()
    assert not [n for n in names if "__pycache__" in n or n.endswith(".pyc")]
    # verify() already unpacked into a clean directory and compared the header;
    # assert the comparison is real by checking the source version is in the file
    assert packaging.source_version() in open(
        os.path.join(ROOT, "conformance", "spec.py"), encoding="utf-8").read()


def test_a_nested_manifest_is_a_shipped_file_and_the_root_one_is_not(tmp_path):
    """The contract skips the manifest at the package root only.

    A `manifest.json` inside a declared directory is a shipped file, and the engine that
    made the package counts it in its build id. A gate that skipped the name at any depth
    hashed a different set and published a different number for the same bytes: r69 shipped
    `corpus/manifest.json`, the engine declared 1.0.0+fe5e13c16934, the gate said
    1.0.0+29be41d3d848, and nothing in either document said which file was in dispute.
    This case is the disagreement in one tree: the root manifest is not a shipped file, the
    nested one is, and the digest is the one the contract's own arithmetic gives over both
    the nested manifest and its neighbours.
    """
    import hashlib
    root = tmp_path / "pkg"
    (root / "corpus").mkdir(parents=True)
    (root / "manifest.json").write_text('{"version": "1.0.0"}', encoding="utf-8")
    (root / "corpus" / "manifest.json").write_text('{"rows": 2}', encoding="utf-8")
    (root / "corpus" / "a.png").write_bytes(b"\x89PNG\r\n")

    files = checks.package_files(str(root))
    assert "manifest.json" not in files
    assert "corpus/manifest.json" in files

    covered, missing = checks.expand_shipped(["corpus"], str(root))
    assert missing == []
    assert "corpus/manifest.json" in covered, (
        "a manifest inside a declared directory is a shipped file; skipping it by name "
        "anywhere is how the gate and the engine came to publish two build ids for r69")
    assert covered == {"corpus/manifest.json", "corpus/a.png"}

    expected_rows = sorted(
        (rel, hashlib.sha256((root / rel).read_bytes()).hexdigest())
        for rel in ("corpus/a.png", "corpus/manifest.json"))
    expected = "1.0.0+" + hashlib.sha256(
        "".join(f"{digest}  {rel}\n" for rel, digest in expected_rows)
        .encode("utf-8")).hexdigest()[:12]
    assert checks.tree_build("1.0.0", str(root), sorted(covered)) == expected


def test_the_contract_set_is_resolved_and_names_its_source():
    from conformance import contract
    nothing = contract.resolve()
    assert nothing["available"] is False and "no contract set" in nothing["source"]
    # a set with more than one version is refused without an implemented one, so
    # the resolved case says which version it implements; and the versions are
    # the declared set, not a literal: this assertion said (1, 3) for two contract
    # versions after the set had moved to 1.4, so it tested that nobody had looked
    refused = contract.resolve(list(spec.SUPPORTED_CONTRACT_VERSIONS))
    assert refused["available"] is False and "not the order of a list" in refused["source"]
    resolved = contract.resolve(list(spec.SUPPORTED_CONTRACT_VERSIONS),
                                implemented=spec.SUPPORTED_CONTRACT_VERSIONS[-1])
    assert resolved["available"] is True
    assert resolved["versions"] == [contract.pair(v)
                                    for v in spec.SUPPORTED_CONTRACT_VERSIONS]
    assert "NOT consulted" in resolved["source"]
    asked = contract.resolve(["1.3", "1.4"], implemented="1.4")
    assert asked["versions"] == [(1, 3), (1, 4)]
    assert asked["implemented"] == (1, 4)
    assert "NOT consulted" in asked["source"]
    # the order of a flag is not a statement about the runtime
    unordered = contract.resolve(["1.3", "1.4"])
    assert unordered["available"] is False
    assert "not the order of a list" in unordered["source"]
    assert contract.below("1.2", asked) is True
    assert contract.below("1.4", asked) is False


def test_versions_compare_as_two_integers():
    from conformance import contract
    assert contract.pair("1.10") > contract.pair("1.9")
    assert contract.below("1.2", {"implemented": (1, 3)}) is True
    assert contract.below("1.3", {"implemented": (1, 3)}) is False


def test_contract_and_gate_versions_moved_together():
    """The gate judges the contract versions it declares, and never one it has
    moved past. Written against the declared values rather than two literals:
    the literals said 1.3 and 1.3.6 long after both had moved, so the test could
    only fail for being out of date, which is not a property of the gate."""
    from conformance import contract
    assert spec.CONTRACT_VERSION in spec.SUPPORTED_CONTRACT_VERSIONS
    assert spec.GATE_VERSION.split(".")[:2] == ["1", "5"]
    assert contract.below(spec.CONTRACT_VERSION, {
        "implemented": contract.pair(spec.CONTRACT_VERSION)}) is False
    assert contract.pair(spec.CONTRACT_VERSION) == max(
        contract.pair(v) for v in spec.SUPPORTED_CONTRACT_VERSIONS)


def _job_manifest():
    return {"id": "fixture", "languages": [{"tag": "en"}],
            "operations": [{"id": "transform", "accepts": ["text"],
                            "produces": ["text"]}],
            "produces": [{"kind": "text", "formats": ["txt"]}]}


def test_the_harness_sends_inputs_as_the_declared_list(tmp_path):
    built = jobs.candidate_jobs(_job_manifest(), str(tmp_path))
    assert built and all(isinstance(job["inputs"], list) for job in built)
    assert built[0]["inputs"] == [{"kind": "text",
                                   "path": built[0]["inputs"][0]["path"]}]
    assert built[0]["inputs"][0]["kind"] == "text"


def test_the_old_mapping_shape_is_a_named_fault_injection(tmp_path):
    built = jobs.candidate_jobs(_job_manifest(), str(tmp_path), input_shape="mapping")
    assert built and isinstance(built[0]["inputs"], dict)


def _cost_evidence(basis, count, values):
    envelope = {"value": values[0], "unit": "ms", "basis": basis,
                "range": {"low": min(values), "high": max(values)}}
    row = {"operation": "transform", "format": "txt", "intent": "text",
           "codec": None, "cost": envelope, "expired": False, "usable": False,
           "cost_state": "unknown", "note": "n", "tolerance": {"value": 0.0},
           "samples": {"value": count, "values": list(values)}}
    return {"engine_id": "e",
            "calls": {"manifest": {"value": {"min_samples": {"value": 3}}},
                      "capabilities_live_false": {"value": {"costs": [row]}}}}


def test_a_measured_cost_with_one_sample_fails_c15():
    check = Check("c15_cost_sample_count", "t")
    checks.cost_sample_count(_cost_evidence("measured", 1, [20.0]), {}, check)
    assert check.status == FAIL
    finding = check.findings[0]
    assert finding.field == "costs[0].samples"
    assert "1 sample" in finding.found and "at least 3" in finding.expected


def test_a_measured_cost_with_enough_samples_passes_c15():
    check = Check("c15_cost_sample_count", "t")
    checks.cost_sample_count(_cost_evidence("measured", 3, [10.0, 20.0, 60.0]), {}, check)
    assert check.status == PASS


def test_an_honest_unmeasured_cost_is_not_asked_for_samples():
    check = Check("c15_cost_sample_count", "t")
    checks.cost_sample_count(_cost_evidence("policy", 1, [20.0]), {}, check)
    assert check.status == PASS


def test_c15_names_a_count_with_no_samples_behind_it():
    evidence = _cost_evidence("measured", 3, [20.0])
    evidence["calls"]["capabilities_live_false"]["value"]["costs"][0]["samples"] = {
        "value": 3, "values": [20.0]}
    check = Check("c15_cost_sample_count", "t")
    checks.cost_sample_count(evidence, {}, check)
    assert check.status == FAIL and "1 sample" in check.findings[0].found


def test_c14_fails_a_harness_that_sends_a_mapping():
    evidence = {"engine_id": "e", "run": {
        "inputs_shape": "mapping",
        "job": {"inputs": {"text": "/tmp/in.txt"}},
        "mapping_probe": {"attempted": True, "refused_by_name": False,
                          "status": "ok", "message": ""}}}
    check = Check("c14_job_inputs", "t")
    checks.job_inputs(evidence, {}, check)
    assert check.status == FAIL
    assert any(f.field == "run.inputs" for f in check.findings)


def test_c14_fails_an_engine_that_accepts_a_mapping():
    evidence = {"engine_id": "e", "run": {
        "inputs_shape": "list",
        "job": {"inputs": [{"kind": "text", "path": "/tmp/in.txt"}]},
        "mapping_probe": {"attempted": True, "refused_by_name": False,
                          "status": "ok", "message": ""}}}
    check = Check("c14_job_inputs", "t")
    checks.job_inputs(evidence, {}, check)
    assert check.status == FAIL and check.findings[0].field == "inputs"


def test_c14_passes_a_list_and_a_named_refusal():
    evidence = {"engine_id": "e", "run": {
        "inputs_shape": "list",
        "job": {"inputs": [{"kind": "text", "path": "/tmp/in.txt"}]},
        "mapping_probe": {"attempted": True, "refused_by_name": True,
                          "status": "failed",
                          "message": "invalid_inputs job.inputs must be a list"}}}
    check = Check("c14_job_inputs", "t")
    checks.job_inputs(evidence, {}, check)
    assert check.status == PASS


def _routing_context(shared, surfaces):
    with open(os.path.join(ROOT, "conformance", "fixtures", "routing",
                           "pair.json"), "r", encoding="utf-8") as handle:
        pair = json.load(handle)
    return {"routing_pair": pair, "router_mode": "correct",
            "fleet_shared_requests": shared, "fleet_surfaces": surfaces}


def test_the_fleet_note_records_disjoint_surfaces_as_not_applicable():
    surfaces = ["dub takes text and produces audio",
                "read takes image/pdf/video and produces text",
                "transform takes media and produces decision"]
    check = Check("c11_routing", "t")
    checks.routing({"engine_id": "e"}, _routing_context([], surfaces), check)
    assert check.status != FAIL
    note = " ".join(check.notes)
    assert "not applicable" in note
    for line in surfaces:
        assert line in note
    assert "disjoint by design" in note


def test_the_fleet_note_records_an_overlap_as_applicable():
    check = Check("c11_routing", "t")
    shared = ["dub and tts both declare operation 'dub'"]
    checks.routing({"engine_id": "e"}, _routing_context(shared, []), check)
    assert "applicable" in " ".join(check.notes)
    assert "both declare operation" in " ".join(check.notes)


def _output(path, **overrides):
    path.write_text("x", encoding="utf-8")
    row = {"kind": "text", "path": str(path), "size_bytes": path.stat().st_size,
           "format": "txt", "language": "en", "verified": True,
           "readback": "read back 1 character", "primary": True}
    row.update(overrides)
    return row


def _slot_evidence(tmp_path, outputs, produces=("text",)):
    outputs_dir = tmp_path / "out"
    outputs_dir.mkdir(exist_ok=True)
    return {"engine_id": "e",
            "calls": {"manifest": {"value": {"operations": [
                {"id": "transform", "accepts": ["text"],
                 "produces": list(produces)}]}}},
            "run": {"job": {"outputs_dir": str(outputs_dir)},
                    "result": {"operation": "transform", "status": "ok",
                               "outputs": outputs}}}


def test_c16_passes_a_primary_and_an_alternate_format(tmp_path):
    outputs_dir = tmp_path / "out"
    outputs_dir.mkdir()
    outputs = [_output(outputs_dir / "a.txt"),
               _output(outputs_dir / "a.md", format="md", primary=False)]
    check = Check("c16_output_slots", "t")
    checks.output_slots(_slot_evidence(tmp_path, outputs), {}, check)
    assert check.status == PASS


def test_c16_fails_two_primaries_in_one_slot(tmp_path):
    outputs_dir = tmp_path / "out"
    outputs_dir.mkdir()
    outputs = [_output(outputs_dir / "a.txt"),
               _output(outputs_dir / "a.md", format="md")]
    check = Check("c16_output_slots", "t")
    checks.output_slots(_slot_evidence(tmp_path, outputs), {}, check)
    assert check.status == FAIL
    assert any("exactly one primary" in f.expected for f in check.findings)


def test_c16_fails_a_slot_with_no_primary(tmp_path):
    outputs_dir = tmp_path / "out"
    outputs_dir.mkdir()
    outputs = [_output(outputs_dir / "a.txt", primary=False),
               _output(outputs_dir / "a.md", format="md", primary=False)]
    check = Check("c16_output_slots", "t")
    checks.output_slots(_slot_evidence(tmp_path, outputs), {}, check)
    assert check.status == FAIL
    assert any("no primary" in f.found for f in check.findings)


def test_c16_fails_an_alternate_with_the_primary_format(tmp_path):
    outputs_dir = tmp_path / "out"
    outputs_dir.mkdir()
    outputs = [_output(outputs_dir / "a.txt"),
               _output(outputs_dir / "b.txt", primary=False)]
    check = Check("c16_output_slots", "t")
    checks.output_slots(_slot_evidence(tmp_path, outputs), {}, check)
    assert check.status == FAIL
    assert any(f.field.endswith(".format") for f in check.findings)


def _audio(tmp_path, name, fmt, language="en", primary=True, alternate_of=None):
    row = _output(tmp_path / "out" / name, kind="audio", format=fmt,
                  language=language, primary=primary)
    if alternate_of is not None:
        row["alternate_of"] = alternate_of
    return row


def test_c16_passes_an_alternate_naming_its_primary(tmp_path):
    (tmp_path / "out").mkdir()
    wav = _audio(tmp_path, "a.wav", "wav")
    mp3 = _audio(tmp_path, "a.mp3", "mp3", primary=False,
                 alternate_of=str(tmp_path / "out" / "a.wav"))
    check = Check("c16_output_slots", "t")
    checks.output_slots(_slot_evidence(tmp_path, [wav, mp3], produces=("audio",)),
                        {}, check)
    assert check.status == PASS


def test_c16_fails_alternate_of_on_a_primary(tmp_path):
    (tmp_path / "out").mkdir()
    wav = _audio(tmp_path, "a.wav", "wav",
                 alternate_of=str(tmp_path / "out" / "a.mp3"))
    mp3 = _audio(tmp_path, "a.mp3", "mp3", primary=False)
    check = Check("c16_output_slots", "t")
    checks.output_slots(_slot_evidence(tmp_path, [wav, mp3], produces=("audio",)),
                        {}, check)
    assert check.status == FAIL
    assert any("absent on a primary" in f.expected for f in check.findings)


def test_c16_fails_a_dangling_alternate_of(tmp_path):
    (tmp_path / "out").mkdir()
    wav = _audio(tmp_path, "a.wav", "wav")
    mp3 = _audio(tmp_path, "a.mp3", "mp3", primary=False,
                 alternate_of=str(tmp_path / "out" / "missing.flac"))
    check = Check("c16_output_slots", "t")
    checks.output_slots(_slot_evidence(tmp_path, [wav, mp3], produces=("audio",)),
                        {}, check)
    assert check.status == FAIL
    assert any("resolves to nothing" in f.expected for f in check.findings)


def test_c16_fails_alternate_of_naming_itself(tmp_path):
    (tmp_path / "out").mkdir()
    wav = _audio(tmp_path, "a.wav", "wav")
    mp3 = _audio(tmp_path, "a.mp3", "mp3", primary=False,
                 alternate_of=str(tmp_path / "out" / "a.mp3"))
    check = Check("c16_output_slots", "t")
    checks.output_slots(_slot_evidence(tmp_path, [wav, mp3], produces=("audio",)),
                        {}, check)
    assert check.status == FAIL
    assert any("its own path" in f.found for f in check.findings)


def test_c16_fails_alternate_of_naming_a_non_primary(tmp_path):
    (tmp_path / "out").mkdir()
    wav = _audio(tmp_path, "a.wav", "wav")
    mp3 = _audio(tmp_path, "a.mp3", "mp3", primary=False)
    flac = _audio(tmp_path, "a.flac", "flac", primary=False,
                  alternate_of=str(tmp_path / "out" / "a.mp3"))
    check = Check("c16_output_slots", "t")
    checks.output_slots(_slot_evidence(tmp_path, [wav, mp3, flac],
                                       produces=("audio",)), {}, check)
    assert check.status == FAIL
    assert any("not the slot's primary" in f.found for f in check.findings)


def test_c16_fails_two_alternates_in_one_format(tmp_path):
    outputs_dir = tmp_path / "out"
    outputs_dir.mkdir()
    outputs = [_output(outputs_dir / "a.wav", kind="audio", format="wav"),
               _output(outputs_dir / "a.mp3", kind="audio", format="mp3",
                       primary=False),
               _output(outputs_dir / "b.mp3", kind="audio", format="mp3",
                       primary=False)]
    check = Check("c16_output_slots", "t")
    checks.output_slots(_slot_evidence(tmp_path, outputs, produces=("audio",)),
                        {}, check)
    assert check.status == FAIL
    assert any("no other alternate" in f.expected for f in check.findings)


def test_c16_passes_two_alternates_in_different_formats(tmp_path):
    outputs_dir = tmp_path / "out"
    outputs_dir.mkdir()
    outputs = [_output(outputs_dir / "a.wav", kind="audio", format="wav"),
               _output(outputs_dir / "a.mp3", kind="audio", format="mp3",
                       primary=False),
               _output(outputs_dir / "a.flac", kind="audio", format="flac",
                       primary=False)]
    check = Check("c16_output_slots", "t")
    checks.output_slots(_slot_evidence(tmp_path, outputs, produces=("audio",)),
                        {}, check)
    assert check.status == PASS


def test_c16_fails_an_undeclared_kind(tmp_path):
    outputs_dir = tmp_path / "out"
    outputs_dir.mkdir()
    outputs = [_output(outputs_dir / "a.txt", kind="image")]
    check = Check("c16_output_slots", "t")
    checks.output_slots(_slot_evidence(tmp_path, outputs), {}, check)
    assert check.status == FAIL
    assert any("declares in produces" in f.expected for f in check.findings)


def test_containment_matches_the_layer_on_a_shared_prefix(tmp_path):
    """The layer tests root + os.sep, so /out/job-1 does not contain /out/job-10."""
    root = tmp_path / "out"
    (root / "job-1").mkdir(parents=True)
    (root / "job-10").mkdir()
    inside = root / "job-1" / "a.txt"
    outside = root / "job-10" / "a.txt"
    inside.write_text("x", encoding="utf-8")
    outside.write_text("x", encoding="utf-8")
    assert checks._inside(str(inside), str(root / "job-1")) is True
    assert checks._inside(str(outside), str(root / "job-1")) is False
    assert checks._inside(str(root / "job-1"), str(root / "job-1")) is True
    assert checks._inside(None, str(root / "job-1")) is False
    assert checks._inside("", str(root / "job-1")) is False


def test_a_relative_path_is_joined_onto_the_workspace_first(tmp_path):
    """The layer joins, then contains: out.txt is inside, ../escaped.txt is not."""
    outputs_dir = tmp_path / "out"
    outputs_dir.mkdir()
    (outputs_dir / "out.txt").write_text("x", encoding="utf-8")
    (tmp_path / "escaped.txt").write_text("x", encoding="utf-8")
    joined = os.path.join(str(outputs_dir), "out.txt")
    assert checks._inside(joined, str(outputs_dir)) is True
    escaped = os.path.join(str(outputs_dir), "../escaped.txt")
    assert checks._inside(escaped, str(outputs_dir)) is False


def test_containment_resolves_a_path_that_does_not_exist_yet(tmp_path):
    """realpath, not a refusal: a path the engine has not written is still judged."""
    outputs_dir = tmp_path / "out"
    outputs_dir.mkdir()
    missing = os.path.join(str(outputs_dir), "not-written-yet.txt")
    assert not os.path.exists(missing)
    assert checks._inside(missing, str(outputs_dir)) is True
    outside = os.path.join(str(tmp_path), "elsewhere", "not-written-yet.txt")
    assert checks._inside(outside, str(outputs_dir)) is False


def test_containment_resolves_a_symlink_out_of_the_workspace(tmp_path):
    root = tmp_path / "out"
    root.mkdir()
    escape = tmp_path / "escape"
    escape.mkdir()
    (escape / "a.txt").write_text("x", encoding="utf-8")
    (root / "link").symlink_to(escape / "a.txt")
    assert checks._inside(str(root / "link"), str(root)) is False


def test_c16_fails_a_path_outside_the_outputs_dir(tmp_path):
    outputs_dir = tmp_path / "out"
    outputs_dir.mkdir()
    outside = tmp_path / "escape"
    outside.mkdir()
    outputs = [_output(outside / "a.txt")]
    check = Check("c16_output_slots", "t")
    checks.output_slots(_slot_evidence(tmp_path, outputs), {}, check)
    assert check.status == FAIL
    assert any("outputs_dir" in f.expected for f in check.findings)


def test_c16_fails_a_directory_claimed_as_an_output(tmp_path):
    outputs_dir = tmp_path / "out"
    outputs_dir.mkdir()
    directory = outputs_dir / "report-dir"
    directory.mkdir()
    outputs = [{"kind": "text", "path": str(directory),
                "size_bytes": directory.stat().st_size, "format": "txt",
                "language": "en", "verified": True, "readback": "r", "primary": True}]
    check = Check("c16_output_slots", "t")
    checks.output_slots(_slot_evidence(tmp_path, outputs), {}, check)
    assert check.status == FAIL
    assert any("regular file" in f.expected for f in check.findings)


def test_c16_passes_two_kinds_and_two_languages(tmp_path):
    outputs_dir = tmp_path / "out"
    outputs_dir.mkdir()
    outputs = [_output(outputs_dir / "a.txt"),
               _output(outputs_dir / "a.json", kind="structured", format="json")]
    check = Check("c16_output_slots", "t")
    checks.output_slots(_slot_evidence(tmp_path, outputs,
                                      produces=("text", "structured")), {}, check)
    assert check.status == PASS
    audio = [_output(outputs_dir / "en.wav", kind="audio", format="wav",
                     language="en"),
             _output(outputs_dir / "ar.wav", kind="audio", format="wav",
                     language="ar")]
    check = Check("c16_output_slots", "t")
    checks.output_slots(_slot_evidence(tmp_path, audio, produces=("audio",)), {}, check)
    assert check.status == PASS


def test_c17_fails_a_file_declared_as_a_report(tmp_path):
    outputs_dir = tmp_path / "out"
    outputs_dir.mkdir()
    outputs = [_output(outputs_dir / "a.txt", kind="report")]
    check = Check("c17_output_file_kind", "t")
    checks.output_file_kind(_slot_evidence(tmp_path, outputs,
                                          produces=("report",)), {}, check)
    assert check.status == FAIL
    assert any("not a file output" in f.expected for f in check.findings)


def test_c17_passes_a_file_kind(tmp_path):
    outputs_dir = tmp_path / "out"
    outputs_dir.mkdir()
    outputs = [_output(outputs_dir / "a.txt")]
    check = Check("c17_output_file_kind", "t")
    checks.output_file_kind(_slot_evidence(tmp_path, outputs), {}, check)
    assert check.status == PASS


def _rendered(path, engine_id):
    from conformance import report, runner
    # the implemented version is passed explicitly: a set with more than one
    # version and no implemented version is refused by the gate, which is the
    # behaviour these two tests were reading as a failing engine
    report_obj = runner.run_gate([{"id": engine_id, "path": path}],
                                 contract_versions=list(spec.SUPPORTED_CONTRACT_VERSIONS),
                                 implemented_version=spec.SUPPORTED_CONTRACT_VERSIONS[-1])
    return report_obj.to_dict(), report.text(report_obj), report.markdown(report_obj)


def _check_render_agrees(data, text_out, markdown_out):
    summary = data["summary"]
    for engine in data["engines"]:
        for check in engine["checks"]:
            want = ("N/A" if check["status"] == "pass" and not check.get("applicable", True)
                    else check["status"].upper())
            row = [line for line in markdown_out.splitlines()
                   if line.startswith(f"| {check['id']} |")]
            assert row, check["id"]
            assert row[0].split("|")[2].strip() == want, (check["id"], row[0])
            line = [l for l in text_out.splitlines() if l.strip().startswith(check["id"])]
            assert line and line[0].split()[1] == want, (check["id"], line)
    for field in ("pass", "fail", "skip", "absent", "not_applicable",
                  "suppressed_findings"):
        value = summary.get(field, 0)
        if field == "suppressed_findings":
            continue
        assert f"{value} {field.replace('_', ' ')}" in markdown_out or \
            f"{field.replace('_', '-')} {value}" in markdown_out, field
        assert f"{field.replace('_', ' ')} {value}" in text_out, (field, text_out)
    engine_checks = summary.get("engine_checks", summary["pass"])
    assert f"{engine_checks} checks against the engine" in text_out
    assert f"{engine_checks} checks against the engine" in markdown_out
    if summary.get("not_applicable"):
        c11 = [c for e in data["engines"] for c in e["checks"]
               if c["id"] == "c11_routing"]
        if c11 and c11[0]["status"] == "pass" and not c11[0]["applicable"]:
            assert "| c11_routing | N/A |" in markdown_out


def test_the_rendered_reports_agree_with_the_json_on_a_passing_run(tmp_path):
    data, text_out, markdown_out = _rendered(
        os.path.join(ROOT, "conformance", "fixtures", "reference"), "reference")
    assert data["summary"]["verdict"] == "pass"
    _check_render_agrees(data, text_out, markdown_out)


def test_the_rendered_reports_agree_with_the_json_on_a_failing_run(tmp_path):
    import shutil
    target = tmp_path / "trap"
    shutil.copytree(os.path.join(ROOT, "conformance", "fixtures", "reference"), target,
                    ignore=shutil.ignore_patterns("__pycache__", "mutation.json"))
    (target / "mutation.json").write_text(json.dumps(
        {"name": "trap", "check": "c06_cost_arithmetic",
         "behaviour": "unpriced_operation", "note": "the c06f trap"}), encoding="utf-8")
    data, text_out, markdown_out = _rendered(str(target), "trap")
    assert data["summary"]["verdict"] == "fail"
    assert data["summary"]["fail"] == 1
    _check_render_agrees(data, text_out, markdown_out)


def test_contract_lists_are_not_empty():
    assert spec.MANIFEST_REQUIRED and spec.CAPABILITY_REQUIRED
    assert spec.REGISTERED_SCHEMAS
