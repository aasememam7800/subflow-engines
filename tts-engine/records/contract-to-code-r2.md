# Contract to code, r2 (26 December 2026)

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
| 32 | 5. Routing | The dispatcher routes on capability and usable cost | `tts_engine/contract.py:1352` | agree | gate c11 |

## What the table found

- Two rows disagreed before r2: the progress stage list was documented and never emitted,
  and the video input was advertised and unreachable. Both are fixed and tested.
- `README.md` disagreed with itself about concurrency: two runs in one directory never
  shared a clip namespace, which is true, and never wrote over each other's published
  files, which was false. The engine now refuses the second run by name and the sentence
  says so.
- The `cancel` row is the one where the code is weaker than the sentence: the 45 s bound
  holds only while the provider honours its own timeout. That is why the provider timeout
  belongs to the adapter and is not a value a caller can set to zero.
