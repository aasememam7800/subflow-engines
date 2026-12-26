# Engine contract, version 1.3

Every engine (tts, ocr, formats) presents the same four things to the app and
keeps its own code to itself. The shapes below are the whole contract; an engine
may add fields, never remove or rename one.

Version 1.3 states that a document may carry fields the contract does not name
(the gate validates the fields it names and accepts the rest), and names
`alternate_of` as an optional output field: it carries the **path** of its slot's
primary, only a non-primary may carry it, and that path is one of the run's
outputs.

Version 1.2 defines a **slot**: `(kind, language)` holds exactly one **primary**
output, and any other file in that slot is `primary: false` with a format
different from its primary's. Two files of one format in one slot is a failure.
`report` is not a file kind at all: the report travels inside the run result, and
the files a run leaves are `text` (the Markdown rendering) and `structured` (the
JSON). A file output's kind is one of `text`, `structured`, `audio`, `video`,
`subtitles`, `image`.

Version 1.1 changed the shape of `inputs`, the meaning of `live` and the type of
`state.files`, so the version string says 1.1: `inputs` is one list of
`{kind, path}` (R1), a malformed job is a failed job with a named code and never
an exception (R8), `live` means probed now rather than read from stored state
(R3), and `state.files` is a mapping from name to path (R4). R2 compares the
version as two integers, so 1.1 sorts after 1.0 without a string comparison.

## 1. Manifest - `manifest.json` in the engine directory

`manifest.json` is required and shipped in the engine directory. This engine has
always shipped it, and it is generated from the shipped measurement record, so a
cold install publishes exactly the numbers this build was verified with.

```json
{
  "contract_version": "1.3",
  "id": "tts",
  "name": "Voices and subtitle synchronisation",
  "version": "0.4.0",
  "kind": "tts",
  "operations": [
    {"id": "dub", "accepts": ["subtitles"], "produces": ["audio", "subtitles", "video"]}
  ],
  "accepts": [
    {"kind": "subtitles", "formats": ["srt", "vtt"],
     "encodings": ["utf-8", "utf-16", "cp1256", "cp1252"],
     "text_languages": ["af", "am", "ar", "az", "..."]}
  ],
  "translates": false,
  "streaming": false,
  "produces": [
    {"kind": "audio", "formats": ["wav", "mp3"]},
    {"kind": "subtitles", "formats": ["srt", "vtt"]},
    {"kind": "video", "formats": ["mp4"]},
    {"kind": "report", "formats": ["json", "md"]}
  ],
  "languages": [{"tag": "ar", "name": "Arabic", "voices": 32,
                 "needs_key": false, "provider": "edge"}],
  "voices": {"total": 309, "by_language": {"ar": 32}, "by_gender": {"Female": 150}},
  "resources": {"cpu_cores": {"value": 1, "basis": "derived", "...": "..."},
                "ram_mb": {"value": 70, "basis": "measured", "...": "..."},
                "disk_mb_per_minute": {"value": 4.1, "unit": "MB/min",
                          "basis": "measured", "tolerance": 0.62,
                          "condition": "clips dropped; does not depend on cue count"},
                "disk": {"clips_kb_per_second": {"value": 141.0,
                          "unit": "KB per second of speech", "basis": "measured",
                          "tolerance": 21.1,
                          "condition": "clips kept, wav 24 kHz mono; no cue length assumed"},
                          "clips_kb_per_cue": {"value": 297.5, "unit": "KB per cue",
                          "basis": "measured", "tolerance": 44.6,
                          "condition": "clips kept, wav 24 kHz mono; assumes 2.11 s per cue"},
                          "with_clips_mb_per_minute": {"value": 8.56, "unit": "MB/min",
                          "basis": "derived", "tolerance": 1.28,
                          "condition": "clips kept at 15 cues per minute"}},
                "external_binaries": [{"name": "ffmpeg", "min_version": "6.0"},
                                      {"name": "ffprobe", "min_version": "6.0"}],
                "network": "required", "gpu": false},
  "licence": {"id": "proprietary", "path": "LICENSE",
              "copyright": "Copyright (c) 2026 Aasem Emam. All rights reserved.",
              "dependencies_file": "THIRD_PARTY.md",
              "note": "proprietary, all rights reserved; third-party components keep their own licences, listed in THIRD_PARTY.md",
              "voices": [{"provider": "edge", "licence": "Microsoft service terms",
                          "commercial": false,
                          "note": "development use; swap the provider before shipping"}]},
  "providers": [{"id": "edge", "needs_key": false, "note": "network service"}],
  "cancellation": {"granularity": "between_units",
                   "worst_case_ms": {"value": 3.1, "basis": "measured", "...": "..."},
                   "in_flight_request_ms": {"value": 2.1, "basis": "measured", "...": "..."},
                   "external_tool_step_ms": {"value": 3.1, "basis": "measured", "...": "..."}},
  "expiry_rule": "90 days or an engine version change, whichever comes first",
  "not_applicable": {"pages": "TTS reads subtitle text, not document pages",
                     "images": "TTS does not read images"},
  "entry": {"module": "tts_engine.contract", "factory": "engine"}
}
```

