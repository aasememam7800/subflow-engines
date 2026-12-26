# The self-test's expectations

`python -m conformance selftest` builds each broken variant from the reference
engine (one mutation each, declared in `conformance/fixtures/build.py`), runs the
gate on it, and requires the named check to be the only failure.

| case | expected failing check | what was broken |
| --- | --- | --- |
| reference | none | the conformant engine: twenty-three checks, 22 against the engine and 1 against the gate's own router |
| c01-run-without-progress | c01_calls_exist | `run()` has no `progress` parameter |
| c02-missing-licence | c02_required_fields | no `licence` block in the manifest |
| c02b-old-contract-version | c02_required_fields | `contract_version` is still `"1.0"` |
| c02c-previous-contract-version | c02_required_fields | `contract_version` is still `"1.2"` |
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
| c19c-timestamp-in-answer | c19_live_volatile | the capability answer carries a timestamp that never changes: only the name can refuse it |
| c19d-timestamp-drifts-between-calls | c19_live_volatile | the capability answer carries a timestamp that changes on every call: the two-call comparison catches it |
| c19e-live-difference-unlisted | c19_live_volatile | the declaration is empty and the live=True answer differs: the comparison finds it in the answers |
| the-live-flag-differs-and-is-not-counted | none | the reference with --allow-network: `$.live` differs, the check says so, and the run still passes |
| c21c-shipped-bogus-entry | c21_build_identity | a declared path that is not in the package |
| c21d-shipped-missing-entry | c21_build_identity | a declared set that leaves a shipped file uncovered |
| c21e-shipped-unsorted | c21_build_identity | the declared list is not sorted ascending |
| c22-measured-at-not-the-artefact | c22_measurement_dates | a measured envelope dated 2020-01-01 while the artefact it cites records 2026-12-26: the document claims a measurement it did not take. c05 passes it, because a measured_at that differs only as two days differ is the one date c05 leaves to c22 |
| c23-window-wider-than-declared | c23_refresh_window | a declared window of 7 days while every envelope is dated 90: the advisory check reports it, the verdict does not move, and the selftest pins that |
| the-contract-test-vector | none | the gate reproduces the document's vector: two files, 3637ddbd6c31 |
| a-declared-shipped-set-is-what-is-hashed | none | the declared set is hashed, not the directory, and the uncovered file is named |
| a-directory-entry-names-its-subtree | none | a directory entry expands to the files under it |
| reference-unmeasured-cost | none | a cost the engine has not measured, and says so: c15 must pass it |
| c16-two-primaries | c16_output_slots | two files in one slot, both `primary: true` |
| c16-slot-without-primary | c16_output_slots | two files in one slot, neither primary |
| c16-secondary-same-format | c16_output_slots | an alternate declaring its primary's format |
| c16-two-alternates-same-format | c16_output_slots | two alternates in one slot, both mp3 |
| c16-undeclared-kind | c16_output_slots | a file kind the operation never declared |
| c16-output-outside | c16_output_slots | a file written outside `outputs_dir` |
| c16-relative-output-escape | c16_output_slots | a relative `../escaped.txt`, joined then refused |
| c16-output-directory | c16_output_slots | a directory claimed as an output |
| c17-non-file-kind | c17_output_file_kind | a file declared `kind: report` |
| reference-two-kinds | none | text and structured from one content: both pass |
| reference-two-languages | none | audio in two languages: both pass |
| reference-primary-and-alternate | none | a primary plus a second format: passes |
| reference-two-alternates | none | primary wav with mp3 and flac alternates: passes |
| c06e-no-costs | c06_cost_arithmetic | no cost entries at all |
| c15b-low-min-samples | c15_cost_sample_count | `min_samples` 1, under the floor of 3 |
| c10c-root-schema | c10_schema_exemption | a registered schema at the root of a document |
| c09c-readback-without-digest | c09_run_result | a readback with no digest or byte count |
| c09d-readback-wrong-digest | c09_run_result | a readback digest of other bytes |
| c09e-no-checks | c09_run_result | a verified output with no enumerated checks |
| c02e-no-does-not-establish | c02_required_fields | no `does_not_establish` |
| c02f-row-not-an-object | c02_required_fields | `accepts[]` is a string |
| c02g-licence-path-is-a-directory | c02_required_fields | `licence.path` is a directory |
| c01b-run-without-cancel | c01_calls_exist | `run()` takes no cancel callback |
| c08-writes-at-import | c08_state_isolation | a file written at import time |
| c08b-state-files-as-list | c08_state_isolation | `state.files` as a list with a relative path |
| c12-file-ref-without-record | c12_sample_provenance | a `file:` ref naming no record |
| c12c-state-ref-by-leaf-name | c12_sample_provenance | a `state:` ref matching a leaf name |
| c17-produces-report-no-document | c17_output_file_kind | produces `report`, delivers nothing |
| c16-path-not-a-string | c09, c16 | `path` null with a size claim |
| c16-primary-null | c16_output_slots | `primary` null: a type finding, one only |
| c16-size-mismatch | c09, c16 | `size_bytes` over the file |
| c16-one-file-two-kinds | c16_output_slots | one file in two slots |
| c16-alt-names-non-primary | c16_output_slots | `alternate_of` names an alternate |
| c16-alt-names-itself | c16_output_slots | `alternate_of` names itself |
| c16-alt-names-other-slot | c16_output_slots | `alternate_of` names another slot's primary |
| c16-alt-on-primary | c16_output_slots | a primary carries `alternate_of` |
| c16-alt-dangling | c16_output_slots | `alternate_of` names no output |
| c06g-tolerance-below-half-spread | c06_cost_arithmetic | a tolerance under half the spread |
| c06h-tolerance-above-without-rule | c06_cost_arithmetic | tolerance 26 over half the spread, no rule |
| c06i-tolerance-over-cap | c06_cost_arithmetic | tolerance 100000 with a rule |
| c06k-zero-spread-zero-tolerance | c06_cost_arithmetic | identical samples, zero tolerance |
| c06j-many-bad-costs | c06_cost_arithmetic | fifteen wrong rows, three suppressed |
| reference-tolerance-25-no-rule | none | tolerance 25, no rule: passes |
| reference-tolerance-26-rule | none | tolerance 26 with a rule: passes |
| reference-tolerance-40-rule | none | tolerance 40 with a rule: passes |
| reference-tolerance-floor | none | zero spread, floored tolerance, stated rule: passes |
| c09f-readback-wrong-count | c09_run_result | the digest right, the byte count wrong |
| c09g-zero-byte-output | c09_run_result | a zero-byte file verified true |
| c06f-unpriced-operation-substring | c06_cost_arithmetic | `read` unpriced, `threads` in scope_excluded |
| reference-alternate-of | none | an alternate naming its primary: passes |
| reference-relative-output | none | a relative `out.txt`, joined and accepted: passes |
