# Contract to code, r3 (26 December 2026)

One row per normative sentence of `CONTRACT.md`, the line that implements it, and
whether the two agree. The line numbers are this archive's own: a reader holding the
archive can open each one.

| # | contract section | sentence | implemented at | verdict | test, or the note that matters |
| --- | --- | --- | --- | --- | --- |
| 1 | 1. Manifest | The manifest is generated from code, not hand-written | `tts_engine/contract.py:396` | agree | `test_the_shipped_manifest_equals_what_the_code_generates_from_a_cold_state` compares the shipped file with a cold regeneration |
| 2 | 1. Manifest | The operation, its accepted input and its produced kinds are declared in code | `tts_engine/contract.py:396` | agree | the gate's c05 regenerates the manifest from code |
| 3 | 1. Manifest | `licence` carries the voice service's commercial status | `tts_engine/contract.py:116` | agree | per voice family |
| 4 | 2. Capability | `live` means probed now, not read from stored state (R3) | `tts_engine/contract.py:578` | agree |  |
| 5 | 2. Capability | A field that does not apply is present and explicitly empty | `tts_engine/contract.py:103` | agree | gate c04 |
| 6 | 2. Capability | `state.files` is a mapping from name to path (R4) | `tts_engine/contract.py:660` | agree |  |
| 7 | 2. Capability | Every cost entry carries value, range, tolerance, cost_state and note | `tts_engine/contract.py:1106` | agree | gate c06 and c15 |
| 8 | 2. Capability | `expired` and `refresh_after` let the dispatcher re-measure before routing | `tts_engine/contract.py:261` | agree |  |
| 9 | 3. Run | `inputs` is one list of {kind, path}; a mapping is refused by name (R1, R8) | `tts_engine/contract.py:47` | agree | gate c14 sends the mapping and reads the refusal |
| 10 | 3. Run | The kinds read are subtitles, subtitle, srt, vtt, plus a video item that carries the dub | `tts_engine/contract.py:780` | agree | video was advertised and unreachable before r2; `test_video_input_is_muxed_and_read_back` proves the path now |
| 11 | 3. Run | A malformed job is a failed job with a named code, never an exception (R8) | `tts_engine/contract.py:1343` | agree | every early refusal in `_run()` returns that shape |
| 12 | 3. Run | `errors[]` carries a stable code the app can branch on | `tts_engine/contract.py:1338` | agree | r2 added provider_unavailable, catalogue_unavailable, voice_language_mismatch, provider_failed, cancelled, bad_timestamp, bad_encoding, output_busy, no_usable_audio |
| 13 | 3. Run | The run refuses to start when a declared external binary is missing or too old | `tts_engine/contract.py:1121` | agree | r2: resolves the same executable the audio layer runs, so TTS_FFMPEG/TTS_FFPROBE are honoured, and compares the reported version with the declared minimum (`tts_engine/audio.py:48`, `tts_engine/audio.py:57`) |
| 14 | 3. Run | The run refuses text in a language no voice covers, before any provider call | `tts_engine/contract.py:863` | agree |  |
| 15 | 3. Run | `outputs[].verified` is set only after the file is read back | `tts_engine/verify.py:105` | agree | `verify_dir` at tts_engine/verify.py:166; gate c09 damages files and reads the answer |
| 16 | 3. Run | `status` is ok, failed or cancelled; any failed unit makes the job failed | `tts_engine/contract.py:986` | agree |  |
| 17 | 3. Run | `progress(event)` carries job_id, stage, done, total, fraction, detail | `tts_engine/dub.py:156` | agree | r2 implemented it; `test_progress_events_follow_the_documented_shape` asserts the exact key set |
| 18 | 3. Run | The stage names are stable and listed in the contract | `tts_engine/dub.py:78` | agree | one constant; the test asserts it equals the documented list |
| 19 | 3. Run | `done` is emitted once, by the entry point that owns the job | `tts_engine/contract.py:1013` | agree | api's own terminal event at tts_engine/api.py:109; r2 removed the per-language `done`, which put `done` before `verifying` |
| 20 | 3. Run | Cancel returns with the outputs produced so far | `tts_engine/dub.py:220` | agree | contract turns it into `cancelled` at tts_engine/contract.py:881 |
| 21 | 3. Run | Cancel does not interrupt a request in flight, and the worst case is bounded | `tts_engine/dub.py:293` | agree | r2: the run cancels and awaits every worker before returning, and the Edge timeout at tts_engine/providers/edge.py:98 bounds one request at 40 s, which is where the manifest's 45000 ms policy number comes from |
| 22 | 3. Run | Nothing is published until the whole set exists | `tts_engine/dub.py:396` | agree | `_publish` at tts_engine/dub.py:413 runs after the check, from a staging directory |
| 23 | 3. Run | One run at a time in one output directory | `tts_engine/dub.py:113` | agree | r2: a second run fails at once with `output_busy`; a lock whose holder is gone is stale after six hours |
| 24 | 3. Run | A run that produced no usable speech fails and publishes nothing | `tts_engine/dub.py:44` | agree | r2: the last good set in that directory stands |
| 25 | 4. Numbers | Every number is an envelope with value, unit, basis, dates and version | `tts_engine/contract.py:159` | agree | gate c03 and c06 |
| 26 | 4. Numbers | A measured envelope names a sample_ref that resolves | `tts_engine/contract.py:1224` | agree | gate c12 |
| 27 | 4. Numbers | `refresh_manifest` regenerates the record where it is told, never beside the package | `tts_engine/contract.py:554` | agree | the record builder is `measurements_record` at tts_engine/contract.py:492; `test_refresh_manifest_never_writes_beside_the_package` asserts the package files keep their mtime |
| 28 | 6. State | The engine reads and writes only its own key in the app's store | `tts_engine/state.py:201` | agree |  |
| 29 | 6. State | A read-modify-write runs under a lock other processes honour | `tts_engine/state.py:154` | agree | `update` at tts_engine/state.py:204; a lock held past the deadline is a named `state_lock_timeout` |
| 30 | 6. State | A corrupt state file is quarantined, not refused | `tts_engine/state.py:85` | agree | r2: moved to `<state>.corrupt-<timestamp>`, the engine starts clean, and `run()` puts the move first in `warnings` |
| 31 | 6. State | No state path is a named refusal, never an invented location | `tts_engine/state.py:44` | agree | gate c13; the code is at tts_engine/contract.py:760 |
| 32 | 5. Routing | The dispatcher routes on capability and usable cost | `tts_engine/dispatch.py` `dispatch()` | agree | gate c11 |