`voices` in `licence` has the same shape as a provider licence entry, so the app
renders one licence line per voice and per provider without a special case.
`accepts[].encodings` is the list of character encodings a text input may arrive
in; `accepts[].codecs` is the stream kinds the engine accepts, `{video, audio,
subtitle}` to a codec name or null. They are not inferred from each other. This
engine reads no codec-level streams, so all three are null and each is explained
in `not_applicable`.

`accepts[].text_languages` is the set of text languages the provider catalogue
covers (76 today); the nine proven ones are flagged separately in `languages`.
`translates: false` is the engine's answer about text: it speaks the text it is
given, in the language of that text, and never translates. A job whose
`options.text_language` no voice covers is refused before dispatch, naming the
language. `streaming: false`: no partial audio leaves this engine; the app waits
for the files.

The numbers in the example above are **an example, not a declaration**: the
manifest is the declaration, and a figure quoted from this document is a figure
quoted from an example.

Disk cost is published as a basis rather than one track's figure, and the clip
figure names the format it was measured in (wav clips, 24 kHz mono). A provider
that returns mp3 clips writes a different number, published separately as
`clips_kb_per_cue_mp3` and derived from the bitrate rather than measured:
`resources.disk_mb_per_minute` does not depend on cue count, `clips_kb_per_cue`
does, and `with_clips_mb_per_minute` combines them at the density the measurement
used and says so. Every entry carries a tolerance. One number has one name: the
published-files figure appears only at `resources.disk_mb_per_minute`, the level
and the name the contract gives it, and nowhere else in the document.

The clip cost is published first without an assumption: `clips_kb_per_second`
(141.0 KB per second of speech, measured) and `clips_kb_per_second_mp3` (24.0 KB
per second, derived from 192 kbit/s). A per-cue figure is only meaningful once a
cue length is stated, so `clips_kb_per_cue` follows them, and its own sentence
names the length it assumes - 2.11 s of speech per cue, the length this build
measured - rather than leaving it in a condition a reader can skip. An app
planning storage uses the per-second figure against its own speech duration, or
the per-cue figure against its own cue count and length; the number a reader meets
first is the one that needs nothing else to be true. The tolerance on a measured cost envelope is
half the published range, carried at two decimals so the published tolerance is
the number the refresh rule compares against rather than a rounded stand-in.

The verifier (`verify` on a finished directory) reaches the same conclusions as
the run: it opens every output the report lists, checks each word timing against
the cue that carries it, re-fingerprints a delivered video's audio against the
dub, and compares the track against the subtitle timeline - a second reference the
run cannot edit, because the report and the files are written by the same code and
a bug that shortens both would otherwise be invisible.

