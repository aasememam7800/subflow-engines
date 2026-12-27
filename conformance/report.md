# Conformance report

Gate 1.4.13 run at 2026-12-27T09:29:52+00:00.
Verdict: **FAIL** (3 pass, 9 fail, 7 skip, 0 absent, 8 not applicable: 20 checks against the engine, 8 not applicable, 1 advisory).
Contract set: 1.4 (implemented 1.4) — source: told by --contract-versions, so the layer was NOT consulted and has not confirmed it agrees.

## reference-fixture 

| check | status | what it asks |
| --- | --- | --- |
| c01_calls_exist | FAIL | the three calls exist and answer |
| c02_required_fields | FAIL | required field names are present |
| c03_numbers_enveloped | PASS | every number is an envelope |
| c04_not_applicable | PASS | a field that does not apply is null and explained |
| c05_manifest_from_code | FAIL | the manifest is generated from code |
| c06_cost_arithmetic | FAIL | cost envelopes obey the arithmetic |
| c07_declared_flags | FAIL | streaming, translates and cancellation are declared |
| c08_state_isolation | FAIL | state lives in the given store, not beside the code |
| c09_run_result | FAIL | the run result is well formed and its verification is real |
| c10_schema_exemption | PASS | a nested schema is exempt only through the registry |
| c11_routing | N/A | the dispatcher routes on capability and usable cost |
| c12_sample_provenance | SKIP | every measured number names an artefact that resolves |
| c13_state_location | FAIL | with no state location the engine refuses |
| c14_job_inputs | SKIP | the harness sends the declared input list and a mapping is refused by name |
| c15_cost_sample_count | SKIP | a measured cost carries the engine's declared min_samples |
| c16_output_slots | SKIP | one primary per slot, declared kinds, files inside the job's outputs_dir |
| c17_output_file_kind | SKIP | a file output's kind is a kind the contract renders |
| c18_name_identifier | N/A | name is an identifier, not a label the app renders |
| c19_live_volatile | N/A | live_volatile declares what live may change, both ways |
| c20_free_text | N/A | only the closed list may carry free text |
| c21_build_identity | N/A | build names the tree it was packed from |
| c22_measurement_dates | SKIP | a measured envelope is dated the day its artefact records |
| c23_refresh_window | FAIL | the window refresh_after declares is the window the engine's own envelopes carry |
| c24_not_applicable_path | N/A | an entry's field is null in every row its own path names |
| c25_published_build | N/A | a cost row published as current belongs to the machine rendering the document |
| c26_foreign_table | FAIL | an engine publishes no cost for a table it did not measure |
| c27_swallow_handlers | SKIP | handlers that return or pass on a caught error, counted by the pinned tool |
| c28_contract_text | N/A | the contract a package ships is identified by its own digest, and the fleet is compared |

**c01_calls_exist**

- `reference-fixture` field `entry`: expected an importable package answering manifest(); found LoadError: <path>/reference/fixture_engine is not a directory

- note (c01_calls_exist): judged nothing: there were no call(s) to judge (the package could not be loaded, so none was asked)
**c02_required_fields**

- `reference-fixture` field `manifest`: expected a manifest document; found absent

- note (c02_required_fields): judged nothing: there were no required field(s) to judge (there is no manifest document to read them from)
- note (c03_numbers_enveloped): judged nothing: there were no number(s) checked for an envelope to judge (every number the two documents carry)
- note (c04_not_applicable): judged nothing: there were no not_applicable entr(ies) to judge (no document declares one)
**c05_manifest_from_code**

- `reference-fixture` field `manifest`: expected a manifest the code can regenerate; found regeneration was not possible
- `reference-fixture` field `manifest.version`: expected a manifest that changes when a code-owned value changes; found no code-owned value drove it (tried none)

- note (c05_manifest_from_code): the module declares no operation list, so operation ids were proved only through the regeneration experiment
**c06_cost_arithmetic**

