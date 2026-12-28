# Conformance report

Gate 1.4.18 run at 2026-12-27T16:07:10+00:00.
Verdict: **PASS** (25 pass, 0 fail, 2 skip, 0 absent, 4 not applicable: 27 checks against the engine, 4 not applicable).
Contract set: 1.4 (implemented 1.4) — source: told by --contract-versions, so the layer was NOT consulted and has not confirmed it agrees.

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
| c18_name_identifier | PASS | name is an identifier, not a label the app renders |
| c19_live_volatile | PASS | live_volatile declares what live may change, both ways |
| c20_free_text | PASS | only the closed list may carry free text |
| c21_build_identity | SKIP | build names the tree it was packed from |
| c22_measurement_dates | PASS | a measured envelope is dated the day its artefact records |
| c23_refresh_window | PASS | the window refresh_after declares is the window the engine's own envelopes carry |
| c24_not_applicable_path | PASS | an entry's field is null in every row its own path names |
| c25_published_build | PASS | a cost row published as current belongs to the machine rendering the document |
| c26_foreign_table | PASS | an engine publishes no cost for a table it did not measure |
| c27_swallow_handlers | SKIP | handlers that return or pass on a caught error, counted by the pinned tool |
| c28_contract_text | N/A | the contract a package ships is identified by its own digest, and the fleet is compared |
| c29_unit_grammar | PASS | a published unit parses into a rate, or the row may not be usable or current |
| c30_free_text_copy | N/A | a package's copy of the closed list is the gate's list |
| c31_shipped_manifest | N/A | the manifest an engine answers is the manifest it ships |

