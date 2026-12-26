# Conformance report

Gate 1.3.3 run at 2026-12-26T07:01:39+00:00.
Verdict: **PASS** (16 pass, 0 fail, 0 skip, 0 absent, 1 not applicable: 16 checks against the engine, 1 against the gate's own router).

## reference-fixture 1.0.0

| check | status | what it asks |
| --- | --- | --- |
| c01_calls_exist | PASS | the three calls exist and answer |
| c02_required_fields | PASS | required field names are present |
| c03_numbers_enveloped | PASS | every number is an envelope |
| c04_not_applicable | PASS | a field that does not apply is null and explained |
| c05_manifest_from_code | PASS | the manifest is generated from code |
| c06_cost_arithmetic | PASS | cost envelopes obey the arithmetic |
| c07_declared_flags | PASS | streaming, translates and cancellation are declared |
| c08_state_isolation | PASS | state lives in the given store, not beside the code |
| c09_run_result | PASS | the run result is well formed and its verification is real |
| c10_schema_exemption | PASS | a nested schema is exempt only through the registry |
| c11_routing | N/A | the dispatcher routes on capability and usable cost |
| c12_sample_provenance | PASS | every measured number names an artefact that resolves |
| c13_state_location | PASS | with no state location the engine refuses |
| c14_job_inputs | PASS | the harness sends the declared input list and a mapping is refused by name |
| c15_cost_sample_count | PASS | a measured cost carries the engine's declared min_samples |
| c16_output_slots | PASS | one primary per slot, declared kinds, files inside the job's outputs_dir |
| c17_output_file_kind | PASS | a file output's kind is a kind the contract renders |

- note (c09_run_result): corruption test: the engine reported the damaged file as not verified (1 file(s) damaged)
- note (c10_schema_exemption): run result.report: exempt from the envelope walk as registered schema 'conformance-fixture/decision/1' and validated against it (3 required keys)
- note (c11_routing): not applicable: the surfaces of the engines in this run are disjoint by design (reference-fixture takes text and produces text), so no request can reach two of them: no two of them declare the same operation, input kind and format. It stays in place for the day an engine gains an overlapping operation, input kind and format; until then it is exercised on the gate's own pair
- note (c12_sample_provenance): all 7 measured envelopes name an artefact that resolves
- note (c13_state_location): with no state location it refused: LoadError: could not construct fixture_engine:Engine: StateLocationMissing: no state location was given: the app must pass state_path, and this engine does not read a default from the user's home
- note (c14_job_inputs): a mapping-shaped inputs was refused by name: invalid_inputs job.inputs must be a list of {kind, path} objects; a mapping of kind to path is not the shape contract v1.3 declares, so this engine refuses it rather than guess which entry the caller 
- note (c15_cost_sample_count): every measured cost envelope in 1 cost entry carries at least 3 samples, the engine's own min_samples; an envelope that says it is not measured is not asked for samples
- note (c16_output_slots): every slot in 1 run result(s) has exactly one primary, every kind is one its operation declares, every path is a regular file inside the job's outputs_dir, and every size matches the file
- note (c17_output_file_kind): every one of 1 output(s) is of a file kind the contract names