`resources.ram_mb` and the disk entries are the measured working set and
scratch per minute of output, not estimates. `licence.voices[].commercial` is the
answer the app shows next to the provider choice.

## 2. Capability query

```python
capabilities(live=True) -> {
  "contract_version": "1.3", "engine": "tts", "version": "0.4.0",
  "generated_at": "2026-12-26T06:20:00Z",
  "operations": [{"id": "dub", "languages": ["ar", "en"]}],
  "languages": [{"tag": "ar", "name": "Arabic", "needs_key": false,
                 "voices": [{"id": "ar-EG-SalmaNeural", "gender": "Female",
                             "locale": "ar-EG", "provider": "edge", "needs_key": false,
                             "licence": {"provider": "edge", "commercial": false, "...": "..."},
                             "note": "Microsoft Salma Multilingual"}]}],
  "costs": [{"operation": "dub", "format": "mp3", "intent": "speak one subtitle track",
             "codecs": {"video": null, "audio": "mp3", "subtitle": null},
             "cost": {"value": 67.0, "unit": "ms per audio second",
                                  "basis": "measured", "measured_at": "2026-12-26",
                                  "expires_at": "2027-03-26", "measured_version": "0.4.0",
                                  "sample": "20 cues, 120 s", "source": "linux-ci",
                                  "derived_from": null},
             "secondary_costs": [{"value": 24.0, "unit": "KB per audio second", "...": "..."}],
             "tolerance": {"value": 16.8, "unit": "ms per audio second",
                           "basis": "derived", "expires_at": "2027-03-26",
                           "derived_from": ["50% of the 57.2 ms per audio second spread (67.0 to 124.2)"]},
             "samples": {"value": 3, "unit": "ok runs", "basis": "measured",
                         "values": [117.9, 131.5, 172.8], "...": "..."},
             "expired": false, "cost_state": "current", "usable": true,
             "note": "median of 3 ok runs, range 67.0 to 124.2 ms per audio second; refresh when a run falls outside that range by more than 28.6"}],
  "limits": {"max_parallel": 4},
  "state": {"store": "/home/u/.local/state/engine-state.json", "key": "tts",
            "files": {"engine-state.json": "/home/u/.local/state/engine-state.json"}},
  "settings_state": {"configured": true, "defaults": {"provider": "edge"}},
  "translates": false, "streaming": false,
  "cancellation": {"granularity": "between_units",
                   "worst_case_ms": {"value": 3.1, "basis": "measured", "...": "..."},
                   "in_flight_request_ms": {"value": 2.1, "basis": "measured", "...": "..."},
                   "external_tool_step_ms": {"value": 3.1, "basis": "measured", "...": "..."}},
  "refresh_after": {"value": 24, "unit": "hours", "basis": "derived", "...": "..."},
  "expiry_rule": "90 days or an engine version change, whichever comes first",
  "not_applicable": {"pages": "TTS reads subtitle text, not document pages"}
}
```

`live` has one meaning (contract v1.1, R3): this answer was probed now rather
than read from stored state. `live=True` asks the provider for its voice
catalogue and records what came back; `live=False` answers from the last
measured snapshot in the state store and touches nothing external, so the app can
render the voice list without waiting on the network. The document says which it
was in `live`, and the answer is otherwise the same shape either way.

`state.files` is a mapping from name to path (contract v1.1, R4), and it names
the store whether or not it has been written yet: the engine owns that file from
the moment it is given the path. The engine may also keep a provider cache inside
that same state directory (`cache/edge_voices.json`), and it declares only the
store, because a cache that a particular run did not need is not a file that run
wrote. Nothing is written beside the engine's own code: with no state path there
is no file cache.

## 3. Run

```python
run(job, progress=None, cancel=None) -> result
```

`job`:

