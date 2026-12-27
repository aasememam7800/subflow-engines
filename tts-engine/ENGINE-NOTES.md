# ENGINE-NOTES — the explanations that used to live in fields

Contract 1.4 closes the list of fields that may carry free text, so the sentences that
explained a value moved here. A field carries a record; this file carries the words a
person needs once, in one place. Nothing here is rendered by the app.

## External binaries

There is no bundled-path fallback, by design: a path that exists only on the machine
that built the engine masks a missing binary. So the app must make `ffmpeg` and
`ffprobe` findable before a job runs, by putting its tools folder on the child's
`PATH` or by setting `TTS_FFMPEG` and `TTS_FFPROBE`. An explicit setting beats `PATH`;
`PATH` is the fallback for a machine that already has ffmpeg installed.

| field | code | what it means |
| --- | --- | --- |
| `resources.external_binaries[].install` | `apt-or-brew` | `apt install ffmpeg` on Debian/Ubuntu, `brew install ffmpeg` on macOS |
| `resources.external_binaries[].install` | `with-ffmpeg` | `ffprobe` ships inside the ffmpeg package; installing ffmpeg is enough |

## The one limit, and the fields that do not apply

`limits.max_minutes` is a policy envelope of 240 minutes, derived from `MAX_TRACK_MS`
(four hours): a longer track is refused before any work starts. It is published, not
empty, and it carries no `not_applicable` entry. Only the fields that genuinely do not
apply are present and empty, each with the code that says why.

## An assertion that read as a specification and worked as a defence

`tests/test_contract.py:43` used to read
`assert manifest["limits"]["max_minutes"] is None  # present and explicitly empty`.
The comment is the part that matters. It states the false claim as the intended shape,
so the test did not merely tolerate a contradiction - it required it, and every green
run re-certified that there was no limit while `dub.py` refused tracks over four hours.
It came from the round that wrote the 1.4 contract surface, where "fields that do not
apply are present and explicitly empty" was the rule and `max_minutes` was assumed to be
one of them without checking the code for a limit.

The pattern to recognise: an assertion about a field's *shape* reads like a
specification, so a reviewer takes it as one and a failure gets "fixed" by restoring the
shape. Before pinning a field as empty, null or absent, ask the code what it does with
that field; if the code enforces something, the empty value is the claim to fix, not the
test to restore. A test that pins the answer the document already gives cannot catch the
document being wrong.
## Progress stages

The stage a caller receives in a progress callback. One language of a multi-language job is
not `done`; `done` is the whole run, after verification.

| stage | what it means |
| --- | --- |
| `starting` | the job was accepted and the input is being read |
| `language` | work on one language of the job is starting |
| `synthesizing` | cues are being spoken |
| `writing` | clips are being written and the track assembled |
| `verifying` | the produced files are being read back and compared |
| `muxing` | the track is being carried onto the caller's picture |
| `done` | the whole run finished, after verification |

## Output checks

`outputs[].checks` names which checks held for a file, and `verified` is true only when all
of them did. Two names carry their tolerance in the name:
`duration_matches_report_within_<tol>ms` and `starts_match_subtitle_within_<ms>ms`.

| check | what it means |
| --- | --- |
| `decoded` | the audio or video file decoded without error |
| `samples_present` | the decoded audio had samples in it |
| `audible` | the decoded audio is not silent |
| `duration_matches_report_within_<tol>ms` | the file's measured length is within the tolerance of the reported length |
| `parsed` | the subtitle file parsed as a subtitle file |
| `timeline_ok` | cue starts and ends are ordered and non-negative |
| `cue_count_matches_report` | the file holds the number of cues the report says |
| `cue_count_matches_subtitle` | the word-timing file holds one cue per source cue |
| `timings_in_order` | the word timings advance |
| `starts_match_subtitle_within_<ms>ms` | each cue starts within the tolerance of the source |
| `word_timings_inside_their_cue` | no word timing runs past its cue's end |
| `read` | the file was read |
| `non_empty` | the file has content |
| `present` | the file exists at the name the report gives |
| `json_parsed` | the file parsed as JSON |
| `required_keys_present` | the JSON carries the keys the contract names |
| `text_matches_report` | the rendered text matches the report it was rendered from |
| `track_reaches_last_cue` | the audio reaches the end of the last cue |
| `audio_track_matches_dub` | the picture's audio track is the dub, not the original |

