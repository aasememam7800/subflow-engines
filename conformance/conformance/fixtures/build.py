"""The deliberately broken variants, one per check.

Each entry is a single, named mutation of the reference engine: a document
field changed or removed, or one behaviour broken. The self-test runs the gate
on each and requires the named check to fail and the others not to.
"""
from __future__ import annotations

import json
import os
import shutil

HERE = os.path.dirname(os.path.abspath(__file__))
REFERENCE = os.path.join(HERE, "reference")

MUTATIONS = [
    {
        "name": "c01-run-without-progress",
        "check": "c01_calls_exist",
        "behaviour": "run_without_progress",
        "note": "run() does not accept the progress callback the contract names",
    },
    {
        "name": "c02-missing-licence",
        "check": "c02_required_fields",
        "doc": "manifest", "op": "delete", "path": "/licence",
        "note": "the manifest carries no licence block",
    },
    {
        "name": "c02b-old-contract-version",
        "check": "c02_required_fields",
        "doc": "manifest", "path": "/contract_version", "value": "1.0",
        "note": "the engine still declares contract 1.0, so the gate refuses it by "
                "name instead of comparing against the version it no longer enforces",
    },
    {
        "name": "c03-bare-number",
        "check": "c03_numbers_enveloped",
        "doc": "manifest", "path": "/resources/ram_mb", "value": 70,
        "note": "ram_mb is a bare number instead of an envelope",
    },
    {
        "name": "c03b-unknown-basis",
        "check": "c03_numbers_enveloped",
        "doc": "manifest", "path": "/resources/ram_mb/basis", "value": "guess",
        "allow_basis": ["policy"],
        "note": "a basis value outside the contract, run with --allow-basis policy "
                "to prove the flag adds to the set instead of narrowing it",
    },
    {
        "name": "c04-null-without-entry",
        "check": "c04_not_applicable",
        "doc": "capabilities", "op": "delete", "path": "/not_applicable/0",
        "note": "limits.max_minutes is null with no not_applicable entry",
    },
    {
        "name": "c04b-scope-in-not-applicable",
        "check": "c04_not_applicable",
        "doc": "manifest", "path": "/not_applicable/0",
        "value": {"field": "images", "reason": "this engine has no concept of an image"},
        "note": "a scope declaration sitting in not_applicable, where the field is "
                "not part of the document",
    },
    {
        "name": "c06c-no-sample-values",
        "check": "c06_cost_arithmetic",
        "doc": "capabilities", "op": "delete", "path": "/costs/0/samples/values",
        "note": "a cost entry publishing a count and a range but not the sample "
                "values, so the median can only be bounded",
    },
    {
        "name": "c05-static-manifest",
        "check": "c05_manifest_from_code",
        "behaviour": "static_manifest",
        "note": "the manifest is a hand-written literal, so changing the code "
                "changes nothing",
    },
    {
        "name": "c06-wrong-median",
        "check": "c06_cost_arithmetic",
        "doc": "capabilities", "path": "/costs/0/cost/value", "value": 25.0,
        "note": "the cost value is not the median of the samples it reports",
    },
    {
        "name": "c07-streaming-not-boolean",
        "check": "c07_declared_flags",
        "doc": "capabilities", "path": "/streaming", "value": "false",
        "note": "streaming is a string, not a declared boolean",
    },
    {
        "name": "c08-writes-beside-code",
        "check": "c08_state_isolation",
        "behaviour": "cache_beside_code",
        "note": "capabilities() writes a cache file inside the package directory",
    },
    {
        "name": "c09-lying-verify",
        "check": "c09_run_result",
        "behaviour": "lying_verify",
        "note": "the run reports verified true for a file it never read back",
    },
    {
        "name": "c06b-secondary-range",
        "check": "c06_cost_arithmetic",
        "doc": "capabilities", "path": "/costs/0/secondary_costs/0/range",
        "value": {"low": 5.0, "high": 1.0},
        "note": "a secondary cost envelope whose range is not a range",
    },
    {
        "name": "c09b-second-input-kind",
        "check": "c09_run_result",
        "behaviour": "two_input_kinds",
        "note": "an engine declaring image and pdf whose pdf path claims a "
                "verification it never did: the second kind must be exercised",
    },
    {
        "name": "c02b-old-encodings-field",
        "check": "c02_required_fields",
        "doc": "capabilities", "path": "/costs/0/encodings",
        "value": {"text": "utf-8"},
        "note": "a cost row still naming encodings after the rename to codecs",
    },
    {
        "name": "c06d-no-min-samples",
        "check": "c06_cost_arithmetic",
        "doc": "manifest", "path": "/min_samples", "value": "three ok runs",
        "note": "min_samples is a sentence where its envelope belongs, the same mistake "
                "cost_rule makes: the field is present so c02 is satisfied, and c06 "
                "names it instead of raising",
    },
    {
        "name": "c14-job-inputs-mapping",
        "check": "c14_job_inputs",
        "behaviour": "accepts_mapping_inputs",
        "note": "the engine takes the old 1.0 mapping shape and never refuses it, so "
                "a harness that kept sending it would pass this engine",
    },
    {
        "name": "c15-single-sample-cost",
        "check": "c15_cost_sample_count",
        "behaviour": "single_sample_cost",
        "note": "a cost envelope that says basis 'measured' with one sample behind it, "
                "against the engine's own declared min_samples of three",
    },
    {
        "name": "c02c-previous-contract-version",
        "check": "c02_required_fields",
        "doc": "manifest", "path": "/contract_version", "value": "1.1",
        "note": "the engine declares 1.1, the contract it is coming from, so the gate "
                "refuses it by name",
    },
    {
        "name": "c16-two-primaries",
        "check": "c16_output_slots",
        "behaviour": "two_primaries",
        "note": "two files in one slot, both marked primary, so an app has two answers",
    },
    {
        "name": "c16-slot-without-primary",
        "check": "c16_output_slots",
        "behaviour": "slot_without_primary",
        "note": "two files in one slot, neither marked primary: nothing to read",
    },
    {
        "name": "c16-secondary-same-format",
        "check": "c16_output_slots",
        "behaviour": "secondary_same_format",
        "note": "a non-primary declaring the same format as its slot's primary",
    },
    {
        "name": "c16-two-alternates-same-format",
        "check": "c16_output_slots",
        "behaviour": "two_alternates_same_format",
        "note": "a primary and two alternates where both alternates are mp3: an app "
                "still has two files it cannot choose between",
    },
    {
        "name": "c16-undeclared-kind",
        "check": "c16_output_slots",
        "behaviour": "undeclared_kind",
        "note": "an output of a file kind the operation never declared",
    },
    {
        "name": "c16-output-outside",
        "check": "c16_output_slots",
        "behaviour": "output_outside",
        "note": "a real file, the right size, written outside the job's outputs_dir",
    },
    {
        "name": "c16-output-directory",
        "check": "c16_output_slots",
        "behaviour": "output_directory",
        "note": "a directory claimed as an output, reported at the size the OS gives",
    },
    {
        "name": "c17-non-file-kind",
        "check": "c17_output_file_kind",
        "behaviour": "non_file_kind",
        "note": "a file declared with kind report, which is not a file kind at all",
    },
    {
        "name": "c10-unregistered-schema",
        "check": "c10_schema_exemption",
        "behaviour": "unregistered_schema",
        "note": "the report claims a schema the gate has never registered",
    },
    {
        "name": "c12-fabricated-file-ref",
        "check": "c12_sample_provenance",
        "doc": "capabilities", "path": "/costs/0/cost/sample_ref",
        "value": "file:measurements.json#made-up-artefact",
        "note": "a measured number points at a record that does not exist",
    },
    {
        "name": "c12b-state-ref-with-no-row",
        "check": "c12_sample_provenance",
        "doc": "capabilities", "path": "/costs/0/samples/sample_ref",
        "value": "state:costs.transform.missing",
        "note": "a measured number points at a state row that was never written",
    },
    {
        "name": "c13-default-state-in-home",
        "check": "c13_state_location",
        "behaviour": "default_state_in_home",
        "note": "with no state location the engine invents one in the user's home",
    },
    {
        "name": "c10b-registered-but-invalid",
        "check": "c10_schema_exemption",
        "behaviour": "registered_but_invalid",
        "note": "the report claims a registered schema but does not satisfy it",
    },
]

ROUTER_MUTATION = {
    "name": "c11-naive-router",
    "check": "c11_routing",
    "router_mode": "naive",
    "note": "the dispatcher prices a request on an expired cost",
}


def build(destination: str) -> list:
    """Copy the reference package once per mutation, with its mutation.json."""
    os.makedirs(destination, exist_ok=True)
    built = []
    for mutation in MUTATIONS:
        target = os.path.join(destination, mutation["name"])
        if os.path.exists(target):
            shutil.rmtree(target)
        shutil.copytree(REFERENCE, target,
                        ignore=shutil.ignore_patterns("__pycache__", ".cache",
                                                      "mutation.json"))
        with open(os.path.join(target, "mutation.json"), "w", encoding="utf-8") as handle:
            json.dump(mutation, handle, indent=1)
        built.append({"id": mutation["name"], "path": target,
                      "check": mutation["check"], "note": mutation["note"],
                      "expect_failing": mutation.get("expect_failing"),
                      "router_mode": "correct"})
    return built


def reference() -> dict:
    return {"id": "reference", "path": REFERENCE, "check": None,
            "note": "the conformant engine: every check must pass",
            "router_mode": "correct"}
