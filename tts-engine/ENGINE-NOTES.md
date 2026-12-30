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

## Fields that do not apply

| path | code | what it means |
| --- | --- | --- |
| `limits.max_minutes` | `not-enforced` | no maximum track length is enforced: a job runs until it finishes or is cancelled |
## What `verified` does not mean

`outputs[].verified` says the file was read back from disk and compared with what the run
wrote: audio decoded and its length compared with the report, subtitles parsed and their
timeline checked, the JSON parsed with its keys present. It does not say the audio is
audible. Silent, clipped or otherwise broken audio is well formed, so it verifies true;
`verify_dir` is the deeper check. A cancelled run reports its outputs with `verified`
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
| `languages[].note` | `catalogue-probed` | a catalogue has been fetched; `voices` says what it held for this language |
| `accepts[].codecs.video` | `cli-step` | the dub operation takes subtitle files; carrying a dub onto a video is a CLI step outside the run options |
| `accepts[].codecs.audio` | `output-only` | no audio input: this engine produces audio and never reads it |
| `accepts[].codecs.subtitle` | `text-file` | subtitle input arrives as a text file in one of `accepts[].encodings`, not as a codec stream |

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

## The error codes this engine emits

This engine's own list, kept in the package because a consumer branches on these
strings. The shape above is contract 1.4's; only the vocabulary is this engine's.

- `errors[]` holds `{code, detail}` objects, not strings: a stable code the app
  can branch on (`readback`, `verify`, `binary_missing`, `input_missing`,
  `inputs_malformed`, `options_malformed`, `job_malformed`, `state_path`,
  `text_language_uncovered`, `run_failed`, `no_language`,
  `unsupported_operation`, `provider_not_specified`, `provider_unknown`,
  `provider_mismatch`, `privacy_consent_required`, `provider_unavailable`,
  `catalogue_unavailable`,
  `voice_language_mismatch`, `provider_failed`, `cancelled`, `bad_timestamp`,
  `bad_encoding`, `output_busy`, `no_usable_audio`, `no_speakable_text`, `mux`,
  `video_audio_mismatch`, `track_shorter_than_source`, `video_unreadable`,
  `video_too_short`, `video_shorter_than_dub`, `output_slot_duplicate`) and a
  readable detail. A state store that cannot be written does not produce an
  error: the delivery is complete, and the code appears as a warning instead
  (`state_lock_timeout`, `state_unreadable`, `state_write`).

Four of those codes are refusals before anything is sent anywhere, and a
consumer branches on them differently from a run failure:
`provider_not_specified` means no provider was chosen — there is no default
provider, and none will be selected for the caller; `provider_unknown` means
the named provider does not exist and no substitute was used;
`provider_mismatch` means an injected provider does not match the named one;
`privacy_consent_required` means the chosen provider is online and its
privacy notice has not been affirmed or recorded.

`test_every_emitted_error_code_is_documented` requires every code the code can emit
to appear in this file, so this appendix cannot be dropped while the codes exist.