## The other code fields

Small vocabularies that are not a table of their own but that a caller reads in an answer.

| field | code | what it means |
| --- | --- | --- |
| `costs[].conditions.per` | `second-of-speech` | the cost is per second of speech, not per second of audio |
| `costs[].conditions.see` | `clips_kb_per_second` | a cross-reference: this number is that per-second figure times the measured speech per cue |
| `costs[].conditions.see` | `clips_kb_per_second_mp3` | the same cross-reference for the mp3 clip format |
| `cancellation.how` | `polled-50ms` | a cancel is noticed by polling every 50 ms while a provider request is in flight |
| `costs[].intent` | `dub-one-track` | the operation dubs one subtitle file into one synchronized track |
| `costs[].why` | `format-granularity` | the row is priced per output format |
| `envelopes[].source` | `linux-ci` | the number was measured on the Linux CI runner |

## Machine identity

`build_identity` in the manifest says which machine rendered a number, and it is not the build
value: a build is a digest over the files the package ships, so it travels inside the package and
says the same thing everywhere. The identity is the sha256 of the content of every external binary
the engine runs - ffmpeg first, ffprobe beside it, because the duration and the track checks both
come from them - taken over the lines `<name> <sha256>`, sorted by name, and cut to 16 hex. A
version string would not do: two builds of one ffmpeg version can return different durations for
the same audio. The located path is not published, because a machine path is true on one machine.
When no binary can be located, `identity` is null, `current` is false and `reason` says what could
not be found; a row measured on a machine that cannot be named is published as not current rather
than stamped with a guess.

**What this block does not answer.** It tells you which binaries rendered the numbers, and whether
the engine could locate any at all. It does not tell you whether they are the binaries YOU have:
on a box with a different ffmpeg, `current` stays true, because `current` is about whether the
engine could name its own binaries, not about whether they match yours. So the one question a
reader most wants - were these numbers rendered by what I am running - is answerable by comparing
`build_identity.binaries[].sha256` with the digests of your own binaries, and is not answered for
you here. A flag for it would need its own meaning and is a contract change, not a build detail.

## Cancellation granularity

| code | what it means |
| --- | --- |
| `mid_unit` | a cancel lands mid-unit: it is polled during work (every 50 ms while a provider request is in flight, every 100 ms while an external tool runs) and interrupts that work rather than waiting for the next boundary, and a cancelled run publishes nothing partial |

## What `verified` does not mean

`outputs[].verified` says the file was read back from disk and compared with what the run
wrote: audio decoded and its length compared with the report, subtitles parsed and their
timeline checked, the JSON parsed with its keys present. It does not say the audio is
audible. Silent, clipped or otherwise broken audio is well formed, so it verifies true;
`verify_dir` is the deeper check. It expects the directory a CLI run produces, with `report.json` at the top; a library run writes one directory per language, each carrying its own `report.json`, and that layout is chosen by the `languages_dir` parameter (`dub.py:1095`). Hand it the language directory, not the parent. A cancelled run reports its outputs with `verified`
false, an empty `checks` list, and a readback that says the file was not read back.

## What publishing replaces

Publishing writes fixed names, so a run replaces whatever sits at those names in the
caller's directory, and with `keep_clips` a successful rerun replaces the previous run's
kept clips rather than keeping both. The clip directory's name is a digest of the
subtitle's absolute path, the voice, the prefix and the cue texts, so two runs that
collide are the same logical run. If a caller needs both, it chooses a different
`file_prefix` or a different output directory.

| `languages[].voices` | `no-catalogue-yet` | null until a live query has fetched the catalogue |
| `languages[].note` | `no-catalogue-yet` | this language's voices are null because no catalogue has been fetched |
| `languages[].note` | `catalogue-probed` | this run probed the service; `voices` says what it returned for this language |
| `languages[].note` | `catalogue-cached` | a catalogue was read from the state store; this run did not probe |
| `accepts[].codecs.video` | `cli-step` | the dub operation takes subtitle files; carrying a dub onto a video is a CLI step outside the run options |
| `accepts[].codecs.audio` | `output-only` | no audio input: this engine produces audio and never reads it |
| `accepts[].codecs.subtitle` | `text-file` | subtitle input arrives as a text file in one of `accepts[].encodings`, not as a codec stream |
| `costs[].codecs.video` | `no-video` | a cost entry carries no video codec: video is produced by the CLI step, not by the measured run |

