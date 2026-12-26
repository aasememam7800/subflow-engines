# The self-test's expectations

`python -m conformance selftest` builds each broken variant from the reference
engine (one mutation each, declared in `conformance/fixtures/build.py`), runs the
gate on it, and requires the named check to be the only failure.

| case | expected failing check | what was broken |
| --- | --- | --- |
| reference | none | the conformant engine: all seventeen pass |
| c01-run-without-progress | c01_calls_exist | `run()` has no `progress` parameter |
| c02-missing-licence | c02_required_fields | no `licence` block in the manifest |
| c02b-old-contract-version | c02_required_fields | `contract_version` is still `"1.0"` |
| c02c-previous-contract-version | c02_required_fields | `contract_version` is still `"1.1"` |
| c03-bare-number | c03_numbers_enveloped | `resources.ram_mb` is `70` |
| c04-null-without-entry | c04_not_applicable | `limits.max_minutes` null with no entry |
| c05-static-manifest | c05_manifest_from_code | hand-written manifest literal |
| c06-wrong-median | c06_cost_arithmetic | value 25 where the median is 20 |
| c06d-no-min-samples | c06_cost_arithmetic | `min_samples` is a sentence where its envelope belongs: present for c02, named by c06 |
| c07-streaming-not-boolean | c07_declared_flags | `streaming: "false"` |
| c08-writes-beside-code | c08_state_isolation | cache written inside the package |
| c09-lying-verify | c09_run_result | `verified: true` without a readback |
| c10-unregistered-schema | c10_schema_exemption | report claims an unregistered schema |
| c10b-registered-but-invalid | c10_schema_exemption | report claims a registered schema it does not satisfy |
| c12-fabricated-file-ref | c12_sample_provenance | `sample_ref` names a record that does not exist |
| c12b-state-ref-with-no-row | c12_sample_provenance | `sample_ref` names a state row that was never written |
| c13-default-state-in-home | c13_state_location | invents `~/.fixture-engine-state.json` |
| c11-naive-router | c11_routing | the dispatcher prices an expired cost |
| c14-job-inputs-mapping | c14_job_inputs | the engine takes the 1.0 mapping shape and never refuses it |
| c14b-harness-sends-mapping | c14_job_inputs | the gate itself sends the 1.0 mapping shape |
| c15-single-sample-cost | c15_cost_sample_count | `basis: measured` with one sample against `min_samples` 3 |
| reference-unmeasured-cost | none | a cost the engine has not measured, and says so: c15 must pass it |
| c16-two-primaries | c16_output_slots | two files in one slot, both `primary: true` |
| c16-slot-without-primary | c16_output_slots | two files in one slot, neither primary |
| c16-secondary-same-format | c16_output_slots | an alternate declaring its primary's format |
| c16-two-alternates-same-format | c16_output_slots | two alternates in one slot, both mp3 |
| c16-undeclared-kind | c16_output_slots | a file kind the operation never declared |
| c16-output-outside | c16_output_slots | a file written outside `outputs_dir` |
| c16-output-directory | c16_output_slots | a directory claimed as an output |
| c17-non-file-kind | c17_output_file_kind | a file declared `kind: report` |
| reference-two-kinds | none | text and structured from one content: both pass |
| reference-two-languages | none | audio in two languages: both pass |
| reference-primary-and-alternate | none | a primary plus a second format: passes |
| reference-two-alternates | none | primary wav with mp3 and flac alternates: passes |