| 33 | 1.2 slots | A slot is (kind, language) and holds exactly one primary file | `tts_engine/contract.py` outputs loop (`primary`, `alternate_of`) and the `output_slot_duplicate` guard | agree | `test_every_output_declares_one_primary_per_slot` |
| 34 | 1.2 slots | A second file in a slot is an alternate with a different format | same loop | agree | the same test asserts the alternate's format differs from the primary's |
| 35 | 1.2 kinds | `report` is not a file kind; the files are `text` and `structured` | `tts_engine/contract.py` kind map and `produces` | agree | the test asserts every output kind is one of the six |
| 36 | 3. Run | A picture that cannot hold the dub is refused before synthesis, with both numbers and the word estimate | `tts_engine/dub.py` `VideoTooShort` and the check in `dub_file` | agree | `test_a_picture_too_short_for_the_text_refuses_before_synthesis` |
| 37 | 3. Run | Padding the picture is opt-in and the result says it happened | `tts_engine/mux.py` `pad_picture_ms`, and the warning in `tts_engine/contract.py` | agree | `test_padding_the_picture_is_opt_in_and_the_result_says_so` |
| 38 | 3. Run | A late catch has its own code, separate from a readback failure | `tts_engine/contract.py` `video_shorter_than_dub` | agree | `test_a_run_caught_late_has_its_own_code` |
| 39 | 3. Run | One `starting` event per job, from the entry point that owns it | `tts_engine/contract.py` `emit("starting"`, `tts_engine/api.py` | agree | `test_one_starting_event_per_run` |
| 40 | 4. Numbers | Disk cost is a basis with tolerances, not one track's figure | `tts_engine/contract.py` `disk_basis()` | agree | `test_the_disk_cost_is_published_as_a_basis_with_its_conditions` |
| 41 | 4. Numbers | The cancel bound is two measured numbers, each with its condition | `tts_engine/contract.py` `cancellation_answer()` | agree | `tools/measure_cancel.py`, and the capabilities test reads both entries |
| 42 | 6. State | The state directory holds the store, its lock and a disposable cache, and nothing else | `tts_engine/state.py`, `tts_engine/providers/edge.py` `cache_dir_beside_state` | agree | `test_a_state_directory_is_written_inside_and_nothing_else`, `test_the_cache_location_is_inside_the_state_directory` |
| 43 | 6. State | An unreadable state file is reported, never moved or overwritten | `tts_engine/state.py` `_read` and `update` | agree | `test_an_unreadable_state_file_is_reported_and_never_moved` |
| 44 | 6. State | A state write that fails is a warning, never an exception after the files are published | `tts_engine/contract.py` state write block | agree | `test_a_busy_state_store_does_not_take_the_delivery_with_it` |