- `reference-fixture` field `min_samples`: expected an envelope at the top level of the manifest, with the number of ok runs a range needs; found missing
- `reference-fixture` field `costs`: expected a cost envelope for every operation, or a not_applicable entry with a reason; no costs is a finding, never a skip; found no cost entries at all

- note (c06_cost_arithmetic): judged nothing: there were no cost row(s) to judge (the answer publishes no cost row)
**c07_declared_flags**

- `reference-fixture` field `streaming`: expected a declared boolean; found missing
- `reference-fixture` field `translates`: expected a declared boolean; found missing
- `reference-fixture` field `cancellation.granularity`: expected a non-empty granularity; found None
- `reference-fixture` field `cancellation.worst_case_ms`: expected an envelope with a value; found None

- note (c07_declared_flags): judged 4 declaration(s); streaming, translates, cancellation.granularity, cancellation.worst_case_ms
**c08_state_isolation**

- `reference-fixture` field `state.store`: expected the engine names it; found missing
- `reference-fixture` field `state.key`: expected the engine names it; found missing
- `reference-fixture` field `state.files`: expected the engine names it; found missing
- `reference-fixture` field `state.key`: expected the key it writes under; found None

- note (c08_state_isolation): judged 4 state field(s); store, key, files and the key it writes under
- note (c08_state_isolation): the run wrote nothing into the state directory it was given (), and declares no state files, so where its state lives could not be confirmed
**c09_run_result**

- `reference-fixture` field `run`: expected a result document; found absent

- note (c10_schema_exemption): judged nothing: there were no document(s) to judge (manifest, capabilities and the run result, each for a schema exemption the registry does not grant)
- note (c11_routing): not applicable: the surfaces of the engines in this run are disjoint by design (reference-fixture takes nothing declared and produces nothing declared), so no request can reach two of them: no two of them declare the same operation, input kind and format. It stays in place for the day an engine gains an overlapping operation, input kind and format; until then it is exercised on the gate's own pair
- note (c12_sample_provenance): not exercised: the engine reports no measured envelope, so no provenance could be checked
**c13_state_location**

- `reference-fixture` field `no state location`: expected the gate could observe what happens; found the no-state probe produced no evidence

- note (c14_job_inputs): not exercised: no job was built, so the shape the harness sends could not be read
- note (c14_job_inputs): not exercised: no job could be built, so the mapping refusal was not exercised
- note (c15_cost_sample_count): not exercised: the engine declares no min_samples, so there is no floor to apply to a measured cost; c06 names the missing declaration
- note (c16_output_slots): not exercised: no run result was available, so no output slot could be judged
- note (c17_output_file_kind): not exercised: no output was available, so no file kind could be judged
- note (c18_name_identifier): not applicable: the engine declares None, which does not require this
- note (c19_live_volatile): not applicable: the engine declares None, which does not require this
- note (c20_free_text): not applicable: the engine declares None, which does not require this
- note (c21_build_identity): not applicable: the engine declares None, which does not require this
- note (c22_measurement_dates): not exercised: the engine reports no measured envelope, so no measurement date could be checked
**c23_refresh_window**

- `reference-fixture` field `refresh_after`: expected an envelope declaring the window a published number stays usable; found None

- note (c24_not_applicable_path): not applicable: no document declares a not_applicable entry
- note (c25_published_build): not applicable: the engine publishes no cost list
**c26_foreign_table**

- `reference-fixture` field `measurement_table`: expected a declaration of where this engine keeps its table of measurements and whether it is host-read or packaged, so the gate can construct a table the engine did not measure; found no measurement_table declaration: the foreign leg cannot be constructed, so nothing here says what this engine does with another machine's table

- note (c26_foreign_table): no measurement_table declaration: the foreign leg is refused by name, not skipped, because a skip and a pass look the same
- note (c27_swallow_handlers): not exercised: the handler sweep tool is not wired into this gate: no digest is pinned in conformance/baselines/, so the count of handlers that return or pass on a caught error was not made here. It is reported rather than omitted, because a count nobody made and a count of zero look the same in a report that leaves the row out
- note (c28_contract_text): not applicable: this package ships no CONTRACT.md at its root, so there is no text to identify
