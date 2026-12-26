# The self-test's expectations

`python -m conformance selftest` builds each broken variant from the reference
engine (one mutation each, declared in `conformance/fixtures/build.py`), runs the
gate on it, and requires the named check to be the only failure.

| case | expected failing check | what was broken |
| --- | --- | --- |
| reference | none | the conformant engine: all fifteen pass |
| c01-run-without-progress | c01_calls_exist | `run()` has no `progress` parameter |
| c02-missing-licence | c02_required_fields | no `licence` block in the manifest |
| c02b-old-contract-version | c02_required_fields | `contract_version` is still `"1.0"` |
| c03-bare-number | c03_numbers_enveloped | `resources.ram_mb` is `70` |
| c04-null-without-entry | c04_not_applicable | `limits.max_minutes` null with no entry |
| c05-static-manifest | c05_manifest_from_code | hand-written manifest literal |
| c06-wrong-median | c06_cost_arithmetic | value 25 where the median is 20 |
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