```json
{"job_id": "j1", "engine": "tts", "operation": "dub",
 "inputs": [{"kind": "subtitles", "path": "/path/in.srt"}],
 "options": {"languages": [{"tag": "ar", "voice": "ar-EG-SalmaNeural"}],
             "provider": "edge", "format": "mp3"},
 "outputs_dir": "/path/out"}
```

`inputs` is one list of `{kind, path}`, and that is the only shape this engine
reads (contract v1.1, R1). The kinds it reads are `subtitles`, `subtitle`,
`srt` and `vtt`; the first subtitle input in the list is the one it speaks.

A malformed `inputs` is a failed job with a named code, never an exception
(R8): `inputs_malformed` for anything that is not a list of `{kind, path}`
objects, `input_missing` when the list carries no subtitle input. A malformed
`options` is `options_malformed`, and a job that cannot be read at all is
`job_malformed`. All three come back as `status: "failed"` with `outputs: []`.

The pre-1.1 mapping (`{"subtitles": "..."}`) is refused by name, not tolerated:
`inputs_malformed`, with a detail that says a mapping is the pre-1.1 shape and
this engine reads the list only. One shape, so tolerance cannot creep back in.
The gate harness 1.0.12 still sends that mapping; it fails against this engine
until the gate is rebuilt for 1.1, which is the correct outcome.

`result`:

```json
{"job_id": "j1", "engine": "tts", "operation": "dub", "status": "ok",
 "contract_version": "1.1",
 "outputs": [{"kind": "audio", "path": "...", "size_bytes": 254925, "format": "mp3",
              "language": "ar", "voice": "ar-EG-SalmaNeural",
              "verified": true, "readback": "decoded 12650 ms of audio"}],
 "not_applicable": {"pages": "..."},
 "routing": {"engine": "tts", "operation": "dub", "provider": "edge",
             "languages": ["ar"], "cost_state": "current", "note": "median of 3 ok runs..."},
 "metrics": {"wall_ms": 2300, "audio_ms": 12650, "cues": 4, "spoken": 4,
             "failed": 0, "placement_mean_ms": 7.5, "placement_max_ms": 20},
 "warnings": [], "errors": [], "report": "/path/report_ar.json"}
```

- `size_bytes` is a plain integer: the gate can check it against the file itself,
  so it needs no envelope. `verified` and `readback` follow the rule below.
- The state store is the app's file, and the engine treats it as one: a
  read-modify-write takes an exclusive lock on `<state>.lock`, so two processes
  cannot lose one another's update, and a lock held longer than 10 s is a named
  failure (`state_lock_timeout`) rather than a silent lost write. A state file
  that cannot be parsed is **quarantined, not refused**: it is moved aside to
  `<state>.corrupt-<timestamp>`, the engine starts from empty state, and the
  result carries the move as its first warning. Regenerating the manifest
  (`refresh_manifest(target_dir)`) writes `manifest.json` and
  `measurements.json` into the directory it is given, or into a fresh temporary
  directory, and never into the package's own directory.
- `contract_version`, `not_applicable` and `routing` are on every result,
  including the early refusals. `routing.reason` is the sentence a dispatcher can
  show ("current cost for mp3: median of 3 ok runs, range ...").
- `metrics` holds envelopes, not bare numbers, because the gate cannot check a
  cue count or a wall time against the artefact: `{"value": 2, "unit": "cues",
  "basis": "measured", ...}`.
- `errors[]` holds `{code, detail}` objects, not strings: a stable code the app
  can branch on (`readback`, `verify`, `binary_missing`, `input_missing`,
  `inputs_malformed`, `options_malformed`, `job_malformed`, `state_path`,
  `text_language_uncovered`, `run_failed`, `no_language`,
  `unsupported_operation`, `provider_unavailable`, `catalogue_unavailable`,
  `voice_language_mismatch`, `provider_failed`, `cancelled`, `bad_timestamp`,
  `bad_encoding`, `output_busy`, `no_usable_audio`, `no_speakable_text`, `mux`,
  `video_audio_mismatch`, `track_shorter_than_source`, `video_unreadable`,
  `video_too_short`, `video_shorter_than_dub`, `output_slot_duplicate`) and a
  readable detail. A state store that cannot be written does not produce an
  error: the delivery is complete, and the code appears as a warning instead
  (`state_lock_timeout`, `state_unreadable`, `state_write`).