## Cache

| field | code | what it means |
| --- | --- | --- |
| `cache.safe_to_delete` | `any-time` | safe at any time, including during a run: a run that finds no catalogue queries the service and rewrites the file |
| `cache.rebuilt_by` | `next-live-query` | the next live capability query, or the next run |

## Units

`unit` is a token, not a sentence: `KB/s`, `KB/cue`, `MB/min`, `ms`. "KB per second of
speech" was a sentence doing a token's job, and the qualifier it carried ("of speech",
not of audio) is in the basis of the number it belongs to.

## Measurement conditions

The conditions that used to be one sentence per number are now fields on the number:
`codec`, `sample_rate_hz`, `channels`, `basis`. Read them together: a figure without
them is a figure about nothing in particular.

---

## The codes a run result carries

`errors[]` holds `{code, detail}` objects, not strings: a stable code the app can branch on
and a readable detail. `warnings[]` holds strings that begin with one of the same codes. It
is one namespace, not two: a state store that cannot be written does not fail a delivery
that is already complete, so the code that would be an error on another path arrives as a
warning here. Every code below is a row a caller can look up, and a code that is not in this
table is not one this engine emits.

| code | lands in | what it means |
| --- | --- | --- |
| `bad_encoding` | `errors[]` | the subtitle file does not decode as the encoding named or guessed; pass `encoding` |
| `bad_timestamp` | `errors[]` | a subtitle timestamp past the hour, minute or second limit for one file |
| `binary_missing` | `errors[]` | a binary the engine needs, ffmpeg or ffprobe, is not on the path |
| `cancelled` | `errors[]` | the caller's cancel returned true before the next unit of work |
| `catalogue_unavailable` | `errors[]` | the voice catalogue could not be read |
| `input_missing` | `errors[]` | an input path in the job does not exist |
| `inputs_malformed` | `errors[]` | `inputs[]` is not a list of `{kind, path}` |
| `job_malformed` | `errors[]` | the job itself is not an object of the required shape |
| `measure_failed` | `errors[]` | the machine could not measure a file it had in hand, so the run reports the measurement rather than a verdict about the document |
| `mux` | `errors[]` | the video track could not be written |
| `no_language` | `errors[]` | no language was requested and none could be inferred |
| `no_speakable_text` | `errors[]` | a cue held nothing a voice can say |
| `no_usable_audio` | `errors[]` | no cue produced usable audio: every cue failed or produced nothing usable, and nothing was published |
| `options_malformed` | `errors[]` | `options` is not an object, or carries a value the engine refuses |
| `output_busy` | `errors[]` | the output directory is held by another run |
| `output_slot_duplicate` | `errors[]` | two primary files claim one (kind, language) slot |
| `provider_failed` | `errors[]` | an exception of a type the run does not classify escaped the run body; a backstop, not a description of a provider |
| `provider_unavailable` | `errors[]` | the provider could not be reached or refused the request |
| `readback` | `errors[]` | a file the run wrote did not read back as what was written |
| `run_failed` | `errors[]` | the run ended with errors and no usable delivery |
| `state_lock_timeout` | `warnings[]` | another process held the state lock; the run's cost was not recorded |
| `state_path` | `errors[]` | the state store path cannot be used |
| `state_unreadable` | `warnings[]` | the state store could not be read; the run's cost was not recorded |
| `state_write` | `warnings[]` | the state store could not be written; the run's cost was not recorded |
| `text_language_uncovered` | `errors[]` | the text's script is not covered by the language chosen |
| `track_shorter_than_source` | `errors[]` | the audio track is shorter than the source it dubs |
| `unsupported_operation` | `errors[]` | the job asked for an operation this engine does not have |
| `verify` | `errors[]` | the engine's own verification of its output failed |
| `video_audio_mismatch` | `errors[]` | the muxed audio is not the track the dub produced |
| `video_shorter_than_dub` | `errors[]` | the video runs shorter than the dub's audio |
| `video_too_short` | `errors[]` | the video is below the length this engine dubs |
| `video_unreadable` | `errors[]` | the video container could not be probed for its length |
| `voice_language_mismatch` | `errors[]` | the voice does not speak the language asked for |

`test_every_emitted_error_code_is_documented` requires every code the code can emit
to appear in this file, so this appendix cannot be dropped while the codes exist.