| 45 | 3. Run | The delivered track is checked against the subtitle timeline it was given, and the reference is the cues that are actually spoken | `tts_engine/contract.py` `source_end_ms` (built from `subtitles_mod.sanitize_cues`) and the `track_shorter_than_source` check | agree | `test_a_track_cut_short_with_the_report_edited_to_match_is_caught` |
| 46 | 3. Run | The audio inside a muxed video is the dub that was muxed, not merely the same length | `tts_engine/verify.py` `track_fingerprint` / `fingerprints_match`, used in `tts_engine/contract.py` as `video_audio_mismatch` | agree | `test_a_video_carrying_the_original_audio_is_caught` |
| 47 | 3. Run | Every output the report lists is opened and checked | `tts_engine/verify.py` `verify_dir` (`outputs_check`) | agree | `test_every_output_is_opened_not_only_the_wav` |
| 48 | 3. Run | A damaged report is a verdict, not an exception | `tts_engine/verify.py` `verify_dir` report read | agree | `test_a_corrupt_report_is_a_verdict_not_a_crash` |
| 49 | 4. Numbers | The audio length tolerance is each format's own granularity, stated in the manifest | `tts_engine/verify.py` per-format tolerance, `tts_engine/contract.py` `audio_length_tolerance` | agree | `test_a_duration_gap_just_under_the_old_tolerance_is_caught` |
| 50 | 3. Run | A subtitle file with nothing but sound descriptions says so | `tts_engine/dub.py` `NoSpeakableText`, `tts_engine/contract.py` `no_speakable_text` | agree | `test_a_file_of_sound_descriptions_says_so` |

## What the table found

- Two rows disagreed before r2: the progress stage list was documented and never emitted,
  and the video input was advertised and unreachable. Both are fixed and tested.
- `README.md` disagreed with itself about concurrency: two runs in one directory never
  shared a clip namespace, which is true, and never wrote over each other's published
  files, which was false. The engine now refuses the second run by name and the sentence
  says so.
- The `cancel` row was the weakest in r2: the published bound was a policy number that
  described neither case. In r3 both cases are measured (a request in flight, and an
  external tool step) and the child process is killed, so the sentence and the code agree
  and a reader can reproduce both numbers with `tools/measure_cancel.py`.
- r3 added the 1.2 rows: slots and primaries, the file kinds, the video refusal, the
  padding opt-in, the disk basis, the two cancel numbers, and the state rules that came
  out of the layer-3 findings.