- Verification is three things, and all three are required (contract 1.3):
  `outputs[].checks` enumerates exactly what was established for that file and
  nothing more; `verification_rule` on the result and on the manifest states what
  those checks prove; and the manifest carries `does_not_establish`, a non-empty
  list in plain words naming what `verified` does not prove. This engine's
  negative says the flag does not establish that the audio matches the text, that
  any word was spoken correctly, that a provider's voice stayed the same or is
  the voice asked for, that a reported number was measured rather than derived,
  that the picture was not edited, that the timing suits a listener, that files
  outside the outputs directory are intact, or that a covered language sounds
  native. The flag keeps its name across the fleet; the evidence and the negative
  are what make one name honest.
- `outputs[].verified` is set only after that file has been read back and
  parsed: audio is decoded again and its length compared with the report,
  subtitles are parsed and their timeline checked, the report is parsed as JSON.
  `outputs[].readback` carries the sentence from that check **and** the evidence
  that makes it checkable: "decoded 8000 ms of audio; sha256:<64 hex> of 192044
  bytes". The digest and the byte count are of the bytes on disk, so an app or a
  conformance gate can recompute both from the file rather than believe the
  sentence. A file that cannot be read back is not a delivery: it is
  `verified: false` and the job carries the reason in `errors`.
- The run refuses to start when a declared external binary is missing, naming
  the binary, the version and what to install (`resources.external_binaries[].install`),
  before any provider call.
- The run refuses text in a language no voice covers, before any provider call,
  naming the language and saying the engine does not translate.
- A language the catalogue covers but the nine-language matrix has not proven
  still runs, and the result carries a warning naming it and saying placement
  and voice quality there are unmeasured. The capability answer marks each
  language `proven: true|false`, so the app can show the same thing before a job
  is started.
- `status` is `ok`, `failed` or `cancelled`. A job with any failed unit is
  `failed` even when other units succeeded; the outputs that exist are listed.