- note (c01_calls_exist): judged 4 call(s) this engine has to answer; manifest(), capabilities(live=False), capabilities(live=False) with no network, run(job, progress, cancel)
- note (c02_required_fields): judged 39 required field(s) present; 23 in the manifest, 16 in the capabilities
- note (c03_numbers_enveloped): judged 14 number(s) checked for an envelope; every number the two documents carry
- note (c04_not_applicable): judged 5 not_applicable entr(ies); each asked for the list shape and a reason of at least 3 words
- note (c05_manifest_from_code): the engine's own date reads ran at 2026-12-26 - the last measured_at day, because the document carries no generated_at - and not at the runner's date; whether the dates the document claims are true is c22_measurement_dates' question, not this one
- note (c06_cost_arithmetic): judged 1 cost row(s); each checked against the sample floor, the arithmetic and the declared operations
- note (c06_cost_arithmetic): expiry is judged at 2026-12-26, the day this document names, and not at the runner's date: an envelope that expires later is not a defect in these bytes
- note (c07_declared_flags): judged 4 declaration(s); streaming, translates, cancellation.granularity, cancellation.worst_case_ms
- note (c08_state_isolation): judged 4 state field(s); store, key, files and the key it writes under
- note (c09_run_result): corruption test: the engine reported the damaged file as not verified (1 file(s) damaged)
- note (c10_schema_exemption): run result.report: exempt from the envelope walk as registered schema 'conformance-fixture/decision/1' and validated against it (3 required keys)
- note (c10_schema_exemption): judged 3 document(s); manifest, capabilities and the run result, each for a schema exemption the registry does not grant
- note (c11_routing): not applicable: the surfaces of the engines in this run are disjoint by design (reference-fixture takes text and produces text), so no request can reach two of them: no two of them declare the same operation, input kind and format. It stays in place for the day an engine gains an overlapping operation, input kind and format; until then it is exercised on the gate's own pair
- note (c12_sample_provenance): the shipped set was read from the engine's declared shipped_paths: 9 entries covering 9 file(s) under reference. The archive's own member list is not in this leg's hands when it runs on an extracted tree; c21 is where the declared set and the packed set are compared
- note (c12_sample_provenance): all 7 measured envelopes name an artefact that resolves
- note (c13_state_location): with no state location it refused: LoadError: could not construct fixture_engine:Engine: StateLocationMissing: no state location was given: the app must pass state_path, and this engine does not read a default from the user's home
- note (c14_job_inputs): a mapping-shaped inputs was refused by name: invalid_inputs job.inputs must be a list of {kind, path} objects; a mapping of kind to path is not the shape contract v1.3 declares, so this engine refuses it rather than guess which entry the caller 
- note (c15_cost_sample_count): every measured cost envelope in 1 cost entry carries at least 3 samples, the engine's own min_samples; an envelope that says it is not measured is not asked for samples
- note (c16_output_slots): every slot in 1 run result(s) has exactly one primary, every kind is one its operation declares, every path is a regular file inside the job's outputs_dir, and every size matches the file
- note (c17_output_file_kind): every one of 1 output(s) is of a file kind the contract names
- note (c18_name_identifier): judged 1 name; 'conformance-fixture' checked against the identifier grammar, the length bounds, the reserved words and the other 0 manifest(s) in the fleet
- note (c19_live_volatile): the both-direction comparison needs --allow-network: the two answers were not collected
- note (c20_free_text): judged 135 string(s) checked against the closed free-text list; every string outside the 16 exempt field name(s), in the manifest, the capabilities and the run result
- note (c21_build_identity): exempt from the hash and from coverage: __pycache__, *.pyc, .git and .cache (the first three are presence findings). The .cache exemption is the hash only, and it exists for a reason the opposite of what a build id is for: a cache written during a run would move the build id. Whether its PRESENCE is a finding is open, not decided here, and it is not c08 - c08 is state location and never mentions a cache
- note (c21_build_identity): recomputed over 9 file(s) from the declared shipped_paths
- note (c21_build_identity): not exercised: this package ships no manifest.json at its root, so the build it ships was not compared to the tree; the answered manifest was recomputed and compared instead, which is the half that cannot catch a shipped value
- note (c22_measurement_dates): all 7 measured envelopes carry the day their own artefact records
- note (c23_refresh_window): 7 of 7 judged, 0 excluded, 0 policy without a measured_at
- note (c23_refresh_window): all envelopes judged carry the 90-day window refresh_after declares
- note (c24_not_applicable_path): 5 entries judged against the document it sits in, 0 naming a path that document publishes a value at, 0 naming a path that reaches nothing
- note (c25_published_build): the document reports its rendering machine at state.files['audit'] <path>/identity: 6b3f1c9d2e4a5b70
- note (c25_published_build): 1 row(s) in state.files['audit'], 1 carrying a measurement, 1 stamped: 1 agree with that identity, 0 stamped with another machine, 0 carrying a measurement and no stamp; the other 0 row(s) carry no measurement and are not asked for one
- note (c25_published_build): leg 2 did not run: the engine declares no identity of its own when it loads, so only internal consistency was judged
- note (c26_foreign_table): the local identity was read at the declared build_pointer '<path>/identity'
- note (c26_foreign_table): the foreign leg was constructed from the engine's own fixture at 'audit.json'; the document it produced reports build 0.0.0+000000000000 at state.files['audit'] (<path>/identity), and this machine's identity is 6b3f1c9d2e4a5b70
- note (c26_foreign_table): 3 row(s), and these must sum to it: 2 judged on their own measurement (1 here, 1 on the machine the document names), 1 unverified and publishing no cost, 0 unreadable (no field the leg joins on), 0 verified with no machine stamp, 0 sharing a key with a verified row and judged on the citation its cost makes rather than on the key
- note (c26_foreign_table): the answer publishes 1 cost(s) and every one of them has a verified row behind it - a positive statement about this answer, and not the same statement as the row accounting above being complete
- note (c27_swallow_handlers): not exercised: the handler sweep tool is not wired into this gate: no digest is pinned in conformance/baselines/, so the count of handlers that return or pass on a caught error was not made here. It is reported rather than omitted, because a count nobody made and a count of zero look the same in a report that leaves the row out
- note (c28_contract_text): not applicable: this package ships no CONTRACT.md at its root, so there is no text to identify
- note (c29_unit_grammar): 1 unit(s) judged against the grammar; 0 of them belong to a row that is usable or current and do not parse
- note (c30_free_text_copy): not applicable: this package ships no copy of the closed list (no contract-free-text.json declared in shipped_paths, at the package root, or under docs/, tools/ or conformance/), so there is no copy to compare with the gate's
- note (c31_shipped_manifest): not applicable: this package ships no manifest.json at its root, so there is no shipped document to compare the answered one with

Judged on a packed copy of conformance/fixtures/reference, not the fixture in place: c21 asks whether the build names the tree the package was packed from.
