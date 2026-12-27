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
        "expect_failing": ["c24_not_applicable_path"],
        "doc": "manifest", "path": "/not_applicable/0",
        "value": {"field": "images", "reason": "this engine has no concept of an image"},
        "note": "a scope declaration sitting in not_applicable, where the field is "
                "not part of the document",
    },
    {
        "name": "c24-not-applicable-while-published",
        "check": "c24_not_applicable_path",
        # c26 comes with it and is not a second defect: the appended row publishes a
        # cost for a format no row of the table measured, and that is exactly the
        # statement c26's answer-side reconciliation makes. Declared here rather than
        # discovered as an unexplained companion, the same way its sibling above does.
        "expect_failing": ["c26_foreign_table"],
        "ops": [
            {"doc": "capabilities", "op": "append_copy", "path": "/costs",
             "from": 0, "set": {"format": "mp3", "codecs": {"audio": "mp3"}}},
            {"doc": "capabilities", "path": "/not_applicable/0",
             "value": {"field": "costs[].codecs",
                       "reason": "a text row converts no stream, so it carries no "
                                 "codec"}},
        ],
        "note": "one cost row publishes a codec and another does not, and an entry "
                "files not_applicable for the field: the row-level half of the rule "
                "c04 cannot see, because one null satisfies c04",
    },
    {
        "name": "c24-path-reaches-nothing",
        "check": "c24_not_applicable_path",
        "doc": "capabilities", "path": "/not_applicable/0",
        "value": {"field": "costs[9].codecs",
                  "reason": "a row that is not there carries no codec"},
        "note": "the permanent calibration for the vacuity the OCR reviewer found in "
                "its own resolver: an entry whose path reaches zero values used to "
                "read as agreement, and it is indistinguishable from a path that "
                "reaches only nulls unless the check counts what it reached",
    },
    {
        "name": "c24-path-reaches-many-some-published",
        "check": "c24_not_applicable_path",
        "expect_failing": ["c26_foreign_table"],
        "ops": [
            {"doc": "capabilities", "op": "append_copy", "path": "/costs",
             "from": 0, "set": {"format": "md", "codecs": {"video": "h264"}}},
            {"doc": "capabilities", "op": "append_copy", "path": "/costs",
             "from": 0, "set": {"format": "csv", "codecs": {"video": "h264"}}},
            {"doc": "capabilities", "op": "append_copy", "path": "/costs",
             "from": 0, "set": {"format": "srt", "codecs": {"video": "h264"}}},
            {"doc": "capabilities", "op": "append_copy", "path": "/costs",
             "from": 0, "set": {"format": "json", "codecs": {"video": "h264"}}},
            {"doc": "capabilities", "path": "/not_applicable/0",
             "value": {"field": "costs[].codecs",
                       "reason": "a text row converts no stream, so it carries no "
                                 "codec"}},
        ],
        "note": "the shape the CI reported on ocr: seven rows reached, four of them "
                "publishing a codec, so the entry is true of the rows its author had "
                "in mind and false of four others under the same path",
    },
    {
        "name": "c26-no-declaration",
        "check": "c26_foreign_table",
        # c25 comes with it and is not a second defect: an engine that declares no
        # measurement_table has also failed to declare where the machine is recorded,
        # so a cost published as current has no pointer to be attributed through.
        # Declared here rather than left to be discovered as an unexplained companion.
        "expect_failing": ["c25_published_build"],
        "doc": "manifest", "op": "delete", "path": "/measurement_table",
        "note": "an engine that does not say where its table is leaves the foreign leg "
                "unconstructible, and the refusal has to say so by name rather than "
                "skip: a skip and a pass look the same to a reader",
    },
    {
        "name": "c26-foreign-row-published",
        "check": "c26_foreign_table",
        "behaviour": "publish_foreign_rows",
        "note": "the engine publishes the row another machine measured as its own: the "
                "defect the whole leg exists to catch, and the one that made a "
                "published cost untraceable to the machine that paid for it",
    },
    {
        "name": "c26-verified-row-with-an-empty-stamp",
        "check": "c26_foreign_table",
        # c04 comes with it and is not a second defect: an unattributable row publishes
        # no cost, so a path that reached a value now reaches a null, which is c04's own
        # rule. Declared here rather than discovered as an unexplained companion.
        "expect_failing": ["c04_not_applicable"],
        "doc": "audit", "path": "/results/0/measured_on", "value": "",
        "note": "a verified row whose stamp is an empty string: the engine declining to "
                "say which machine measured it. An empty string is not a missing field "
                "and it is not another machine's identity, and until the fourth case it "
                "fell into the foreign branch and produced no finding at all, so an "
                "engine could drop a row it proved and the check would say nothing",
    },
    {
        "name": "c25-row-from-another-machine",
        "check": "c25_published_build",
        "doc": "capabilities", "path": "/costs/0/measured_on",
        "value": "0123456789abcdef",
        "note": "a row publishing a current cost is stamped with a machine that is not "
                "the one the document says rendered it: a row from one machine under "
                "another machine's header, which nothing compared before 1.4.10",
    },
    {
        "name": "c25-row-without-a-stamp",
        "check": "c25_published_build",
        "doc": "capabilities", "path": "/costs/0/measured_on",
        "value": "",
        "note": "a row publishing a current cost carries no stamp at all, so a reader "
                "cannot tell which machine measured it and neither can a check",
    },
    {
        "name": "c25-no-rendering-identity",
        "expect_failing": ["c26_foreign_table"],
        "check": "c25_published_build",
        "doc": "audit", "op": "delete", "path": "/build/identity",
        "note": "the document publishes costs, stamps its rows, and names no rendering "
                "machine: the finding has to quote the engine's own vocabulary back to "
                "it rather than say a field is missing",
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
        "doc": "manifest", "path": "/contract_version", "value": "1.2",
        "note": "the engine declares 1.2, the contract it is coming from, so the gate "
                "refuses it by name",
    },
    {
        "name": "c06e-no-costs",
        "expect_failing": ["c26_foreign_table"],
        "check": "c06_cost_arithmetic",
        "behaviour": "no_costs",
        "note": "no cost entries at all: a finding, not a skip, and not a pass",
    },
    {
        "name": "c15b-low-min-samples",
        "check": "c15_cost_sample_count",
        "doc": "manifest", "path": "/min_samples/value", "value": 1,
        "note": "the engine declares min_samples 1, under the contract's floor of 3, "
                "so its own single-sample costs cannot buy an exemption",
    },
    {
        "name": "c10c-root-schema",
        "check": "c10_schema_exemption",
        "behaviour": "root_schema",
        "note": "a registered schema at the root of the capability document, which used "
                "to switch the envelope and null walks off for the whole document",
    },
    {
        "name": "c09c-readback-without-digest",
        "check": "c09_run_result",
        "behaviour": "readback_no_digest",
        "note": "a readback sentence with no digest and no byte count: unverifiable, and "
                "it no longer depends on the corrupter finding a window",
    },
    {
        "name": "c09d-readback-wrong-digest",
        "check": "c09_run_result",
        "behaviour": "readback_wrong_digest",
        "note": "a readback claiming a digest of bytes that are not in the file",
    },
    {
        "name": "c09e-no-checks",
        "check": "c09_run_result",
        "behaviour": "no_checks",
        "note": "a verified output with no enumerated checks",
    },
    {
        "name": "c02e-no-does-not-establish",
        "check": "c02_required_fields",
        "doc": "manifest", "op": "delete", "path": "/does_not_establish",
        "note": "the manifest does not say what verified does not establish",
    },
    {
        "name": "c16-path-not-a-string",
        "check": "c16_output_slots",
        "expect_failing": ["c09_run_result", "c16_output_slots"],
        "behaviour": "path_not_a_string",
        "note": "path null with a made-up size: c16 names the path it cannot contain, "
                "c09 names the size it cannot check, and both are the same defect seen "
                "from the two sides",
    },
    {
        "name": "c16-primary-null",
        "check": "c16_output_slots",
        "behaviour": "primary_null",
        "note": "primary is null: a type violation with its own code, and one finding, "
                "not a type finding plus a no-primary finding for the same slot",
    },
    {
        "name": "c16-size-mismatch",
        "check": "c16_output_slots",
        "expect_failing": ["c09_run_result", "c16_output_slots"],
        "behaviour": "size_mismatch",
        "note": "size_bytes seven bytes over the file: c16's own size assertion, which "
                "the reviewer deleted without the self-test noticing",
    },
    {
        "name": "c16-one-file-two-kinds",
        "check": "c16_output_slots",
        "behaviour": "one_file_two_kinds",
        "note": "one file claimed by two kinds in two slots, both primary: an app gets "
                "one file for two renderers",
    },
    {
        "name": "c08-writes-at-import",
        "check": "c08_state_isolation",
        "behaviour": "writes_at_import",
        "note": "a cache written while the module is imported, before the gate asks it "
                "anything: invisible unless the snapshot is taken before the import",
    },
    {
        "name": "c08b-state-files-as-list",
        "check": "c08_state_isolation",
        "behaviour": "state_files_list",
        "note": "state.files as a list carrying a relative path, which used to be "
                "exempt from the rule because only the mapping form was judged",
    },
    {
        "name": "c01b-run-without-cancel",
        "check": "c01_calls_exist",
        "behaviour": "run_without_cancel",
        "note": "run() takes no cancel callback, so a running job cannot be stopped",
    },
    {
        "name": "c02f-row-not-an-object",
        "check": "c02_required_fields",
        "behaviour": "row_not_an_object",
        "note": "accepts[] is a string instead of an object: named, not raised",
    },
    {
        "name": "c17-produces-report-no-document",
        "check": "c17_output_file_kind",
        "behaviour": "produces_report_no_document",
        "note": "produces report, ships no file and no document: the app gets nothing",
    },
    {
        "name": "c12-file-ref-without-record",
        "check": "c12_sample_provenance",
        "doc": "capabilities", "path": "/costs/0/cost/sample_ref",
        "value": "file:measurements.json",
        "note": "a file reference that names no record, which used to pass on the file "
                "existing alone",
        "expect_failing": ["c22_measurement_dates"],
    },
    {
        "name": "c12c-state-ref-by-leaf-name",
        "check": "c12_sample_provenance",
        "doc": "capabilities", "path": "/costs/0/samples/sample_ref",
        "value": "state:txt",
        "note": "a state reference that matches a leaf name anywhere in the store "
                "instead of a row of its own",
        "expect_failing": ["c22_measurement_dates"],
    },
    {
        "name": "c02g-licence-path-is-a-directory",
        "check": "c02_required_fields",
        "doc": "manifest", "path": "/licence/path", "value": ".",
        "note": "licence.path names the package directory, which exists but is not a file",
    },
    {
        "name": "c09f-readback-wrong-count",
        "check": "c09_run_result",
        "behaviour": "readback_wrong_count",
        "note": "the digest right and the byte count wrong: the half of the readback "
                "judgement that could be deleted without the suite noticing",
    },
    {
        "name": "c09g-zero-byte-output",
        "check": "c09_run_result",
        "behaviour": "zero_byte_output",
        "note": "a zero-byte file verified true with the honest digest of nothing",
    },
    {
        "name": "c06f-unpriced-operation-substring",
        "check": "c06_cost_arithmetic",
        "behaviour": "unpriced_operation",
        "note": "an unpriced operation called read, and a scope_excluded entry called "
                "threads: the substring that used to satisfy it",
    },
    {
        "name": "c06g-tolerance-below-half-spread",
        "check": "c06_cost_arithmetic",
        "doc": "capabilities", "path": "/costs/0/tolerance/value", "value": 5.0,
        "note": "a tolerance under half the spread: a range narrower than the evidence",
    },

    {
        "name": "c06h-tolerance-above-without-rule",
        "check": "c06_cost_arithmetic",
        "behaviour": "tolerance_case", "tolerance": 26.0,
        "note": "a tolerance over half the spread with no tolerance_rule",
    },
    {
        "name": "c06i-tolerance-over-cap",
        "check": "c06_cost_arithmetic",
        "behaviour": "tolerance_case", "tolerance": 100000.0,
        "rule": "tolerance is wide because the machine is noisy",
        "note": "a stated rule and a tolerance far past ten times the larger of the "
                "spread and half the median",
    },
    {
        "name": "c06k-zero-spread-zero-tolerance",
        "check": "c06_cost_arithmetic",
        "behaviour": "tolerance_case", "tolerance": 0.0,
        "samples": [20.0, 20.0, 20.0],
        "note": "identical samples and a zero tolerance: the exact claim the rule exists "
                "to prevent",
    },
    {
        "name": "c06j-many-bad-costs",
        "expect_failing": ["c26_foreign_table"],
        "check": "c06_cost_arithmetic",
        "behaviour": "many_bad_costs",
        "note": "fifteen wrong rows: twelve printed and three suppressed, so the "
                "suppressed count is exercised",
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
        "name": "c16-alt-names-non-primary",
        "check": "c16_output_slots",
        "behaviour": "alt_names_non_primary",
        "note": "alternate_of names another alternate instead of the slot's primary",
    },
    {
        "name": "c16-alt-names-itself",
        "check": "c16_output_slots",
        "behaviour": "alt_names_itself",
        "note": "alternate_of names the file that carries it",
    },
    {
        "name": "c16-alt-names-other-slot",
        "check": "c16_output_slots",
        "behaviour": "alt_names_other_slot",
        "note": "alternate_of names a primary of another slot",
    },
    {
        "name": "c16-alt-on-primary",
        "check": "c16_output_slots",
        "behaviour": "alt_on_primary",
        "note": "a primary carries alternate_of, pointing away from itself",
    },
    {
        "name": "c16-alt-dangling",
        "check": "c16_output_slots",
        "behaviour": "alt_dangling",
        "note": "alternate_of names a path no output in the run carries",
    },
    {
        "name": "c16-relative-output-escape",
        "check": "c16_output_slots",
        "behaviour": "relative_output_escape",
        "note": "a relative ../escaped.txt, joined onto the outputs directory and then "
                "refused: the layer's output_outside_workspace",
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
        "name": "c02d-previous-contract-version-1-3",
        "check": "c02_required_fields",
        "doc": "manifest", "path": "/contract_version", "value": "1.3",
        "note": "the engine declares 1.3, which this gate still judges and which the "
                "runtime has moved past: the below finding names both numbers",
    },
    {
        "name": "c02c-run-result-version",
        "check": "c02_required_fields",
        "behaviour": "run_contract_version",
        "note": "the run result says 1.2 while the manifest says 1.3: the comparison "
                "is the manifest's version against the run's, named on the field",
    },
    {
        "name": "c16-output-directory",
        "check": "c16_output_slots",
        "behaviour": "output_directory",
        "note": "a directory claimed as an output, reported at the size the OS gives and "
                "not verified, so only c16 can be the check that refuses it",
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
        "name": "c23-window-wider-than-declared",
        "check": "c23_refresh_window",
        "doc": "capabilities", "path": "/refresh_after/value", "value": 7,
        "note": "a declared window of 7 days while every envelope is dated 90: the "
                "advisory check reports it and the verdict does not move",
    },
    {
        "name": "c12-fabricated-file-ref",
        "check": "c12_sample_provenance",
        "doc": "capabilities", "path": "/costs/0/cost/sample_ref",
        "value": "file:measurements.json#made-up-artefact",
        "note": "a measured number points at a record that does not exist",
        "expect_failing": ["c22_measurement_dates"],
    },
    {
        "name": "c12b-state-ref-with-no-row",
        "check": "c12_sample_provenance",
        "doc": "capabilities", "path": "/costs/0/samples/sample_ref",
        "value": "state:costs.transform.missing",
        "note": "a measured number points at a state row that was never written",
        "expect_failing": ["c22_measurement_dates"],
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


# The field each broken variant must make its own check name, so a variant that
# fails its check for an unrelated reason reads as a failure of this table, not as
# proof. Frozen from a run of the gate this table was written against.
EXPECTED_FIELDS = {
    "c01-run-without-progress": "run(job, progress=...)",
    "c02-missing-licence": "licence",
    "c02b-old-contract-version": "contract_version",
    "c02b-old-contract-version-against-a-layer": "contract_version",
    "c03-bare-number": "ram_mb",
    "c03b-unknown-basis": "basis",
    "c04-null-without-entry": "codecs",
    "c04b-scope-in-not-applicable": "providers",
    "c06c-no-sample-values": "costs[0].samples.values",
    "c05-static-manifest": "manifest.version",
    "c06-wrong-median": "costs[0].cost.value",
    "c07-streaming-not-boolean": "streaming",
    "c08-writes-beside-code": "package",
    "c09-lying-verify": "outputs[0].readback",
    "c06b-secondary-range": "costs[0].secondary_costs[0].range",
    "c09b-second-input-kind": "run(pdf).outputs[0].readback",
    "c02b-old-encodings-field": "costs[0].encodings",
    "c06d-no-min-samples": "min_samples",
    "c14-job-inputs-mapping": "inputs",
    "c15-single-sample-cost": "costs[0].samples",
    "c02c-previous-contract-version": "contract_version",
    "c02d-previous-contract-version-1-3": "contract_version",
    "c06e-no-costs": "costs",
    "c15b-low-min-samples": "min_samples",
    "c10c-root-schema": "schema",
    "c09c-readback-without-digest": "outputs[0].readback",
    "c09d-readback-wrong-digest": "outputs[0].readback",
    "c09e-no-checks": "outputs[0].checks",
    "c02e-no-does-not-establish": "does_not_establish",
    "c16-path-not-a-string": "run.outputs[0].path",
    "c16-primary-null": "run.outputs[0].primary",
    "c16-size-mismatch": "run.outputs[0].size_bytes",
    "c16-one-file-two-kinds": "run.outputs[1].path",
    "c08-writes-at-import": "package",
    "c08b-state-files-as-list": "state.files.[0]",
    "c01b-run-without-cancel": "run(job, cancel=...)",
    "c02f-row-not-an-object": "accepts[]",
    "c17-produces-report-no-document": "run.operation",
    "c12-file-ref-without-record": "sample_ref",
    "c12c-state-ref-by-leaf-name": "sample_ref",
    "c02g-licence-path-is-a-directory": "licence.path",
    "c09f-readback-wrong-count": "outputs[0].readback",
    "c09g-zero-byte-output": "outputs[0].size_bytes",
    "c06f-unpriced-operation-substring": "costs[read]",
    "c06g-tolerance-below-half-spread": "costs[0].tolerance.value",
    "c06h-tolerance-above-without-rule": "costs[0].tolerance.value",
    "c06i-tolerance-over-cap": "costs[0].tolerance.value",
    "c06k-zero-spread-zero-tolerance": "costs[0].tolerance.value",
    "c06j-many-bad-costs": "costs[0].cost.value",
    "c16-two-primaries": "run.outputs[1].primary",
    "c16-slot-without-primary": "run.outputs[0].primary",
    "c16-secondary-same-format": "run.outputs[1].format",
    "c16-two-alternates-same-format": "run.outputs[2].format",
    "c16-alt-names-non-primary": "run.outputs[2].alternate_of",
    "c16-alt-names-itself": "run.outputs[1].alternate_of",
    "c16-alt-names-other-slot": "run.outputs[1].alternate_of",
    "c16-alt-on-primary": "run.outputs[0].alternate_of",
    "c16-alt-dangling": "run.outputs[1].alternate_of",
    "c16-relative-output-escape": "run.outputs[0].path",
    "c16-undeclared-kind": "run.outputs[0].kind",
    "c16-output-outside": "run.outputs[0].path",
    "c16-output-directory": "run.outputs[0].path",
    "c02c-run-result-version": "run.contract_version",
    "c17-non-file-kind": "run.outputs[0].kind",
    "c10-unregistered-schema": "schema",
    "c23-window-wider-than-declared": "expires_at",
    "c24-not-applicable-while-published": "costs[].codecs",
    "c12-fabricated-file-ref": "sample_ref",
    "c12b-state-ref-with-no-row": "sample_ref",
    "c13-default-state-in-home": "no state location",
    "c10b-registered-but-invalid": "schema",
    "c11-naive-router": "expired_is_cheaper.chosen",
    "c14b-harness-sends-mapping": "run.inputs"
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