- `progress(event)` receives `{"job_id", "stage", "done", "total", "fraction", "detail"}`
  with stages `starting`, `language`, `synthesizing`, `writing`, `verifying`,
  `muxing`, `done` - the order the run emits them, with `muxing` present only
  when a picture is carried. The names live in one tuple (`PROGRESS_STAGES`), call
  sites read their names out of it, and both emit paths (`dub._emit`, `api._emit`,
  and the engine's own emit) refuse a stage that is not in it, so the list is the
  source rather than a description of one: a typo fails the run by name instead of
  reaching the app as a string no branch matches. Those names are stable: the app
  branches on them, so a new stage is a
  contract change, not an implementation detail. `done` is emitted once, by the
  entry point that owns the whole job, after verification; one language of a
  multi-language job is not `done`. `job_id` is the job's own id, `done`/`total`
  count the units of that stage, and `fraction` is `done / total` in `[0, 1]`.
- `cancel` is a callable returning true when the app wants the job to stop. It is
  checked before each unit starts, polled every 50 ms while requests are in
  flight, and polled every 100 ms while an external tool runs. A request in
  flight is interrupted by cancelling its task, and a tool's child process is
  killed, so both cases return quickly rather than waiting out a timeout.
  Cancellation returns `cancelled` with the outputs produced so far, and the run
  waits for every worker it started before it returns, so nothing is still
  writing when the app reads the result. Two numbers are published, each with its
  condition and each measured (`tools/measure_cancel.py`):
  `in_flight_request_ms` for a cancel during a provider request, and
  `external_tool_step_ms` for a cancel during an external tool step. The wait a
  caller plans for is `worst_case_ms`: the stated `detection_bound_ms` (the 50 ms
  and 100 ms poll intervals) plus the measured `measured_return_ms`. Publishing
  only the measured part would understate it.

## 4. Numbers, expiry and re-measuring

Every number is an envelope, never a bare figure:

```json
{"value": 67.0, "unit": "ms per audio second", "basis": "measured",
 "measured_at": "2026-12-26", "expires_at": "2027-03-26",
 "measured_version": "0.4.0", "sample": "20 cues, 120 s", "source": "linux-ci",
 "derived_from": null}
```

- A `measured` envelope also carries `sample_ref`: the artefact the number came
  from, and it has to resolve. Two forms: `state/<key>` for rows in the state
  store (`state/cost_samples/dub/mp3`, `state/catalog/edge`) and
  `file:measurements.json#artefacts.<artefact>` for build-time measurements shipped with
  the engine. `measurements.json` lists each artefact with `recorded_at`,
  `evidence`, `how_to_reproduce` and `values`. A measured envelope whose ref does
  not resolve is not a measurement, and a conformance check fails on it. A sample
  string with nothing behind it is the defect this field exists to prevent.
- `basis` is one of three values:
  - `measured`: taken from a run, with `sample` and `source`;
  - `derived`: computed from named inputs in `derived_from`;
  - `policy`: a number that comes from a stated rule, not from a measurement.
    `derived_from` names the rule. A policy number presented as measured or
    derived is a false number, so it gets its own basis.
- An envelope expires **90 days after its measurement, or when the engine
  version changes, whichever comes first**. `expires_at` and
  `measured_version` are both on the envelope; the capability answer adds
  `expired: true` per cost entry so the dispatcher re-measures before routing on
  it.
- An envelope stored before this rule existed has no recorded version. It keeps
  its `measured_at`, gets `measured_version: null` with a `version_note` saying
  the version that ran is not known, and counts as expired: a freshness field
  that cannot fire is worse than one honest re-measurement. Nothing is stamped
  with the current version on the way in.
- An expired envelope is replaced by the next **ok** run, which measures it. A
  failed run never writes a cost envelope: its wall time covers work that
  produced nothing usable. This engine has no cheaper way to measure a cost, and
  a synthetic probe is not a substitute: a probe reads several times high when
  the service is slow, because per-request latency, not audio length, dominates
  a short job. Until a real run refreshes it, the dispatcher should treat the
  cost as unknown rather than route on the stale number.
- Every cost envelope carries `range: {low, high}` beside `value`: the min and
  max of the same sample set `value` is the median of, with `samples` counting
  that set. Five ok runs are kept per operation and format; fewer than three
  measurements is not a range, so `cost_state` stays `unknown` until then.
- Each cost entry carries `tolerance`: half the measured spread, so a run
  outside `[low - tolerance, high + tolerance]` is what triggers a refresh. It
  is derived from the range, not from the point, and is itself an envelope.
- `cost_state` is `current` or `unknown`; `usable` is true only for `current`;
  `note` is the sentence for a person ("median of 3 ok runs, range 117.9 to
  172.8 ms per audio second; refresh when a run falls outside that range by more
  than 27.4"). An expired envelope is never used as a number: `cost_state` is
  `unknown`, the dispatcher routes on capability and says so, and the next ok run
  measures it again. `cost_rule` is that rule as a sentence, in the manifest and
  the capability answer, and `min_samples` is the separate envelope (`3 ok runs`,
  policy) that a machine reads; a number inside the prose field would be harder
  to walk and easier to fake.
- `refresh_after` on the capability answer says how long the answer stays
  useful (24 hours): the provider catalogue changes without notice.
- A field that does not apply is present and explicitly empty. Two different
  claims, two fields: `not_applicable` maps a field that exists in this document
  and is null there to the reason it is null (`limits.max_minutes`, and
  `languages[].voices` when no catalogue has been fetched), and `scope_excluded`
  is a list of `{field, reason}` for what the engine does not handle at all
  (`pages`, `images`, `tables`, `spreadsheets`, `documents`).

### Members with no measured cost

A list never hides a member. `costs_not_measured` names every operation, format,
provider and language the engine supports that has no measured cost, each with a
reason, so a reader never has to notice a gap by counting:

```json
"costs_not_measured": [
  {"kind": "format", "operation": "dub", "format": "wav",
   "reason": "no ok run has produced this format yet; the next one measures it"},
  {"kind": "provider", "operation": "dub", "provider": "tone",
   "reason": "offline test provider used by the tests; it is not a shipping path, so no cost is measured for it"},
  {"kind": "language", "operation": "dub", "language": "af",
   "reason": "the catalogue covers this language, but no nine-language run has measured placement or voice quality in it"}
]
```

When no voice catalogue is stored yet, the capability answer still lists the nine
proven languages with `voices: null` and adds `languages_note` saying the counts
are unknown until a live query, rather than returning an empty list.

## 5. Conformance

`Engine.conformance_checks()` returns a list of `{"check", "ok", "detail"}` the
shared conformance test can read: manifest present and generated from code,
every number enveloped, `not_applicable` reasons, streaming and translates
declared, `text_languages` declared, external binaries declared, cancellation
declared, cost entries with expiry and tolerance, `refresh_after` declared,
expiry rule declared, envelopes carrying the version, and state under the
engine's own key.

## 6. State

One JSON store, one key per engine. The path is resolved in this order: an
explicit path argument, then `ENGINE_STATE_DIR`, then `INSTINCT_ENGINE_STATE`,
which is accepted only because this build environment sets it and is nothing a
user or a shipped app should use. The CLI takes `--state-dir`. **No engine chooses a location on the user's machine.** With
neither supplied, `run()` returns `failed` with "no state path supplied: the app
must set INSTINCT_ENGINE_STATE or pass a state path" (the exact detail is "no
state path supplied: set ENGINE_STATE_DIR (or pass a state path; the CLI takes
--state-dir). The engine does not choose a location on the user's machine."),
and nothing is created anywhere.

The state directory holds three things, and nothing else: `engine-state.json`
(the store), `engine-state.json.lock` (the cross-process lock a read-modify-write
takes), and `voice-cache/edge_voices.json` (the voice catalogue, disposable and
safe to delete at any time, including during a run). The cache is never written
inside the engine's own package: an engine that writes into its own install
changes the code underneath a running app, and fails outright when the install is
read-only. The manifest declares it under `cache`.

A state file that cannot be parsed is **quarantined**: it is moved to
`engine-state.json.corrupt-<timestamp>`, the engine starts clean, and the result
carries `state_quarantined` as its first warning. A state file that exists but
cannot be **read** is a different thing: nothing is moved and nothing is written
over it, the run proceeds, and the result carries `state_unreadable` as its first
warning, because the contents may be perfectly good and the read may fail for a
moment (a Windows sharing violation from a backup agent lasts a few hundred
milliseconds, so the read is retried four times before it is called unreadable).

```json
{"schema": 1, "engines": {"tts": {"defaults": {}, "costs": {}, "last_run": {}}}}
```

An engine reads and writes only its own key, and a read never creates the file.
No engine keeps a config file of its own and no engine ships UI strings: names, voices, languages and licence notes
are data in the manifest and the capability answer, and the app renders them.

## 5. Routing

The dispatcher chooses by declared capability plus measured cost and records why:

```json
{"chosen": "tts",
 "candidates": [{"engine": "tts", "eligible": true, "estimated_cost_ms": 850,
                 "reasons": ["covers ar", "no key needed", "cheapest measured cost 67 ms per audio second"]},
                {"engine": "other", "eligible": false,
                 "reasons": ["does not cover ar"]}]}
```

The reason list is shown to the user, so it must be a sentence a person can read
and a number they can check.
