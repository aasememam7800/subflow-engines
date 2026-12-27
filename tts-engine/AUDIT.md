# Audit - 26 December 2026 (second pass, after the independent review)

Environment: Python 3.10.12, numpy 2.2.6, edge-tts 7.4.2, ffmpeg 8.1.3, Linux.
Voices came from the live Edge service. Nothing here touched the app's tree.

## 1. Corrections to the first audit

Two claims in the first audit did not hold and are withdrawn:

- **"Rendered length equals the declared length exactly (0 ms)."** That was a
  tautology: the declared length allocates the buffer and the WAV is written from
  it. It proves the writer, not the sync. The real measures are the placement
  error below.
- **"Onset error 20-44 ms."** That measured the audible attack, including the
  25 ms guard band the trim keeps, not jitter. With each clip's own attack
  subtracted, placement error is **0-10 ms** (mean 0.0-7.5 ms per run), and the
  reviewer's envelope cross-correlation independently found 0 ms on the cues it
  could match.

## 2. Test suite

| run | command | result |
| --- | --- | --- |
| offline | `python3 -m pytest -q tests/` | **234 passed, 5 skipped** (27 s) |
| live | `RUN_LIVE_TTS=1 python3 -m pytest -q tests/` | **239 passed, 0 skipped** (38 s) |

The five skipped offline are the live tests: four in `tests/test_edge_live.py`
and the punctuation test in `tests/test_review4.py`, which speaks two Arabic
lines through the real service. One test per finding lives in
`tests/test_regressions.py` (D1-D10 and the minors), `tests/test_review2.py`
(N1-N11), `tests/test_review3.py` (the third review), `tests/test_review4.py`
(the punctuation defect), `tests/test_contract_v11.py` (contract v1.1),
`tests/test_languages.py` (multi-language), and, for the nine defects in section
4, `tests/test_r2.py`: one test per defect, named for the defect it would have
caught.

## 2b. How this round's nine defects were found

The nine defects in section 4 were not found by the eleven rounds of driving
that produced sections 1-3. They were found by an external reader who read the
code and the documents without running anything, and who then wrote down what
the documents claimed next to what the code did. Every one of the nine is a gap
between a sentence this package makes about itself and the code behind it:

- concurrency: README and the `dub_file` docstring said two runs do not write
  over each other, while the clip namespace and the output paths were shared;
- timeouts: `timeout_s` was documented as bounding a request, and was applied to
  `list_voices` only;
- cancellation: the contract said the caller learns the run has stopped, while
  workers kept synthesizing after the caller was told;
- preflight: the check was documented as resolving the binary the run would use,
  and used `shutil.which`, ignoring `TTS_FFMPEG`/`TTS_FFPROBE` and the version;
- errors: the contract promised a stable code for every failure, and provider
  failures arrived as exceptions;
- progress: the contract documented a progress shape and stage names that no
  code emitted;
- publishing: the docstring said a directory holds one complete set, while files
  were written straight to their final names;
- video: the contract advertised a video input the engine could not reach;
- the rest: voice-versus-language, one task per cue, malformed timestamps, the
  cp1256/cp1252 heuristic, unpinned requirements, `refresh_manifest` writing
  beside the package, and a state store with no lock that read corruption as an
  empty file.

What that says about the method: driving a build proves the paths you drive. A
document that promises more than the driven paths is unverified text, and only a
reader who checks each sentence against the code finds that. The fix for the
process is the contract-to-code table in `records/contract-to-code-r2.md`: one
row per contract sentence, the line that implements it, and whether the two
agree. A sentence with no line behind it is a defect before anyone runs it.

## 3. What the review found, and what happened to it

| id | finding | fix | test | reviewer's probe now |
| --- | --- | --- | --- | --- |
| D1 | `-shortest` cut the picture to the dub length | audio padded with `apad`, output bounded by the video's own duration; `mix` bounded the same way | `test_mux_keeps_the_whole_picture`, `test_mux_replace_pads_short_dub_to_the_video` | p4: 12/12 combinations return the full 20 s and 60 s picture; p3 H: 20 s source, 3 s dub -> 20 s out |
| D2 | a failed cue lost its line, run called itself good | failed cue keeps its source line at its original timing; verify fails on `failed > 0` and on a subtitle cue count that does not match; CLI exits 1 | `test_failed_cue_keeps_its_line_and_fails_verification`, `test_every_cue_failing_is_a_failure_not_a_silent_success`, `test_cli_exit_code_is_non_zero_when_a_cue_failed` | p2 A: line kept, verify `ok=False`; p2 B: all-fail run writes files but verify fails; p15 V: CLI exit 1 with and without `--verify` |
| D3 | verify failed a correct Shakir run (mean 72.5, max 210) | search window opens at the previous cue's end + gap; needs 30 ms of sound, not one frame; each clip's own attack is subtracted | `test_onset_search_ignores_a_gap_inside_the_previous_cue`, `test_onset_needs_more_than_one_loud_frame`, `test_verify_tolerates_a_small_shift_and_rejects_a_large_one` | Shakir on `ar_demo.srt`: verify **ok**, mean 2.5 ms, max 10 ms; p12 cross-correlation 0 ms, corr 0.999 on cues 1, 3, 4 |
| D4 | cp1256 SRT raised UnicodeDecodeError | encoding fallback UTF-8 -> cp1256/cp1252 chosen by content (Arabic letters win) -> replace, with a warning in the report | `test_cp1256_subtitle_is_read_not_crashed`, `test_dub_accepts_a_cp1252_file` | p2 C: accepted |
| D5 | relative report paths broke `verify` from another cwd | report on disk stores paths relative to the run directory; verify resolves against that directory (and by name for older reports); copied run verifies its own audio | `test_report_paths_are_relative_and_verify_works_from_elsewhere` | p14 T: verify from another cwd resolves; copied directory measures its own WAV |
| D6 | two cues numbered 1 shared one clip | cues are numbered by position; text never collides | `test_repeated_cue_numbers_do_not_share_audio` | p7 I: two clips, two cues, each its own line, verify ok |
| D7 | dead code: `keep_clips` unused, overlap count discarded, `wrap` ignored, min_gap not passed | `--drop-clips` removes the work directory; overlap count and milliseconds reported; `wrap` removed from the karaoke writer; `min_gap` reaches `retimed_cues` | `test_drop_clips_removes_the_work_directory`, `test_min_gap_reaches_the_retimed_subtitles`, `test_overlap_milliseconds_are_measured` | p7 J: clips exist by default and are deleted with `--drop-clips` |
| D8 | `--max-speed 6` planned 6x while `atempo` clamped at 4x; `--total-ms` silently raised | options validated (1.0-4.0, non-negative gaps, known modes); `total_ms` shorter than the subtitles is an error | `test_impossible_options_are_rejected`, `test_total_shorter_than_the_subtitles_is_rejected` | p1 item 7 and p2 E now raise `ValueError` instead of planning an impossible rate |
| D9 | peak RSS 156 MB at 10 min, ~1.4 GB at 2 h | the mix is a sparse file, not a RAM buffer; only the current clip and one 1 M-sample chunk are resident | `test_ten_minute_dub_stays_inside_a_small_memory_budget` | measured **65.7 MB at 10 min, 66.5 MB at 20 min, 67.7 MB at 40 min** - flat, not linear |
| D10 | Linux ffmpeg path baked in; Arabic names crashed a legacy console | ffmpeg found via PATH first, bundled path only if it exists, clear error naming `TTS_FFMPEG`; CLI reconfigures stdout to UTF-8 with replacement | `test_missing_ffmpeg_names_the_right_setting`, `test_ffmpeg_on_path_is_preferred_over_the_bundled_build`, `test_cli_survives_a_legacy_console_code_page` | the console test runs with `PYTHONIOENCODING=cp1252` and exits 0 |

Minors also fixed: same-start cues are separated instead of shrinking one to a
millisecond; `strip_markup` keeps `< 10`, `> 15` and `<Enter>` because only real
tags are removed; `wrap_text` balances lines instead of over-stuffing the last
one and never inserts a space inside a broken word; `check_timeline` flags
zero-length cues.

Rejected, with reasons:

- **Per-cue shift budget** (one reading of D7): rejected. Per-cue budgets let the
  whole dub drift away from the picture one cue at a time with nothing stopping
  it; the file-wide cap with the remainder reported as overflow is the safer
  trade. The drift is now reported as `total_shift_ms`, and verify fails when it
  exceeds the cap.
- **Absolute paths in `report.json`**: rejected. They make a copied run measure
  the original audio, which is the D5 trap itself.

## 4. Multi-language

- `Target(language, voice)`; the voice is chosen per language and a voice that
  does not cover the language is refused (`VoiceLanguageError`) with the
  languages and voices it does cover.
- Each language writes its own directory and files: `dub_ar.mp3`, `dub_ar.srt`,
  `dub_ar.words.vtt`, `report_ar.json`.
- Tested offline with two languages through a provider whose pace differs by
  voice: speech length, retimed SRT and word VTT all differ per language and
  each verifies on its own audio (`test_each_language_gets_its_own_audio_and_timings`).
- Tested live with Arabic (ar-EG-SalmaNeural) and English (en-US-AriaNeural):
  4 cues / 12.65 s and 3 cues / 9.15 s, both verify ok, placement error 7.5 ms
  and 0.0 ms mean. Two different scripts, both timed correctly.

## 5. Live measurements, final code

| run | voice | cues | track | compression | placement error mean / max | verify |
| --- | --- | --- | --- | --- | --- | --- |
| `out/live_ar` | ar-EG-SalmaNeural | 4 | 12.65 s | 2 cues, max 1.362x | 7.5 / 20 ms | **pass** |
| `out/live_en` | en-US-AriaNeural | 3 | 9.15 s | none | 0.0 / 0 ms | **pass** |
| `out/voice_shakir` | ar-EG-ShakirNeural | 4 | 12.65 s | 1 cue, 1.046x | 2.5 / 10 ms | **pass** |
| `out/tight_ar` | ar-EG-ShakirNeural | 3 | 6.09 s | 2 overflow | - | **fail, by design** |

`tight_ar` now fails for the right reason: "1 cue overlaps (1838 ms of doubled
speech)" rather than a mis-matched onset.

## 6. What was verified, and what was not

Verified: placement on real voices across three voices and two scripts; the mux
keeping the full picture for every combination of 20 s and 60 s sources with
3 s, 8 s and 19 s dubs; a failed cue keeping its line while the run reports
failure; cp1256 and cp1252 inputs; copied run directories verifying their own
audio; flat memory from 10 to 40 minutes; multi-language output with per-language
timings; Arabic subtitles rendering shaped and right-to-left when burned (two
extracted frames inspected).

Not verified: pronunciation quality (nobody listened, no ASR round-trip); real
Windows (code read only); a 2-hour film end to end (memory is flat to 40 minutes,
but the verifier still loads the whole track to measure it: about 345 MB at 2 h);
ASS/SSA input; offline voices; per-character voices; lip sync.

## 7. Reviewer's probes

Run against this code with the reviewer's package: p1, p2, p3, p4, p5, p7, p9,
p12, p13 (concurrency half), p14, p15. p3, p12 and p14 needed their report paths
resolved against the run directory because of the D5 change; p1, p2 and p13's
second half stop at a path or at the `max_speed` validation that now raises by
design. p6, p8 and p10 are the live probes and were not re-run in this pass.


## 8. Second review (N1-N11)

| id | finding | fix | test |
| --- | --- | --- | --- |
| N1 | ar-EG + ar-SA collapsed to one directory and one output | the directory label is the full language tag (`ar-eg`, `ar-sa`); two targets that would share a directory are refused | `test_language_labels_keep_the_region`, `test_two_targets_for_one_directory_are_refused`, `test_two_regions_of_one_language_do_not_collide` |
| N2 | a UTF-8 Arabic file with one bad byte was spoken as cp1256 mojibake | damaged-UTF-8 detection runs before the legacy code pages (a genuine cp1256 file turns most high bytes into U+FFFD; a UTF-8 file with one stray byte loses one) | `test_damaged_utf8_arabic_is_not_spoken_as_mojibake` |
| N3 | a UTF-16 file (Notepad "Unicode") was refused as "no cues" | UTF-16 by byte order mark, read before anything else | `test_utf16_subtitle_is_read` |
| N5 | words.vtt dropped cues that dub.srt kept | a cue without word timings is written as plain text | `test_words_vtt_keeps_a_failed_cue` |
| N6 | verify held the whole track in memory several times over | the track is streamed in 1 M-sample blocks and the envelope is built per block; clips are analysed the same way | `test_verify_memory_is_flat_on_a_ten_minute_track` |
| N7 | `--wrap` produced lines wider than asked | width is a hard limit; if the text cannot fit in max_lines it gets more lines, never wider ones | `test_wrap_never_exceeds_the_requested_width`, `test_wrap_breaks_a_word_longer_than_the_line` |
| N8 | our own karaoke VTT, fed back in, spoke its timestamps | VTT inline timestamps are stripped as markup | `test_our_own_karaoke_vtt_is_not_read_out_loud` asserts the timestamps (tests/test_review2.py); `test_strip_markup_removes_style_not_words` asserts the style tags and the ASS override (tests/test_subtitles.py) |
| N9 | a markup-only cue vanished silently | it is reported as "only styling, nothing to speak"; cues moved out of an overlap are reported | `test_markup_only_cue_is_reported_not_silently_dropped`, `test_overlapping_input_cues_are_moved_and_reported` |
| N10 | a dead branch in verify (shift can never exceed its own cap) | removed | - |
| N11 | the mix file is sparse on ext4 but fully allocated on NTFS | no mix file at all: each cue is rendered once to a clip, then the WAV is laid out ten seconds at a time | `test_no_full_length_scratch_file_is_written` |

Memory, measured after the change: dub 47.9 / 48.5 / 49.7 MB and verify 70.0 /
70.1 / 70.5 MB at 10 / 20 / 40 minutes. Verify was 291 / 539 / 1035 MB in the
review, and its cost no longer grows with the track.

Design point: the surface is documented as "speak this text with this voice",
not translation, and a script mismatch between the text and the voice is refused
with a message saying the engine does not translate
(`test_arabic_text_with_an_english_voice_is_refused_plainly`).


## 9. Nine languages through the provider interface

Method: `tts_engine.language_check` writes a two-line subtitle file in each
language, dubs it through Edge, and verifies the result. Nothing is asserted
without a measurement.

# Voices per language

Provider: `edge`. Two cues per language, 8 s track.

| language | tag | script | voice | gender | voices offered | male / female | placement mean / max | verify |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Arabic | `ar` | arabic | `ar-EG-SalmaNeural` | Female | 32 (more than one) | 16 / 16 | 0.0 / 0 ms | ok |
| English | `en` | latin | `en-US-AriaNeural` | Female | 44 (more than one) | 22 / 22 | 0.0 / 0 ms | ok |
| French | `fr` | latin | `fr-FR-YvetteNeural` | Female | 10 (more than one) | 6 / 4 | 0.0 / 0 ms | ok |
| German | `de` | latin | `de-DE-TanjaNeural` | Female | 6 (more than one) | 3 / 3 | 0.0 / 0 ms | ok |
| Turkish | `tr` | latin | `tr-TR-EmelNeural` | Female | 2 (more than one) | 1 / 1 | 0.0 / 0 ms | ok |
| Korean | `ko` | hangul | `ko-KR-SunHiNeural` | Female | 3 (more than one) | 2 / 1 | 0.0 / 0 ms | ok |
| Japanese | `ja` | han | `ja-JP-NanamiNeural` | Female | 2 (more than one) | 1 / 1 | 0.0 / 0 ms | ok |
| Spanish | `es` | latin | `es-ES-ElviraNeural` | Female | 45 (more than one) | 22 / 23 | 0.0 / 0 ms | ok |
| Chinese (Simplified) | `zh-hans` | han | `zh-CN-XiaoxiaoNeural` | Female | 8 (more than one) | 4 / 4 | 10.0 / 20 ms | ok |

Notes:

- Every one of the nine has more than one usable voice; the narrowest are
  Japanese and Turkish with 2 each, Korean with 3. The app can offer a voice
  choice everywhere, with no language that has a single voice.
- All nine verify with placement error at or below 10 ms mean and 20 ms max.
- Chinese was requested as `zh-Hans` and resolved to `zh-CN-XiaoxiaoNeural`;
  the check confirms that `zh-TW` and `zh-HK` voices do not cover `zh-Hans`
  (`test_chinese_script_tags`).
- A language requested without a region now picks its main region's voice
  (fr-FR, not fr-BE), which is why French and German resolved to Yvette and
  Tanja rather than the Belgian and Austrian voices the catalogue lists first.
- The full nine-language run is also a live test
  (`test_all_nine_languages_dub_and_verify`), so the matrix is reproducible from
  the suite.


## 10. Shared engine contract

Added without touching the proven path: `tts_engine/contract.py` (manifest,
capabilities, run), `tts_engine/state.py` (one store, one key per engine),
`tts_engine/dispatch.py` (reference router), `manifest.json`, and `CONTRACT.md`
as the written shape. Ten tests in `tests/test_contract.py`.

Measured, through the contract:

- a one-language dub of `samples/en_demo.srt` (3 cues, 9.15 s): wall 1,503 ms,
  placement 0.0 ms mean / 0 max, status ok, six output files, cost recorded as
  164.3 ms per audio second and 19.7 KB per audio second (mp3);
- a one-language dub of `samples/ar_demo.srt` (4 cues, 12.65 s): wall 1,642 ms,
  placement 7.5 / 20 ms, cost 129.8 ms per audio second;
- capabilities with `live=False` answers from the stored catalogue: 76 languages,
  the nine proven ones flagged, no network call.

Every number in the manifest and the capability answer is an envelope with
`basis` (measured or derived), `measured_at`, `expires_at`, `measured_version`,
`sample` or `derived_from`; a test walks both documents and fails on any bare
number outside an envelope (only `contract_version` is exempt as a schema
constant). `limits.max_minutes` is a policy envelope of 240 minutes derived from
the four-hour limit the engine refuses on, so a longer track is refused before any
work starts; fields that genuinely do not apply are present and empty, each listed
in `not_applicable` with the code that says why (`pages`, `images`, `tables`,
`spreadsheets`, `documents`).

Envelopes expire 90 days after measurement or on an engine version change,
whichever comes first; the capability answer marks each cost entry `expired` and
carries `refresh_after`, the ninety-day window a published number stays usable, as a
policy envelope. Each cost entry carries a
`tolerance` envelope (half the measured spread) so the app knows when a run has
drifted far enough to re-measure.

Verified means read back. `outputs[].verified` is set only after the written file
has been decoded or parsed again (`verify.readback`): audio decoded and its length
compared with the report, subtitles parsed and their timeline checked, the report
parsed as JSON. `outputs[].readback` carries the sentence from that check. The
nine-language matrix now records `verified` per language and `files_verified` per
file (wav, mp3, srt, words.vtt, report.json, report.md) and its `ok` requires all
of them.

Before this change the matrix did not work that way: `verify_ok` came from
`verify_dir`, which reads back the wav, the srt and report.json, but the mp3,
words.vtt and report.md were listed as outputs without ever being opened, and
`outputs[].verified` was one flag copied from the directory-level check to every
file. That is fixed; the matrix was re-run on 26 December 2026 and all nine
languages report `verified: true` with six read-back details each.

Backfilled envelopes are marked expired, not stamped fresh. A cost envelope
stored before envelopes carried a version keeps its own `measured_at`, gets
`measured_version: null` and a `version_note` saying the version that ran is not
known, and `envelope_expired()` returns true for it, so the next dispatch
re-measures instead of trusting it. A failed run never writes a cost envelope: its
wall time covers work that produced nothing usable.

A synthetic probe is not a re-measure path for this engine, and the numbers say
why. Measured on 26 December 2026, same provider, same format: 107.1 ms per audio
second from a 4-cue, 12.65 s job; 131.2 from a 4-cue job; 164.3 from a 3-cue, 9.15 s
job; and 467.0 from an 8-cue, 31.85 s probe whose 14.9 s of wall time was almost
all per-request latency, with one earlier probe attempt taking 52.6 s and failing
a cue outright. Per-request latency, not audio length, drives a short job, so a
probe overstates the per-second cost by up to 4x and would misroute. The envelope
is therefore refreshed by real ok runs only, and the honest state for the
dispatcher between measurements is "cost unknown".

Cost envelopes carry a range, and tolerance comes from the range. Measured on
26 December 2026, three ok runs of the same provider and format: 117.9, 131.5 and
172.8 ms per audio second (12.65 s, 12.65 s and 9.15 s of audio). The envelope
reports value 131.5 (the median), range {low 117.9, high 172.8}, samples 3, and
tolerance 27.4, which is half the 54.9 spread; `cost_state` is `current`. Fewer
than three ok runs leaves `cost_state` at `unknown`, because one measurement is a
point, not a range. An expired envelope reports `cost_state: unknown`,
`usable: false` and a sentence saying it is not used as a number; the dispatcher
routes on capability and says so, and the next ok run measures it again.

An unproven language runs and warns. The catalogue covers 76 languages and the
matrix proves nine; a job in any other covered language returns a warning naming
it ("it is not one of the proven languages (ar, en, fr, de, tr, ko, ja, es,
zh-Hans); it ran on catalogue support only, so placement and voice quality there
are unmeasured"), and the capability answer marks each language `proven`. A live
Italian run on samples/en_demo.srt: status ok, 2/2 cues, placement 0.0 / 0 ms, all
six files verified, warning present.

A fabricated provenance is worse than a wrong number, because it defeats the one
thing the envelope is for. The `max_parallel` sample string named a probe that
never ran, so measured envelopes now carry `sample_ref` and it has to resolve:
`state/<key>` for rows in the state store, or `file:measurements.json#<artefact>`
for build-time measurements, which ship with the engine in `measurements.json`
along with `recorded_at`, `evidence`, `how_to_reproduce` and `values`. A test
walks every measured envelope in the manifest and the capability answer and fails
on any ref that does not resolve, and another fails on a fabricated ref. The
capability answer's own `max_parallel` had the same fabricated sample and was
fixed too.

Three claims in this engine failed the same test the review applied to another
engine, a label that looks green without being checked:

- `limits.max_parallel` was published as `measured` with the sample "concurrency
  probe, peak 4 of 4". There was no probe: 4 is the default in the code. It is now
  `policy`, with the rule named.
- `resources.cpu_cores` was `derived` from a sentence about the code, which is a
  rule, not a computation over measurements. Now `policy`.
- `cancellation.worst_case_ms`, `refresh_after`, `cost_rule.min_samples` and the
  cost `tolerance` were all `derived` from sentences. All now `policy`, with the
  rule named in `derived_from`. `basis` therefore has three values: measured,
  derived, policy.

Two more defects turned up while checking the reasons by running the engine:

- `python -m tts_engine.cli` did nothing and exited 0: the module had no
  `if __name__ == "__main__"` block. Every CLI instruction in README was dead.
  Fixed, and a test now runs the module and asserts it prints usage.
- An input the engine could not read raised `ValueError` out of `run()` instead of
  returning a failed job. Fixed: `run()` returns `status: failed` with the message.

The `not_applicable` reasons were checked by running, not by reasoning: a docx, an
xlsx, a png and a plain-text file each fail with "no cues parsed", so
`documents`, `spreadsheets`, `images` and the text-only claim hold; a vtt input
runs and produces two cues, so `accepts[].formats: ["srt", "vtt"]` holds. Tests
cover both directions.

`resources.ram_mb` and `disk_mb_per_minute` were re-measured on 26 December 2026
instead of inherited: a 300-cue, 20-minute track through the CLI peaked at 70.7 MB
RSS (dub and verify in one process) and left 144.7 MB on disk, which is 7.2 MB per
minute of track. Both are `measured` with that sample. When a machine has no stored
measurement the manifest reports a `policy` ceiling instead of a default labelled
measured.

The default state path was `~/.instinct/engine-state.json`: a directory named
after the build environment, invented on a user's machine, surviving an uninstall.
That is gone. The path is now resolved in a neutral order: an explicit
argument, then `ENGINE_STATE_DIR`, then `INSTINCT_ENGINE_STATE`, which is kept
only because this build environment sets it and is documented as nothing a user
would set. The CLI takes `--state-dir`. With none of them the engine refuses with
a named error, names the neutral variable and creates nothing: "no state path
supplied: set ENGINE_STATE_DIR (or pass a state path; the CLI takes --state-dir).
The engine does not choose a location on the user's machine." A test runs the
engine and the CLI with nothing supplied, asserts the refusal, and asserts no
hidden directory appeared in the user's home.

`audio.py` no longer carries a `/opt/instinct/media/bin/ffmpeg` fallback: a path
that exists only on the machine that built the engine either masks a missing
binary or fails with a confusing error instead of the named refusal. ffmpeg comes
from PATH or from `TTS_FFMPEG`, and the refusal names both. The state store now
checks its own path: with `INSTINCT_ENGINE_STATE` unset it uses
`~/.instinct/engine-state.json`, and when the variable points somewhere unusable
the failure names the variable and the reason instead of raising a bare OSError.

The run also refuses to start when a declared external binary (ffmpeg,
ffprobe) is missing, and refuses `options.text_language` when no voice covers that
language, naming the language and saying the engine does not translate. Twelve
tests in `tests/test_contract.py`.

## 11. Contract v1.0

The shared gate ran against the engine and found seven divergences, all fixed. What
follows is the state before those fixes, not the current one:
`licence` became `{id, path, ...}`, `state` became `{store, key, files}` with the
settings moved to `settings_state`, `contract_version` became the string `"1.0"`,
every null got a `not_applicable` entry (`limits.max_minutes`, `languages[].voices`),
`costs[]` became `{operation, format, intent, encodings, cost, secondary_costs, ...}`
with `cost` one envelope carrying `range`, `expires_at` and `sample_ref`, the run
result gained `contract_version`, `not_applicable` and `routing`, and a damaged
produced file now comes back as `status: failed` with the reason in `errors`
instead of raising ffmpeg's `RuntimeError` out of the contract.

The shipped manifest is now generated from the shipped measurement record rather
than from whatever the build machine happened to have measured. That is the answer
to the divergence the gate found: `measurements.json` is the source of truth for
the numbers a manifest can publish, `build_manifest()` reads it, and
`refresh_manifest()` rewrites both together after a real measurement. A cold state
therefore regenerates the shipped file exactly, which is the state a new install
is in, and a test asserts it and asserts that generating the manifest writes no
state.

The gate (1.0.1) then found two more: `tolerance` was half the spread after
rounding the spread first, which disagreed with the gate's arithmetic by 0.1
(it is now exactly half the range), and the run result carried bare numbers in
`metrics`, string errors, and a `routing.note` where the contract wants a readable
`reason`. All three fixed: metrics are envelopes, errors are `{code, detail}`,
routing carries `reason`. The gate now reports 13 pass, 0 fail, 0 skip, 1 absent (gate 1.0.6).

Two follow-ups from the gate's own notes, both applied on instruction:
`not_applicable` now names only fields that are actually null in the document, and
what the engine does not handle at all moved to `scope_excluded`, a list of
`{field, reason}` (1.0.3 rejects the map form the first split used); and `samples.values` publishes the raw cost samples, so the median and the
range can be recomputed rather than bounded.

Gate 1.0.6's clarification of `accepts[]` is applied: `encodings` stays the list of
character encodings a text input may arrive in, and a new `codecs` object declares
the stream kinds the engine accepts. This engine reads no codec streams, so all
three are null with an explanation each in `not_applicable` rather than omitted.

Open item, not a pass: fleet routing between the engines is still unproven. No two
engines declared the same operation, input kind and format in the gate run, so the
dispatcher was exercised on the gate's own pair and not on ours.

## 12. Third review: the six findings, and what changed

The independent reviewer drove the engine the way an app drives it, with a fake
paid provider that has a 2 requests/second quota, 50 ms latency and a
per-request character cap. Four of the six findings were paths that returned
success with the wrong audio, which is the one class of defect that must never
ship. Nothing here touches the timing engine: `sync.py` and `place` were not
modified, and the timing tests pass unchanged.

| # | finding | what changed | the test that fails before and passes after |
| --- | --- | --- | --- |
| 1 | a cue that produced nothing usable was placed as if it had spoken | `cue_audio_problem` fails a cue below 120 ms of audible speech, above 24 characters per second, below 4 characters per second for 20 characters or more, or (with word boundaries) below 75% spoken coverage. The rate bound was 40 before this round, which let the reviewer's truncated line through at 32.5 | `test_a_cue_that_produced_silence_is_failed_not_skipped`, `test_a_truncated_line_is_failed_by_the_characters_per_second_bound`, `test_a_truncated_line_is_caught_even_when_its_pace_looks_plausible`, `test_the_bounds_themselves` |
| 1b | found while fixing 1: a silent clip of exactly the right length passed every check, because trimming cannot trim a clip with no peak | `audio.audible_ms` measures the part of the clip above -55 dBFS; a clip with under 120 ms of it is "produced no usable audio" | `test_a_silent_clip_is_not_mistaken_for_speech_of_the_right_length` |
| 2 | two runs in one state directory corrupted each other's clips silently | each run gets its own namespace under `clips/`, a hash of the subtitle path, voice, file prefix and the cues' starts and texts | `test_two_runs_in_one_directory_keep_their_clips_apart`, `test_two_runs_in_one_directory_with_dropped_clips_do_not_collide` |
| 3 | cancellation existed only during synthesis, and every ffmpeg/ffprobe call was unbounded | `_check_cancel` at trimming, placement, rendering, mixing, encoding and reporting; every `_run` carries a timeout (probe 60 s, decode 300 s, encode 1800 s, 600 s default, `TTS_TOOL_TIMEOUT_S` override); the streaming decoder got a watchdog that kills its child; a cancelled run raises `RunCancelled`, the API returns `DubResult(ok=False, cancelled=True, reason=...)`, and the CLI exits 3 with `cancelled: <stage>` and no report | `test_a_cancelled_run_comes_back_cancelled_and_never_verified` (1.2 s and 2.0 s), `test_the_api_reports_cancellation_as_a_failed_outcome`, `test_the_cli_reports_cancellation_with_its_own_exit_code`, `test_a_hung_subprocess_is_killed_at_its_bound`, `test_every_subprocess_call_carries_a_timeout`, `test_the_streaming_child_has_a_watchdog` |
| 4 | about 0.8 GB per two-hour film, with what is kept undocumented | README now states what is kept and what is dropped, with measured sizes: 8.4 MiB per minute of film with clips, 3.9 without, so about 1.0 GiB and 0.46 GiB for two hours. Not optimised, as instructed | the numbers are measured, not asserted; no test |
| 5 | `_region_a.py` and `_region_c.py` were indented fragments nothing imported, and the archive carried runtime junk | both deleted, the runtime voice cache excluded from the archive, `LICENSES/` added; a test asserts every `.py` compiles and imports and that the tree holds only source, tests, documentation, licence text or a declared data file | `test_the_tree_holds_only_source_tests_docs_licence_and_data`, `test_every_python_file_compiles_and_imports`, `test_the_archive_holds_only_those_kinds_of_file` |
| 6 | no rate-limit behaviour: `_synthesize_all` caught everything per cue, only Edge retried, nothing paced | the adapter owns retry and pacing (`retry_attempts`, `retry_delays`, `requests_per_second`/`min_interval_s`, `rate_limit_backoff_s`, `is_rate_limit`, `retryable`), and the engine enforces the declared interval on every request including retries, trips one shared cooldown on a refusal and lowers its own concurrency. `max_parallel` stays the caller's concurrency ceiling and is documented as not a rate | `test_the_engine_paces_requests_to_the_rate_the_adapter_declares`, `test_without_pacing_the_same_provider_refuses_the_burst`, `test_a_refusal_slows_the_run_instead_of_losing_the_cues`, `test_a_provider_that_keeps_refusing_fails_loudly`, `test_the_retry_and_pacing_contract_has_a_single_attempt_default` |

### Each test was run against the tree before the fix

A copy of the tree with the mechanisms reverted - the 40 characters-per-second
bound, no audible-content measure, no coverage check, no pacing or retries, the
cancel checks after synthesis removed, `_run` unbounded - fails 9 of the 25 new
tests: the silent cue, the truncated line by rate, the truncated line by
coverage, the bounds themselves, the cancel that lands after synthesis, the
stage-check guard, the API cancellation outcome, the hung subprocess, and the
pacing. The shipped tree passes all 25. The old archive, which still held
`_region_a.py`, failed the archive test until it was rebuilt.

### Why 24 characters per second, and not 40

The bound has to be loose enough for real speech and tight enough to catch a
truncated line. The engine's own reports hold 52 live cues across nine
languages; the fastest real delivery in them is 18.0 characters per second
(English, 27 characters in 1500 ms). 24 is a third above that. The reviewer's
132-character line, answered with 4060 ms of audio for the first 60 characters,
lands at 32.5 and is caught; so does 81 characters in 300 ms, at 270.

The coverage check exists because the rate bound alone would miss a truncation
that is also slow: 60 of 125 characters spoken at 6 characters per second gives
a plausible 12.5 characters per second over the full line. Word boundaries
expose it, and the engine only uses them when the provider reports them.

The first version of this check counted every non-space character on both sides,
and that was wrong in a way no test caught, because every test cue until then
was punctuation-light. Word boundaries never cover commas or ellipses, so a line
written the way dialogue is written lost coverage for punctuation nobody speaks.
The reviewer measured it on ar-EG-SalmaNeural with one sentence and growing
punctuation: no punctuation, 100% coverage and a pass; 19%, 81% and a pass; 31%,
69% and a failure; 41%, 59% and a failure. The two that failed were
"لا، لا، لا، لا..." and "أنا... مش... عارف... بصراحة... كده", both spoken correctly
from end to end. On a realistic ten-line Arabic dialogue file, one line in ten
failed for this reason alone and the run exited non-zero.

Coverage now counts letters and digits only, on both sides: the characters a
person actually says. The same two lines score 100%, and the 48 recorded live cues
score 100% of their letters when recomputed under the fixed measure. Two fresh
dubs confirm it end to end: the reviewer's two lines through Edge pass with no
warning, and a ten-line Arabic dialogue file of the same shape
(`samples/dialogue_ar.srt`, shipped) speaks all ten cues, fails none, verifies
ok and exits 0. The character-cap
detection is untouched: a line spoken only as far as 60 of 125 characters still
covers about 48% of its letters and still fails.

### The pacing test proves itself

A pacing test can pass for the wrong reason: if the fake provider never refuses,
"no refusals" means nothing. So `test_without_pacing_the_same_provider_refuses_the_burst`
runs the same provider with `pace()` disabled and asserts it does refuse, and
that the cues fail. With pacing on, the same quota produces no refusal, the
requests are at least 0.45 s apart for a 2 per second quota, and every cue is
spoken.

### What was not verified

- The pacing is proven against a fake provider with a declared quota, not
  against a real paid API. No paid provider is in this build; the Edge service
  publishes no quota, so the Edge adapter declares none.
- The reviewer's 8.9 s recovery run with six retries at 0.5 s was not
  reproduced here. The engine now has the mechanism; the wall-clock cost of a
  given provider's backoff is that provider's to measure.
- The reviewer's own harness was not run against this tree. Everything above is
  this build's own tests plus the gate.

### One condition on the 24, for any build with a speed control

The reviewer's own measurement of the fastest real delivery is 17.4 characters
per second, against this build's 18.0, so the 24 bound leaves about a third of
headroom in both records, and the character cap it has to catch sat at 26.1.

That holds only while the engine speaks at the provider's natural pace. If the
app ever exposes a speaking rate, the ceiling has to scale with it: a 17.4
characters per second delivery at +50% is 26, which the fixed bound would call
implausible when it is exactly what was asked for. The floor needs no such
scaling. Nothing in this build exposes a rate; this is written down so the next
person does not have to rediscover it.

### What the Windows run could not prove, and what it can now (26 December 2026)

The Windows run on r10 reported one failure, 266 passes and six skips. Three things came
out of it.

The two budget tests passed with no peak RSS figure anywhere in the log, so from outside
the run a pass could not be told from a measurement that returned nothing - which is the
case the floor exists to catch. Both budget tests now record what they measured, and
`tests/conftest.py` prints a `memory budgets` section in the terminal summary whether the
run passes or fails:

    test_ten_minute_dub_stays_inside_a_small_memory_budget: peak 65712 kB against a 120000 kB budget
    test_verify_memory_is_flat_on_a_ten_minute_track: peak 70528 kB against a 150000 kB budget

`test_a_directory_where_the_state_file_belongs_is_refused_by_name` failed there because the
engine rendered the state path with `repr()`: on Windows that doubles every backslash, so
the message read `C:\\Users\\runneradmin\\...` while the caller had passed
`C:\Users\runneradmin\...`. The message was wrong and the assertion was right, so the
message is what changed: the path is rendered as given, which also means a reader of a
failure sees the path they handed in.

Two skip classes stay, and the way to shrink them was simulation rather than permissions.
`chmod` cannot deny a read on Windows, so the unreadable-file tests could not run there at
all; both behaviours are now also asserted by raising `PermissionError` from `open()` for
that one path, which walks the same code on every platform, and the `chmod` tests stay as
the evidence that real permissions agree where they can be set. A read-only directory is
not honoured on every filesystem either, so the property that makes those tests survivable
- a whole CLI dub adds no file to the package - is now asserted on any platform by
comparing the package's file set before and after a verified run. The two read-only tests
themselves remain POSIX-only and are called not-proven where they skip, not passed.

### Contract 1.4 (26 December 2026)

`contract_version` is `"1.4"` in the manifest and in every run result. The number moves
forward and never back: a reader that knows only 1.3 would not know that `name` is an
identifier, that `live_volatile` and `build` exist, or that the free-text list is closed, so a
1.4 package calling itself 1.3 would claim a shape it does not have. Consequence to expect
rather than chase: gate 1.3.6 refuses a 1.4 package on membership by design, so a red 1.3.6
run on this package is not a defect. The 1.4 gate signs it.

**`name` is `tts`**, an identifier rather than a label, because the app owns the words and the
interface is Arabic. A package that carries a human-readable name carries copy in the wrong
language, which is the thing the closed list forbids.

**`live_volatile`** is required and is not empty here: `$.languages`, `$.languages_note`,
`$.costs_not_measured`, `$.operations`, `$.not_applicable`. It was measured, not guessed - the
list is what actually differs between `capabilities(live=False)` and `capabilities(live=True)`
on this tree. The capability answer no longer carries a `generated_at` timestamp: an answer
that changes on every call cannot be compared with another answer, and comparing two answers
is what the live check does. When the catalogue was probed is in `measurements.json` as
`catalogue.fetched_at`. `test_the_manifest_declares_what_live_changes` holds the declaration
and asserts two `live=False` answers are identical.

**`build`** is `<version>+<12 hex>` over the shipped files - one line per file,
`<sha256>  <path>`, sorted by POSIX path, excluding `__pycache__`, `*.pyc`, `.git`,
`.pytest_cache`, `out` and `manifest.json` itself, so it can be computed before the manifest
is written. `version` stays the release label; a consumer reads `build` to know what it has and
`contract_version` for compatibility. It is a tree walk with exclusions, so the packer enforces
that the tree and the manifest agree at pack time, and
`test_the_build_value_recomputes_from_the_archive` proves the stronger property: pack a real
archive, extract it, recompute over the extraction, and require the shipped value. That is the
OCR failure - a build hashed over a working tree carrying files the archive did not - caught
before it can happen here.

A consequence that bites anyone editing a fixture: the manifest now depends on the tree, so the
order is last change to a shipped file, then re-baseline, then regenerate the manifest. The
baseline file is itself shipped, so re-baselining after the manifest leaves the manifest stale
and the packer refuses at the manifest check.

**The free-text list is closed.** `contract-free-text.json` ships here, version 1.1, 16 fields,
sha256 `9ade02b8699c41894b734c004cc6dd855c54a412cc14d7dd6bacd25423e868bc`, which is the hash the
contract cites. `tools/free_text_scan.py` walks the manifest, the capability answer and a real
run result and reports any string of three or more words outside those fields whose tokens are
not units, codes or qualifiers. It found 33, then 0 after the conversions below. Its own limit,
recorded because a counter that reports 157 and means 33 will be believed at 157: the first run
counted identifiers, paths and values as words, and the rule "a string with no space is not a
sentence" took it from 157 to 33.

What the 33 became, by the rule that a string stays only if the app never renders it and it
records something a code cannot carry without losing what a reader needs:

    unit        7  tokens: KB/s, KB/cue, ms/s, MB/min ("of speech" moved into the number's basis)
    condition   6  structured: clips, per, codec, sample_rate_hz, channels, bitrate_kbps,
                   cues_per_minute, assumes_speech_seconds_per_cue, see
    not_applicable and the codec entries  5  codes: cli-step, output-only,
                   text-file, no-catalogue-yet, no-video
                   (this tally was 6 until the limit was published and the entry that
                   said no limit was enforced was retired)
    install     2  codes: apt-or-brew, with-ffmpeg
    how, why, intent, voices, safe_to_delete, rebuilt_by, languages_note  8  codes
    copyright, licence  2  the two lines that joined the closed list, because a licence must be
                   reproduced verbatim and cannot be localized or shortened

Every code has its sentence in `ENGINE-NOTES.md`, one table per group, which is where a person
reads it once instead of meeting it in a field. `audio_length_tolerance.why` became
`format-granularity` because the reason was already carried by each format's own
`derived_from`; deleting a field that was repeating the record is better than finding words for
it. The structured `condition` split kept a field for each fact, and one of them (`per`) had to
be named carefully: `basis` is already the envelope's own field saying measured, derived or
policy, and reusing that name would have overwritten it - the defect the contract names, caught
by the test that checks the three allowed values.

## 13. Behaviour changes accepted as deliberate

These were reported to the product owner and accepted. Read them as decisions,
not as regressions; each one is here so the next person does not have to guess.

1. The characters-per-second bound tightened from 40 to 24, on the measured
   basis in section 12. A run that used to pass with fast, implausible audio now
   fails a cue. That is the point of the change.
2. New failure conditions can fail a cue that used to be `ok`: silent audio, a
   truncated line, or speech faster than 24 characters per second. Exit codes
   follow `totals.failed`, as they did before.
3. `DubResult` gained `cancelled` and `reason` (defaults `False` and `""`), and
   `dub()`/`dub_async()` take `cancel=`. Additive: nothing existing changed shape.
4. The CLI exits 3 for a cancelled run. Before, a cancel surfaced as a generic
   error with exit 2.
5. `TTSProvider.retryable()` now returns `is_rate_limit(exc)` instead of `False`,
   so an adapter that declares refusals gets retries for them by default. The
   Edge adapter keeps its own rule (retry anything but a bad request).
6. A provider object that does not inherit `TTSProvider` gets one attempt, no
   retry and no pacing, and the run says so in its warnings.
7. Nothing in `sync.py` or the placement code changed. The timing engine is as
   the independent reviewer left it, and its tests pass unchanged.

## 14. Contract v1.1 rulings that touch this engine

Applied in full. The rulings are the app layer's, from driving all three real
packages.

| item | ruling | what this engine does now |
| --- | --- | --- |
| 1 | `inputs` is one list of `{kind, path}` | reads that list, and only that list, for the kinds `subtitles`, `subtitle`, `srt`, `vtt`. The pre-1.1 mapping is refused by name (`inputs_malformed`, with the detail naming the v1.1 shape), not tolerated, and a test holds that line so tolerance cannot creep back |
| 2 | a malformed `inputs` is a failed job with a named code, never an exception | `inputs_malformed` for anything that is not a list of `{kind, path}` objects, `input_missing` when no subtitle input is in the list, `options_malformed` for options that cannot be read, `job_malformed` for a job that is not an object. Every one returns `status: failed` with `outputs: []`, and the whole run body is wrapped so an unexpected shape cannot escape as an exception |
| 3 | `live` means probed now, not read from stored state | unchanged in behaviour, now stated in CONTRACT.md and pinned by a test that counts provider calls: `live=False` asks the provider nothing, `live=True` asks once and records the answer |
| 4 | `state.files` is a mapping from name to path | `{"engine-state.json": "/abs/path"}`, or `{}` when no store is named. It names the store before the file exists, because the engine owns that path from the moment it is given it |
| 5 | `manifest.json` is required and shipped | shipped, generated from `measurements.json`, and a test asserts it is present, reads back, and carries the contract version and the proprietary licence |

`contract_version` is now the string `"1.1"`, here and in the shipped manifest,
because the shape of `inputs`, the meaning of `live` and the type of
`state.files` all changed. R2 compares the version as two integers, so 1.1 sorts
after 1.0.

Consequence, stated rather than hidden: gate 1.0.12 now fails against this
engine. It builds subtitle jobs with the mapping shape (so the run comes back
`inputs_malformed`) and it compares the version to the literal `"1.0"`. Both are
the instructed change, and the rebuilt 1.1 gate is what this engine is meant to
pass. The 1.0.12 output is kept verbatim in the report rather than quietly
dropped.

### The nine-language matrix, re-measured on the shipped tree

The 24 characters-per-second bound was derived from 52 cues measured before this
round. That is exactly the kind of anchoring this project has spent the day
removing, so the matrix was run again on the shipped tree (contract 1.1, the
tree this archive is built from): same nine languages,
same nine voices, same cue texts, plus the four shipped samples, which carry the
long lines and the tight slots where speech is fastest. 48 cues in all, every one
dubbed live through Edge and verified.

| language | voice | fastest cue | placement (mean abs) | verify |
| --- | --- | --- | --- | --- |
| ar | ar-EG-SalmaNeural | 11.85 characters/s | 0 ms | ok |
| de | de-DE-TanjaNeural | 14.13 | 0 ms | ok |
| en | en-US-AriaNeural | 15.07 | 0 ms | ok |
| es | es-ES-ElviraNeural | 13.78 | 0 ms | ok |
| fr | fr-FR-YvetteNeural | 18.00 | 0 ms | ok |
| ja | ja-JP-NanamiNeural | 6.75 | 0 ms | ok |
| ko | ko-KR-SunHiNeural | 6.67 | 0 ms | ok |
| tr | tr-TR-EmelNeural | 14.56 | 0 ms | ok |
| zh-Hans | zh-CN-XiaoxiaoNeural | 5.70 | 10 ms | ok |

Fastest real delivery over all 48 cues: 18.0 characters per second (French, 27
characters in 1500 ms), which is the same figure the older 52-cue record gave.
The bound of 24 therefore stands at a third above the fastest speech this engine
has produced. Slowest: 5.7 (a 9-character Chinese line, under the 20 characters
the slow bound applies to). Lowest spoken coverage: 100% of the letters in every
cue, once coverage stopped counting punctuation.

Cues the new bounds would fail on this matrix: none. Cues that actually failed in
these runs: none. Every language verified ok; the four samples did too, except
`tight_ar`, whose three cues cannot fit their slots even at 1.6x and which has
always reported the overlap (the run before this round reported the same single
overlap, 1838 ms then, 2575 ms now because Edge spoke cue 1 a little longer). No
cue was lost in any run.

The record is `out/languages_2026-12-26/matrix.json`, with every cue's character
count, speech length, characters per second, coverage and verdict. It is produced
by `matrix_run.py` and `matrix_samples.py` in the project root, so it can be
re-measured rather than trusted.

## 15. A green gate is a narrow answer

For most of a day this engine passed the conformance gate at 13 of 13 while it
returned success with the wrong audio on two paths and lost cues to a burst it
caused itself. The gate was not wrong. It asks whether the declared calls exist,
whether every number carries a basis, whether state stays where it is told,
whether a damaged file is reported as damaged. All of that was true. It does not
listen: it cannot hear that a clip is silent, that a provider stopped at 60
characters of a 125-character line, or that twenty requests left in a quarter of
a second and eighteen were refused. A gate proves the shape of a contract, not
the truth of a result. What catches the rest is a test that fails on the defect
before it is fixed, a reviewer who drives the engine the way an app drives it,
and the rule that a unit which produced nothing usable comes back failed. Read a
green gate as the beginning of the evidence, not the end of it.

## 16. The cache that wrote beside the code

Found by running the gate against a fresh extraction of the archive rather than
against the working tree, which is the only way it shows.

The first live voice-catalogue fetch created `tts_engine/.cache/edge_voices.json`
inside the package. Gate 1.1.0's c08 asks what a run ADDED to the package
directory, so on a machine where the file already existed, every run passed; the
working tree had had it since the first build. On a cold extraction the first run
adds it and c08 fails by name:

    tts field=package: expected no file beside the engine's own code is added by
    a run; found added: tts_engine/.cache/edge_voices.json

The read-only case is what makes it a defect rather than untidiness. With the
package directory read-only, which is what a wheel in site-packages, a container
with the code mounted read-only, or an install under Program Files looks like,
`list_voices()` raised:

    PermissionError [Errno 13] Permission denied: .../tts_engine/.cache

The service answered and the engine failed anyway, because it could not write a
cache next to itself. That would have shipped.

What changed:
- `EdgeProvider` takes no cache directory by default, so a provider that has not
  been given a place to keep state keeps none.
- The engine gives it the app's state directory: `<state>/cache/edge_voices.json`.
  `cache_dir_beside_state()` is the only thing that decides the location, and it
  cannot return a path inside the package.
- A cache write that fails costs a re-fetch, never a run: the write is best
  effort, and a failed read falls back to the live service.
- With no state directory and no network, the CLI's `voices` command now fails
  instead of answering from a stale cache. With a state directory,
  `capabilities(live=False)` answers from the snapshot recorded there.

Six tests in `tests/test_review5.py`, two of them the ones that would have caught
it without being told where to look: listing voices with the package directory
read-only, and the whole CLI dub path (subtitles in, encoded audio out, verified)
against a read-only install. Both drive a read-only copy of the tree in a
subprocess, because a directory whose mode bits the filesystem ignores cannot
prove anything. The rest: nothing is written beside the code when voices are
listed, the cache lands in the state directory when there is one, a cache that
cannot be written still returns the voice list, a cache is read when the service
is down, and with no cache directory a failed fetch fails rather than inventing a
file.

The lesson generalises past this file: a verification that depends on the state
of the machine it runs on is not a verification. Every gate run today that
passed this build did so on a warm machine. The cold one found it in a minute.

## 4. The nine defects of build 588cc007

An external reader found these by reading the code against the documents, and
each one was reproduced in this tree before it was fixed. The reproduction
numbers are from that run, not from the fix.

| id | defect | reproduced as | fix | test |
| --- | --- | --- | --- | --- |
| F1 | two concurrent runs overwrite each other, and the docstring says they do not | two runs into one directory left one set of files and one report describing the other's audio | staging directory per run, `output_lock` on the output directory, `output_busy` refusal, atomic publish | `test_two_identical_runs_produce_two_complete_identical_sets`, `test_a_second_run_on_a_locked_directory_fails_fast_with_a_name` |
| F2 | Edge synthesis had no effective timeout | a stream that stops sending held a cue past 40 s; `timeout_s` reached `list_voices` only | `asyncio.wait_for` around the stream, partial file removed, timeout is a retryable `ProviderError` | `test_edge_synthesis_is_bounded_by_its_timeout_and_leaves_no_partial` |
| F3 | cancellation returned while workers still ran | caller told `cancelled` at 0.16 s, a clip landed at 3.02 s | the pool cancels and awaits every worker before returning; `cancel_check` reaches the pacer | `test_cancellation_returns_only_after_every_worker_has_stopped` |
| F4 | preflight used `shutil.which`, ignored `TTS_FFMPEG`/`TTS_FFPROBE` and never checked the version | `ffmpeg` printing `version 1.0-fake` passed preflight | resolve the binary the audio layer runs, read its version, compare with the declared minimum | `test_preflight_honours_the_env_override_and_refuses_an_old_binary` |
| F5 | provider failures escaped as exceptions | a provider that raised on `list_voices` crashed the call | every provider boundary returns a named code | `test_a_provider_that_fails_is_a_result_not_an_exception` |
| F6 | the progress and cancellation contract was not implemented | no progress events were emitted at all | one `_emit` shape, `PROGRESS_STAGES`, terminal `done` from the owning entry point | `test_progress_events_follow_the_documented_shape`, `test_cancelling_through_the_contract_returns_partial_outputs_and_a_code` |
| F7 | outputs written straight to their final paths | a killed run left `dub.wav` at 10,190,848 bytes beside an old mp3, srt and report | staging, `_check_produced`, then one publish step; nothing published on failure or cancel | `test_a_failed_run_leaves_the_previous_set_intact` |
| F8 | video advertised, unreachable | `options.video` was ignored and the CLI `--lang` path never muxed | video input through the contract, per language, with `readback(..., "video")`; CLI `--lang` muxes | `test_video_input_is_muxed_and_read_back` |
| F9 | the rest | 301 tasks for 300 cues at `max_parallel` 2; reversed and out-of-range timestamps silently repaired; a cp1256/cp1252 guess with no way to override; unpinned requirements; `refresh_manifest` writing beside the package; state with no lock, and corruption read as empty | bounded worker pool; `bad_timestamp` and `bad_encoding` refusals with an `encoding` option; pinned `requirements.txt` plus `requirements-dev.txt`; `refresh_manifest(target_dir)`; state lock and quarantine | `test_a_big_cue_count_runs_in_a_bounded_pool`, `test_a_reversed_or_out_of_range_timestamp_is_refused_by_name`, `test_the_encoding_can_be_forced_and_a_wrong_choice_is_named`, `test_a_corrupt_state_file_is_quarantined_and_reported`, `test_two_processes_cannot_lose_one_anothers_state_update`, `test_a_state_lock_held_by_another_process_is_a_named_failure`, `test_refresh_manifest_never_writes_beside_the_package` |

One behaviour changed with F7 and F9 and is worth naming: a run in which every
cue failed used to publish a silent track plus a report saying so. It now raises
`NoUsableAudio` and publishes nothing, because the silent track replaced the last
good dub in that directory. The two tests that asserted the old behaviour
(`test_every_cue_failing_is_a_failure_not_a_silent_success`,
`test_a_provider_that_keeps_refusing_fails_loudly`) were rewritten to assert the
new one; both still fail loudly, and now they also leave the directory alone.

## 5. The r3 round

Layer 3 (the in-house reviewer's pre-flight) and layer 3 driving found these on
r2. Each is a target, and each has a test.

| id | finding | what the reviewer measured | fix | test |
| --- | --- | --- | --- | --- |
| G1 | the run publishes a complete set and then raises | a held state lock: 15 files published, then `RuntimeError state_lock_timeout` at 20.2 s, no result | one state write inside the result, one lock acquisition, failure becomes a warning code (`state_lock_timeout`, `state_unreadable`, `state_write`); status stays `ok` because the delivery is complete | `test_a_busy_state_store_does_not_take_the_delivery_with_it` |
| G2 | the cancellation bound was published as 45000, 40000, and neither matched the code | a cancel during an encode waited out the encoder's tool limit | the child process is killed on cancel; two measured numbers published with their conditions; the contract sentence corrected, because an in-flight request is interrupted now | `test_cancellation_returns_only_after_every_worker_has_stopped`, `tools/measure_cancel.py` |
| G3 | `mux` was emitted but not documented | an app branching on the published list had no branch for it | documented with the rest | `test_every_emitted_error_code_is_documented` |
| G4 | an unreadable state file was quarantined as corrupt | a file present and unreadable was moved aside, taking its measurements with it | unreadable is its own case: nothing moved, nothing written over it, retried four times first (a Windows sharing violation lasts milliseconds), reported as `state_unreadable` | `test_an_unreadable_state_file_is_reported_and_never_moved` |
| G5 | a cue that is only a sound description was spoken | `[موسيقى]` and `[تصفيق]` were synthesized, so the voice said "music" over the music | a bracket-only cue is dropped like a tag-only cue, and a description followed by speech speaks the speech only | `test_a_sound_description_is_never_spoken` |
| G6 | Windows lock staleness was judged by age alone | a crash left that directory refusing for six hours | liveness is probed (OpenProcess on Windows, `os.kill(pid, 0)` elsewhere); age is the backstop for when the probe cannot answer, and that path says so in the refusal | `test_a_lock_whose_holder_is_gone_is_taken` |
| G7 | a video shorter than the dub cut the speech after the whole synthesis was spent | a 3 s clip with a long line: full synthesis, then a truncated video | the run refuses before synthesis with `video_too_short`, carrying the picture's length and a lower-bound estimate and the word "estimate"; padding is opt-in (`options.pad_video`) and the result says the picture was edited; a late catch has its own code, `video_shorter_than_dub` | `test_a_picture_too_short_for_the_text_refuses_before_synthesis`, `test_padding_the_picture_is_opt_in_and_the_result_says_so`, `test_a_run_caught_late_has_its_own_code` |
| G8 | `starting` was emitted twice | a progress bar reset to 0% after the language was known | one `starting`, from the entry point that owns the job | `test_one_starting_event_per_run` |
| G9 | the disk figure was one track's number published as the engine's | 3.9 MB/min published, flat at 10 and 40 minutes; clips vary with cue density | a basis: published MB per minute (4.1 measured, flat 10-40 min), clip KB per cue (297.5 measured), and a derived figure at a stated cue density, each with a tolerance and a condition | `test_the_disk_cost_is_published_as_a_basis_with_its_conditions` |
| G10 | the clip figure was per cue, a number whose meaning depended on an unstated cue length | 297.5 KB per cue implies about 2.1 s of speech per cue; a cue of 3.2 s measures about 471 KB | the per-cue condition states the assumed 2.11 s, and the same cost is published per second of speech: `clips_kb_per_second` 141.0 measured, `clips_kb_per_second_mp3` 24.0 derived | `test_the_disk_cost_is_published_as_a_basis_with_its_conditions` |
| G11 | `PROGRESS_STAGES` was a description, not the source: emit sites passed literals and nothing checked them | the tuple appeared in its own definition, one AUDIT row and a subset assertion, so a typo in a literal for a stage only a video reaches was invisible | call sites read `STAGE_*` constants unpacked from the tuple, and `dub._emit`, `api._emit` and the engine's `emit` all raise on a stage the tuple does not name | `test_an_unknown_stage_is_refused_by_name`, `test_a_video_job_emits_every_stage_in_the_documented_order` |
| G12 | the stage order was asserted only by an audio job, which never emits `muxing` | a video job emits `muxing` after `verifying`; no test reached it | the order test now asserts the audio sequence is the tuple minus `muxing`, and a video job asserts the full tuple with `muxing` after `verifying` | `test_a_video_job_emits_every_stage_in_the_documented_order` |
| G14 | 4.1 MB per minute was printed under three names: `resources.disk.disk_mb_per_minute`, `resources.disk.published_mb_per_minute`, and a legacy `resources.disk_mb_per_minute` whose name said nothing about being legacy | the same value, unit and date three times; a reader cannot tell one measurement printed thrice from three that agree | one name, `resources.disk_mb_per_minute` - the level and the name the contract gives it - with both other copies gone rather than annotated; a test walks the resource figures and refuses two keys carrying the same value in the same unit - it fired first on two languages that each carry 2 voices, which is why it is scoped to the resource figures: written tight enough to fire, then narrowed for a reason | `test_the_disk_cost_is_published_as_a_basis_with_its_conditions` |
| G15 | a fix was asserted on the object and shipped a file that said something else | the clip figures were reordered in the dict and a test asserted the dict's order; the reader meets the serialised manifest, not the object, so the assertion proved the code rather than the artefact | the order was verified in the file itself (byte offsets, three readers, and a regeneration into a fresh directory compared byte for byte), and the standing test now checks the artefact for the thing that was actually wrong - one number under two names - rather than for an order that was already right | the duplicate-value walk in `test_the_disk_cost_is_published_as_a_basis_with_its_conditions`; the order check was deliberately not kept |
| G13 | a measured cost tolerance was half the spread rounded to one decimal, so it sat a half-step above the arithmetic and passed the gate by its slack | 54.9 spread published a tolerance of 27.5 against a half-spread of 27.45, inside the gate's 0.051 by 0.001 | `tolerance_of` carries two decimals, which is exact for a one-decimal range: the published tolerance is the number the refresh rule compares against | `test_cost_entries_carry_range_expiry_and_tolerance` |

The estimate behind the pre-synthesis refusal is **not a lower bound**, and the
first version of this paragraph said it was. The reviewer showed why: a 22
characters-per-second voice reading 432 characters in a dense 5 s slot against a
16 s picture was refused at 18.0 s, while the real track ran 15.2 s and ended at
14.98 s with no padding needed. The number that made it wrong was 24 characters
per second, taken as a nominal cap. It is not the fastest the engine speaks: the
sync engine may compress by `max_speed`, so a voice faster than 15 characters per
second lands at up to 38 characters per second, and the fastest delivery this
build has measured on real voices is 18.0. The estimate now uses that measured
rate times the run's own `max_speed` (18 x 1.6 = 28.8 characters per second by
default), and the detail string names the rate and where it came from.

That makes the estimate a planning number rather than a proof. It refuses a
picture when even the fastest rate this engine has measured, fully compressed,
cannot fit the text, which is the right direction, and it can still be wrong if a
provider speaks faster than anything measured here. That is why the post-synthesis
check exists with its own code: an estimate can be wrong in both directions, and
the late catch is what keeps a wrong estimate from becoming a wrong delivery.

Contract 1.2 changed the output shape in the same round: a slot is
`(kind, language)` with exactly one `primary` file, other files in the slot are
alternates with a different format, and `report` is not a file kind, so the
Markdown rendering is `text` and the JSON is `structured`. The engine enforces
the slot rule rather than only declaring it (`output_slot_duplicate`).

Two behaviour changes came out of this round and are worth naming in front of a
person. A run in which every cue failed used to publish a silent track; it now
raises `NoUsableAudio` and publishes nothing, because the silent track replaced
the last good dub in that directory. And a cue that is only a sound description
is no longer spoken: the line is dropped the way a styling-only cue already was,
so a listener no longer hears the voice say "music" over the music.

## 6. What `verified` does and does not mean

The flag keeps its name, and it now comes with its evidence and its limits:
`outputs[].checks` lists what was established for each file (decoded,
samples_present, duration_matches_report_within_250ms for audio; parsed,
timeline_ok, cue_count_matches_report for subtitles; json_parsed and
required_keys_present for the structured report; read and non_empty for the
rendered one; decoded and duration_matches_report_within_1000ms for video), the
result and the manifest carry `verification_rule`, and the manifest carries a
seven-line `does_not_establish`.

The first line of that negative is the one that matters: this flag can be true
for a dub whose text is wrong. It reads the file back and compares it with what
the run itself wrote, so a recognition or synthesis error appears on both sides
and the comparison cannot see it. What it catches is a delivery that does not
match its own claims: truncated audio, a report that will not parse, a subtitle
count that moved. The external review of the OCR engine found the same shape in
that codebase, which is why the negative is written down rather than assumed.

## 7. The verifier's own references

Layer 3 closed with one sentence worth keeping: the report and the files are
written by the same code, so a comparison between them cannot see a bug that
shortens both. Three references now sit beside it. The subtitle timeline the run
was given (the cues actually spoken) bounds the delivered track from below. The
muxed video's audio track is fingerprinted against the dub, so a file carrying the
source language at the right length fails. And `verify` opens every output the
report lists, including the mp3 and the karaoke timings, checking each word
timestamp against the cue that carries it.

The cancellation number is published as what it is: a stated detection bound (the
50 ms and 100 ms poll intervals) plus a measured return (54.3 ms worst of ten
trials on this machine), and `worst_case_ms` is their sum, 154.3 ms. A single
measured figure would be only the unwound part of a wait that starts earlier.

### Where the measurements came from (26 December 2026)

`measurements.json` carries its own provenance, written by the measuring tools rather
than typed: the machine, the OS and its version, the CPU and architecture, the Python
that took the measurement and where it came from, the engine version, and the date. An
artefact from another machine is evidence about that machine, and a package that says
nothing about where its numbers came from implies they are universal.

    measurements.json sha256 b0da05213a55d53708f8a3dd2a8b2f861cac2dd9e5c9bbde41d53bc718fdc93b
    measured on            e2b.local, Linux 6.1.190+, x86_64, CPython 3.10.12

`tools/pack.sh` recomputes that hash from the file being shipped and refuses to pack if
it differs from the value recorded here, so a swapped record is visible at pack time. It
also refuses a record with no provenance block, and prints both machines when the record
was taken somewhere other than the machine recorded above - a rebuild on new hardware is
legitimate, but it should be a decision rather than an accident.

### Two small deaths in the measuring tool (26 December 2026)

`tools/measure_resources.py` took a reading before the run and then `max(before, after)`. With a
high-water mark the second reading can only be the larger, so the max was dead logic that read to the
next person as if it were subtracting a baseline. It is deleted, not commented out.

And the fallback described in the section above is now a refusal rather than a wrong number, for the
same reason the max went: a line that looks like it does something is worse than no line, because
somebody will trust it.

### If two places compute the same fact, the second one calls the first (26 December 2026)

Two defects in one day had the same shape. `M21`'s snippet pointed at the `getrusage` line, which
became a fallback when the real measurement moved to `VmHWM`, so the mutation went green and said so.
`tools/measure_resources.py` kept its own `getrusage` call and therefore kept the defect the engine
had just been cured of. In both cases a claim was pointing at a copy of the thing rather than at the
thing.

The rule: if two places compute the same fact, the second one calls the first, and a test that
restates the implementation is pointing at a copy. That is why the measuring tool now calls
`tts_engine.mem.peak_rss_kb()` instead of repeating it, why `M24` puts the old read back rather than
asserting the new one, and why the packer refuses to have fields typed back into a record its tools
no longer emit.

### The memory measurement did not measure what its name said (26 December 2026)

`peak_rss_kb()` read `resource.getrusage(RUSAGE_SELF).ru_maxrss`, and on Linux that counter is
not reset by fork and exec: a child inherits its parent's peak. So a measurement taken in a
subprocess reported the harness. The evidence pair, measured directly:

    a child of a small parent              45820 kB
    the same child under a 220 MB parent  235180 kB

The same fault was visible without the experiment: two different budget tests inside one test
run agreed to the kilobyte, because both were reporting pytest's own floor rather than their
own work. A budget that can only ever report the runner cannot catch a run that uses too much
memory, and this one had a provenance block, a hash in AUDIT and a floor.

The fix is `VmHWM` from `/proc/self/status`, which belongs to the current address space and
starts again after exec; the Windows path is unchanged, because `GetProcessMemoryInfo` is a
real API about this process rather than an inherited counter. `M24` puts the old read back and
expects the regression test red:
`test_the_memory_measurement_is_about_this_process_not_its_parent` spawns the same child twice,
once from a small parent and once from a parent holding 200 MB, and requires the two to agree
within 20 MB.

What the corrected numbers are, and how far they moved:

    published MB per minute   4.1    unchanged
    clip KB per cue         297.5    unchanged
    disk-basis ram_mb        53.1 -> 54.1   (+1.0 MB)
    resources.ram_mb         70.7 -> 72.9   (+2.2 MB, +3.1%)

The direction matters more than the size. The old figures were optimistic, not pessimistic: the
record understated the memory this engine needs, which is the unsafe direction for a budget. The
sequence is worth reading in full, because the final number alone hides how it got there:

    53.1   the figure in the record, measured with the inherited counter
    53.5   the first correction, with the engine fixed but the measuring tool not
    54.1   the corrected tool, calling the engine's own function

The first correction moved it part of the way and reported a step that was evidence only that the
figure had moved, not that it was sound. The tool that produced it was measuring the parent's floor
rather than the run's peak, and that was measured rather than inferred from the source line: the
reviewer imported the shipped tool and ran measure(10, False) twice on one machine, once from a small
parent and once from a parent holding 400 MB, and got ram_mb 50.3 and 409.3. Same tool, same track,
only the parent changed, and the figure moved 359 MB. published_mb_per_minute did not move, which is
the confirmation that 4.1 and 297.5 are elapsed and byte based and were never affected.

The budget conclusion is unchanged: a 1.0 MB movement is 0.85% of the 117.2 MB ceiling and about 5.7%
of the 15% tolerance the record states, and the elapsed figures never moved. What changed is the
basis. The record now reports a figure measured by the engine's own function rather than by a copy of
it.

The fallback is gone, and the figure now refuses rather than lying on a platform it cannot measure.
`peak_rss_kb()` reads VmHWM on Linux, `GetProcessMemoryInfo` on Windows, and where neither is
available - a POSIX without /proc/self/status - it raises `mem_unavailable` naming the reason and
saying that `ru_maxrss` is not used because it would report the parent's peak. The regression test no
longer skips there: it fails, because a claim that cannot be checked on a platform is not a claim
proven there, and a skip reports it in the same colour as a pass. `test_a_platform_without_proc_refuses_by_name`
holds the refusal itself, by denying the read and requiring the named error rather than a number.

So the figure is evidence about the platforms that can measure it, and on any other platform the
engine says so by name instead of publishing a number about a different process.

The first correction of this section was incomplete, and the reviewer of the shipped r14 found
it: `tools/measure_resources.py` still took its own `getrusage` reading, so the tool that
produces the disk-basis figure carried the same inherited-counter defect the engine had just
been cured of. The 53.1 -> 53.5 step reported at the time was therefore not evidence that the
figure was sound; it was evidence only that it had moved. The tool now calls
`tts_engine.mem.peak_rss_kb()` rather than measuring a second time by its own means, and the
figure re-measured with the corrected call is 54.1. A tool that measures with its own copy of
the method can keep a defect the engine has already fixed, which is why it now calls the
engine's function instead of repeating it.

The re-measurement also shows what the tool does not write: `clip_files_per_cue`,
`clip_format` and `clip_kb_per_second` are no longer in `measurements.json`, because
`tools/measure_resources.py` does not emit them. `contract.py` supplies the same defaults for
the two it uses, so the manifest's text and numbers are unchanged; `clip_files_per_cue` was
descriptive only. That is recorded here rather than fixed by hand, because a number typed into
a record by hand is the thing this section exists to complain about.

### A budget with no floor passes when nothing is measured (26 December 2026)

Both memory budgets now assert a floor before they compare a ceiling: `peak_kb > 5_000`
in the ten-minute dub budget and in the verify budget. Without it a measurement forced to
zero satisfied both ceilings, so the cheapest way to pass a budget was to measure
nothing - the shape that once shipped a broken measurement under a green table. M21
forces `tts_engine/mem.py` to return 0 and expects the dub budget red; M22 widens the
archive allowance so that a shell script may ship from any directory and expects the
narrowness test red.

`tools/pack.sh` also travels inside the archive, because a guard that is not shipped is
not a guard on what is shipped. It is the only shell script in the tree, and the archive
hygiene test allows `.sh` only under `tools/`: a script anywhere else is still an
unexpected file, and `test_a_shell_script_is_allowed_only_under_tools` holds that line.

### The allowlist belongs to the packer (26 December 2026)

The reviewer put a shell script under `tts_engine/.cache/` in a copy. Both archive hygiene
tests passed, `tools/pack.sh --check` exited 0, and a real pack shipped 88 entries with the
script inside. The widening for `tools/pack.sh` did not create that hole - the filtered
walk predates it - but the hole was real: the tests walked a view that skipped
`__pycache__`, `.cache`, `.pytest_cache`, `out` and `.git`, and the packer applied no
suffix policy at all, so a file inside a skipped directory was invisible to every guard
and shipped anyway.

The rule now lives in `tools/archive_policy.py`, a shipped module that the tests and the
packer both call, and the packer applies it twice: to every path in the tree, where a
directory that never ships is walked and its files refused rather than skipped, and to the
member list of the archive it has just built, before that archive is named or copied. A
test that walks a filtered view is checking a tree that is not the archive; the packer is
what decides what ships, so the packer carries the policy.

Two mutations hold it. M22 widens the policy so that a script may ship from any directory
and expects the narrowness test red. M23 empties the policy's member check and expects the
packer's own refusal test red - the end-to-end test re-baselines its copy first, because
the first version of M23 went red on the baseline check noticing that a source file had
changed, which says nothing about the policy. A red for the wrong reason is not a guard.

Two limits of the policy are decisions rather than oversights. It judges a file by name and
suffix and never reads contents, and the name allowlist is checked first, so a file called
`LICENSE` ships from any directory whatever is inside it - the reviewer put a shebang file
at `samples/LICENSE` and the packer accepted it. That is the price of a name rule: it says
nothing about what a shipped file does, only about what it is called. Reading contents to
close it would need a definition of "executable" that survives every encoding, would fail
open on whatever it could not parse, and would be deciding what ships while pretending to
be a name rule. The limit stands, and `test_a_file_named_LICENSE_ships_from_anywhere` holds
it in place so the next reader meets it as a decision.

The end-to-end packer test copies the tree, and the copy must not carry what a run left
behind: while the mutation table is running there is a journal in the tree, and a journal in
the copy makes the packer refuse for that reason before the policy is ever asked. That is
how this test first went red for the wrong reason under M23. It now excludes the journal, so
the only guard that can refuse the copy is the one the test is about.

`tools/pack.sh` prints the file count and the entry count separately - "files: 78 (86
entries, 8 of them directories)" - because `unzip -l` calls every entry a file, and a tool
that reports directories as files produces a figure nobody downstream can reconcile.

### The suite is shown able to fail (26 December 2026)

A suite of 268 passing tests is a record of what happened, not evidence that the tests
can fail. `tools/mutation_check.py` supplies the missing half: sixteen mutations, one
per claim, each a small revert of the code that makes the claim true, each naming the
test that must go red; an inert control - a comment inside the same function - that
must stay green; and one entry declared as a platform gap rather than left out.

The harness exists because three rounds today were lost to a test that could not fail
for its own defect, and because the Windows fixes were exactly the kind that could be
reverted in silence: the liveness probe, the access-denial branch, the memory symbol
lookup. Those three are entries M01-M05, and they are exercised on Linux because the
kernel calls are passed in as parameters rather than reached through `ctypes`.

What the discipline buys, and what it caught while being written:
- every run clears `__pycache__` and sets `PYTHONDONTWRITEBYTECODE=1`, and every
  restore is verified by sha256 - a mutation and its restore can differ by zero bytes
  (M11 does) and Python would otherwise key cached bytecode on size and whole-second
  mtime;
- the first table had five survivors, and each was a real gap rather than a harness
  fault: the video fingerprint was proved on the function and never through
  `verify_dir`, the cut-short test passed for a different check than the one it named,
  the tolerance test used a spread whose half is exact at one decimal, and one entry
  mutated a test instead of the code. All four were fixed in the tests, and the entry
  that cannot go red here (line endings, M07) is declared with its reason and proved on
  Windows.

### Windows: what a real machine found, and what it changed (26 December 2026)

The engine was written on Linux and the suite ran on Windows for the first time on
26 December. Eight of 259 failed and five behaviours that matter passed: the picture
muxes with both streams at 10.000000 s and the sync holds at the end, the Arabic
user-name state lands inside the path given, a cancelled run leaves an empty outputs
directory and the next run publishes the full set, a 16 s picture runs with no
padding claimed, and a 3 s picture is refused by name with the arithmetic and pads
only when asked. Nothing appears beside the package on either platform.

| # | what Windows found | why Linux could not see it | what changed | test |
| --- | --- | --- | --- | --- |
| W1 | the same job wrote subtitle and report files with a CR on every line: dub_en.srt 194 bytes against 183, dub_en.words.vtt 461 against 451 | text mode translates a newline to CRLF on Windows and to LF on Linux, so the bytes differed while the text did not | every text write in `dub.py` passes `newline="\n"`, so the bytes are the same on both platforms and a digest over the outputs means something across machines | `test_subtitle_and_report_bytes_carry_no_platform_line_ending` asserts on the bytes, not the text |
| W2 | a lock file naming a dead pid was treated as held: `FileExistsError` on `.lock`, then `output_busy` with "its holder is alive" for a pid that had exited | Windows reuses process ids far sooner than POSIX, so a probe that only asks "does this pid exist" answers yes for an unrelated process | `_process_start_time` reads the process's own start time on Windows and `_lock_is_stale` treats a lock as stale when that process started after the lock file was written; POSIX needs none of it and answers None | the existing stale-lock tests, plus the Windows run |
| W3 | `ModuleNotFoundError: fcntl` at two tests, `resource` at two more, so those tests could not even load | both modules are POSIX-only and were imported where they were used | `tts_engine/mem.py` measures peak RSS with `resource` on POSIX and `GetProcessMemoryInfo` on Windows, and the two memory probes import it; the two tests that hold a POSIX flock say so with `pytest.importorskip` | `test_ten_minute_dub_stays_inside_a_small_memory_budget`, the verify memory probe, and the two flock tests skip by name on Windows |
| W4 | `PermissionError` writing `state.json`: "the voice catalogue could not be recorded in the state store" | `os.replace` fails while another handle holds the destination open, and Windows refuses the replace rather than waiting; the reader in this engine is another process polling the same file | the state write retries the replace on `PermissionError` for the same attempts and interval the read path already retries a sharing violation | the state tests, plus the Windows run |
| W5 | `test_contract_v11` expected a state path under `/tmp`, which Windows rewrites to `C:\tmp\...` | the expectation was written as a POSIX path and compared with an absolute one | the test builds the store path under `tmp_path` and compares against `os.path.abspath` of it | `test_state_files_names_the_store_before_it_is_written` |
| W6 | a probe ffmpeg "did not answer -version": the fake binary was a `#!/bin/sh` script | Windows cannot execute a shell script as a program, so the fake was never a program at all | `_fake_tool` writes a `.cmd` on Windows and a shell script elsewhere | `test_preflight_honours_the_env_override_and_refuses_an_old_binary` |

One thing that is NOT a defect: the probe printed a different manifest hash on the
runner because the Windows checkout had rewritten line endings, so it hashed the
checkout rather than the archive. The runner added a `.gitattributes` with `* -text`;
the manifest is unchanged for it. The same checkout had converted the probe's own
input subtitle to CRLF, so whether the engine or the input supplied the CR is answered
by the next Windows run: the parser already normalises CRLF and CR to LF on read
(`subtitles.py`), and the writers now fix their own line endings either way.

The lock is worth its own line, because the first fix made the failure harder to see.
Round one asked whether a handle could be opened, which answers "does this process
OBJECT still exist". Round one's guard - a process that started after the lock file
was written cannot be its holder - was correct reasoning about pid reuse, and it then
defended the wrong answer: the dead child had started BEFORE the lock file, so the
guard said "the holder is this process" and kept the lock. A second, correct check on
top of a wrong first one produced a confident wrong answer instead of a doubtful one.
The rule: ask the primitive that answers the question you actually have - is it still
RUNNING, not does it still EXIST - and add guards only for a failure you have seen.

## 18. Two records that were true where they were made

Two defects this round are the same shape as everything else here, one layer out
from the code: a record or a check that was correct in the place it was written
and false everywhere it was read.

**The record that named its own machine.** `records/mutation-table.json` shipped a
field `ran_in` holding the absolute path of the tree the table ran in. The table is
meant to be reproduced, and its own header says so, so the reviewer unzips the
archive and runs it. That run rewrites the record with a new path, the manifest's
build value then recomputes to something else, and `pack.sh --check` refuses the
package as not being what its code generates. The package was fine where it was
made and refused itself in the reviewer's hands, after the reviewer had done exactly
what the record asked. The record now carries `"ran_in": "<package root>"` and the
run prints the absolute path to the console, where a reader can see it and no
shipped byte depends on it. `test_the_mutation_record_names_no_path_of_this_machine`
holds both halves: the record says `<package root>`, and the writer still writes that
marker.

The rule, for the next person writing a record: a shipped record may name what is
true everywhere it will be read. A path, a hostname, a pid, a run time or a temp
directory in a shipped file makes the artefact reproducible only on one machine, and
the failure shows up as the package refusing its own manifest rather than as a
missing fact.

**The test that read the table's copy of the string.** The first version of the test
above searched `tools/mutation_check.py` as text for `"ran_in": "<package root>"`. The
mutation table's own entry for that claim quotes that exact line, so the search found
the quoted copy inside the table and stayed green while the real `json.dump` call went
back to writing the machine's path. The mutation went green, which is how the mistake
was caught before it shipped: M25 was the one entry that would not go red. The test now
parses the writer with `ast`, finds the `json.dump` call whose first argument is a dict
with key `ran_in`, and requires its value to be the constant. A quoted copy in the same
file is not a call node and cannot satisfy it.

That is the M21 shape again: a check that points at a copy of the thing instead of at
the thing. It is worth stating as a rule because it keeps recurring. When a test asserts
on source text, the mutation table that proves the test is itself source text, and any
entry that quotes the asserted line will satisfy a substring search. Either assert on
the parsed structure, or assert on the artefact the code produces.

## 19. What the Windows row found, and what it was not

The runner's first pass on this engine reported four failures, all in one test file,
and none of them was in the engine's behaviour. A fifth failure, in a different file,
came from the review rather than the runner and is recorded at the end of this
section: it is the test that read an Arabic report in the locale encoding. So the row
was five failures across two files, of which two causes were separators.

**A finding printed the path of the machine it ran on.** The packer's policy reported
the refusal with a native path, so the same finding read two ways depending on where it
ran and could not be compared across runs. Every path the policy compares, records or
prints now goes through `archive_policy.posix()`, and `check_paths` reports the
normalised path.

**The baseline was written in one spelling and compared in another.** `pack.sh` walked
the tree with `os.path.relpath` and compared the result against a baseline recorded in
POSIX form, so on Windows every provider and module mismatched in both directions at
once and the packer refused a package it had just written. The comparison now lives in
`archive_policy.baseline_problems()`, `python_sources()` lists the files in one
spelling, and the baseline writer in `tools/mutation_check.py` calls it rather than
walking the same directories a second time. Two lists that agree today are two lists
that will disagree later, and the symptom would be a baseline that fails every entry
at once.

The tests for both were green on their first run, which was the same trap one layer
down: built from `os.sep` they cannot tell normalised code from unnormalised on Linux,
where `os.sep` is already a forward slash. They now use a literal backslash, and the
mutations that restore each defect go red.

**Two things the same row found that are not separators.** A file prefix reached file
names unvalidated, and on Windows CON, NUL and COM1 are devices rather than files, a
colon or star is refused by the filesystem, and a trailing dot is dropped so two runs
can land on one name; `validate_file_prefix` now refuses all of them where the options
are built, before anything is written. And the manifest writer replaced its file with a
bare `os.replace` while the state writer already retried a sharing violation: the same
fix, one call site over, now applied.

**The fifth failure, from the review rather than the runner, and it was the test's.** `tests/test_languages.py` read
an Arabic run report with `json.load(open(...))` and no encoding. The engine writes it
with `ensure_ascii=False` and utf-8, which is right; the test read it in the locale
encoding, which on an en-US Windows box is cp1252 and cannot decode that report. One
argument on the open. Recorded here because a suite that fails for a reason outside the
engine is still a red row, and the next reader should not go looking in the engine.

**Known and unproven, recorded rather than fixed, and why it was not fixed.** The clip
and output-set publishes in `dub.py` (`_publish`) have no retry either, so an indexer or
a scanner holding one clip open is a plausible Windows-only failure there. The manifest
writer is closed; the publish path is not. It was left open deliberately rather than for
time: a retry changes what a failed publish does, and a change to how a failure behaves
should arrive with a test that fails first on a real Windows hold, not with a guess
written on Linux. Nothing here has been run on Windows to show it failing, and this
paragraph is the record that says so.

**Why this engine's CONTRACT.md carries no note about `generated_at`.** It should
carry one: a reader of the shipped document who only knows 1.3 is told to expect
`capabilities.generated_at`, and nothing there says it went away, which is a real gap
in the document. But the document is shared, and a copy that differs per engine is
worse than a document with a gap: three engines shipping three hashes means a consumer
cannot tell which text it is reading, and the gap is findable while the difference is
invisible. So the fact lives here, in this engine's record, and the document stays
byte-identical across the three packages at sha256
541e8c9d60f0c6d41d8189abdda9055c1a94393a1e1ba3d9725749d529d510b3. The note becomes
part of the next contract revision, issued once and adopted by all three together,
with a new hash all three carry.

## 20. Claims the code contradicted, and the two that were design decisions

The independent review of r33 read the source without running it and named four things.
Two were real and are fixed here; two were design decisions that nothing in the package
had written down, and are documented instead.

**A limit that said there was none.** The manifest published
`limits.max_minutes` as null with the code `not-enforced` [before-the-fix], and ENGINE-NOTES said in
words that no maximum track length was enforced, while `dub.py` refused any track over
`MAX_TRACK_MS` (four hours). The reviewer measured it: a five-hour subtitle file came
back failed with "over the 14400000 ms limit for one run", and the same result carried
`not_applicable: {"limits.max_minutes": "not-enforced"}` [before-the-fix]. The answer said there was no
limit in the very result that refused for exceeding it.

The fix makes the claim true rather than rewording the note: the limit is published as a
policy envelope of 240 minutes derived from `MAX_TRACK_MS`, the entry that said no limit
was enforced is gone from `not_applicable`, and
`test_the_published_limit_is_the_one_the_engine_enforces` asks the code for its limit,
asks both documents for theirs, refuses a five-hour track, and checks that the refusal
does not also say there is no limit.

The class is worth stating because it is the shape that keeps recurring: a published
claim the code contradicts is invisible to any check that reads the manifest for the
claim and the code for the behaviour. Nothing compares the two unless something is
written to compare them. OCR had the identical shape, publishing `network: false` while
its live path dialled a resolver.

**A verified flag on files that were never read.** `VERIFICATION_RULE`, which the
capability answer carries, promises that `outputs[].verified` is true only when the file
was read back from disk and compared with what the run wrote, and that
`outputs[].checks` names which checks held. The cancelled-run path emitted
`"verified": True` with the readback "produced before the run was cancelled" and no
`checks` key, having read nothing: the reviewer truncated the audio to zero bytes and it
came back verified true with `size_bytes: 0`. The flag now says false, `checks` is an
empty list, and the readback says the file was not read back because the run was
cancelled. `test_a_cancelled_run_does_not_call_a_file_it_never_read_verified` pins it
with a zero-byte file.

**The two that are design decisions, now written down.** Publishing replaces whatever
sits at a fixed output name in the caller's directory, and with `keep_clips` a
successful rerun replaces the previous run's kept clips rather than keeping both. The
reviewer's reading is right: the `rmtree` and the replace happen inside `_publish`, which
runs under `output_lock(opts.out_dir)` and after `_check_produced`, and the clip
namespace hashes the subtitle's absolute path, the voice, the prefix and the cue texts,
so a collision is the same logical run rather than another one. Neither is a contradicted
claim, because nothing in the package promised otherwise; both are now stated so a caller
can decide. A guard against overwriting was written and then removed: it refused a rerun
whose bytes differed, which would have broken the ordinary case to protect a file the
caller chose the name of.

**One known gap closed, one still open.** `_publish` now retries a sharing violation the
way the state and manifest writers do, and
`test_the_publish_path_retries_a_sharing_violation` makes `os.replace` fail twice and
requires the publish to land, so the old G1 is closed and removed from the gap list. The
Windows process creation flags (G1 now) are still absent for ffmpeg and ffprobe:
unproven here, and unprovable without a Windows run.

**And one line on what `verified` does not mean.** The readback parses, decodes and
measures; it does not listen. Silent audio is well formed and verifies true, and
`verify_dir` is the deeper check. The field name invites more than it means, and that is
now in ENGINE-NOTES rather than left to be discovered.

## 21. The store, the retry that waited for the wrong refusal, and a dead entry

Three findings from the Windows run and the review of r36, all fixed here.

**A capability answer that raised on its success path.** `capabilities(live=True)` caught
the probe's failure and then, four lines below the comment that says a capability question
never raises, called `state.update` outside the try. With the state directory unwritable,
`capabilities(live=True)` raised `RuntimeError: ... cannot be written: Permission denied`
while `capabilities(live=False)` answered - the store taking down a question the engine
could answer. The catalogue is a cache, so the store write now has its own guard: the
probe succeeded, so the answer is live with the voices it returned, and the next live call
tries the cache again. The probe's own failure is not swallowed; that is what turns `live`
false and it is reported there. Three states are pinned by
`test_a_capability_answer_survives_an_unwritable_store`: probe succeeds and only the store
fails (`live` true, voices present), probe fails and the store fails (`live` false, nine
languages), and both fail with no stored catalogue to fall back on (`live` false, no
voices, no raise).

**A retry that waited for the rare refusal and treated the common one as permanent.** The
Windows run lost 22 of 50 state updates in
`test_two_processes_cannot_lose_one_anothers_state_update` (run 52010954798) - and the next
Windows run of the same test passed (52012711047), so this is a timing-dependent race
observed once, not a standing failure, and one pass after one failure says nothing about
the rate. What the record may claim is exactly this: the refusal that produced the loss is
now waited out, measured by stubbing `os.replace` on Linux and observed once on Windows
where the same test then passed. If it fails again with `state_unwritable` in the log, the
retry was insufficient and sharing the file for delete is next; if it fails again without
it, the loss is not the refused replace at all and G2 - the lock - is the finding. It lost
22 of 50 with `os.replace` raising
`PermissionError [WinError 5] Access is denied` and the update reported as
`state_unwritable`. The loop only retried winerror 32 or 33, on the reasoning that 5 is "a
permission the engine does not have and will not get by waiting". It is not: replacing a
file another handle has open without delete-sharing fails with ERROR_ACCESS_DENIED, and
Python's `open()` shares read and write but not delete, so 5 is precisely what a reader
holding the file produces. 5 is now retried in the same bounded loop (four attempts, 0.1 s
apart), and a refusal that never clears still ends as `state_unwritable` with the original
exception attached - the exhausted retry used to re-raise the bare `PermissionError`, so
the named error is now the outcome in both directions.
`test_a_state_write_retries_the_access_denied_a_reader_causes` pins it: one denial is
waited out and the update lands, a denial that never clears raises `state_unwritable`.

Both tests were run against r36's bytes before this change and failed there - the store
test on the raise, the retry test on `state_unwritable` - and both pass here.

**A dictionary entry nothing emitted.** `NOT_APPLICABLE` carried
`languages_note: no-catalogue-yet` and `not_applicable()` never emitted it, because
`languages_note` always carries a code and is never null. An entry nothing produces is a
claim the code does not make, so it is removed, and the comment where it stood says why.

**One thing is recorded as unmeasured, not fixed (G2).** The failing test is two threads in
one process, and the lock is `msvcrt.locking` on a byte range. Whether that serialises two
handles inside one process the way `fcntl.flock` does is not established here and must not
be guessed at: if the Windows run lands 50 of 50 after this change the question is closed
by the same run, and if losses continue with no `state_unwritable` in the log then the lock
is the next finding and a real one.

## 22. One guard for the whole answer, and a limit on the track

**The guard is one guard.** r37 wrapped the catalogue write and left the rest of the body
open. A blind reader and then the reviewer measured the states, each call built outside
the try so the raise was attributable: an unreadable state file raised from the write
("state_unreadable"), a missing state path raised from the same write ("no state path
supplied"), a provider raising ValueError or KeyError escaped the two-name catch, a call
made inside a running event loop raised from `asyncio.run`, and an unknown provider name
raised from `_provider()` on the first line of the function. `capabilities` now attempts
the whole answer and turns any failure to produce it into a record with `live: false` and
whatever catalogue could be read; the body moved to `_capabilities`, and the degraded
record is built without touching the store or the provider at all. The provider catch is
widened to `Exception` on purpose: the two names covered the shipped adapter, and a
caller-supplied provider can refuse in any name it likes. Six tests, one per state, each
asserting the record's shape rather than only that nothing was raised.

**The limit is on the track.** The manifest publishes 240 minutes and says a longer track
is refused before any work starts. Only the subtitle timeline was compared with it, so a
caller's `total_ms` and a picture longer than the limit both produced a file longer than
the manifest says cannot exist - measured as a 14460.000042 s wav from three seconds of
subtitles. The refusal is now one function, `check_track_length`, which refuses when the
subtitles, `total_ms` or the picture exceed the limit, and the boundary is tested at the
limit and one millisecond over for each of the three. Refusing was chosen over rewording
because the manifest's sentence is a promise about what the engine will produce, and the
alternative - "the limit applies to the subtitle timeline" - would tell a caller that a
four-hour-plus file is expected behaviour.

## 23. The manifest carried the day it was built

The gate compares the manifest the engine serves with one regenerated from the package, and
`policy()` stamped every envelope with `date.today()`. The comparison therefore passed only
on the day the package was built. Measured on r38: regenerated on its own build day it was
byte-identical, and regenerated on any other day it differed at 186 leaves - 92
`measured_at` values, 88 of them on measured envelopes and 4 on policy ones, and 94
`expires_at` values, 88 following their own `measured_at` and 6 following the clock. A green from that
comparison was a dated observation, not a property of the archive.

It was worse than reproducibility. An envelope with `basis: "measured"` was dated by the
build clock while citing an artefact recorded earlier: 88 of r38's envelopes carried
`measured_at` 2026-12-27 next to a `sample_ref` naming a catalogue recorded 2026-12-26, and
the shipped file carried both dates at once (97 occurrences of 2026-12-26, 93 of
2026-12-27). A document claimed a measurement date it had not measured. Every earlier cut
agreed with itself only because the build and the measurement fell on the same day.

Three things fix it, and they are separate. A measured envelope is now dated by the artefact
its own `sample_ref` names, through `_recorded_at`. A policy or derived envelope is dated by
`_manifest_date()`, which is the newest `recorded_at` across the artefacts in
`measurements.json` - so the anchor moves exactly when something is measured, and a rebuild
moves nothing - with `measured_on` when the file carries no artefacts, and the constant `PINNED_DATE`
only when there is neither an artefact nor a `measured_on`. And the expiry filler uses the same
anchor.

Three tests hold the three claims, and each one has to be read for what it establishes.
`test_every_measured_envelope_is_dated_by_the_artefact_it_cites` is a census of the shipped
file: 95 measured envelopes, every one agreeing with the artefact it cites.
`test_an_artefact_recorded_after_the_measurements_file_still_dates_its_own_envelope` is the
proof, and it needs two artefacts recorded on different days - with one date for everything,
the anchor and the derivation agree and a test would pass with the derivation removed.
`test_the_manifest_regenerates_identically_on_the_build_day_and_either_side` regenerates with
the clock moved to the build day, the day after and 2027-06-01 and requires the shipped bytes
each time.

**The trade a pinned date makes, written down before it is discovered.** An envelope's
`expires_at` is now a fixed date - ninety days after the measurement date - so it does not
move when the manifest is regenerated. That is the correct reading: a number measured on
26 December expires in March whether or not the file was rebuilt in January, and a package
built long after its measurements should be honest about being stale rather than silently
re-dating itself. The cost is that on 27 March 2027 the cost entries come back expired and unusable, so the
operation has no usable cost left to route on - measured at that date on these bytes: the
arithmetic itself holds, `expired` is true and `usable` is false. The answer is
re-measurement - regenerate `measurements.json` and cut again - not a date that follows the
clock. The capability answer already marks each cost entry `expired` from its own envelope,
so a caller learns it from the record rather than from a failure.

**And a warning that fired on every run.** A probe attempted from inside a running event
loop created its coroutine before `asyncio.run` refused it, leaving an un-awaited one behind
and a `RuntimeWarning` in every suite run. The loop is now checked before the coroutine
exists, and the test that covers it asserts no such warning is raised.

## 24. The note that named a probe that did not happen, and a manifest with no catalogue

**`languages_note` said "catalogue-probed" on an answer that reported `live: false`.** With
the network blocked and a readable store the answer came from the store and the note still
claimed a probe. It now names where the languages came from: `catalogue-probed` only when a
probe answered, `catalogue-cached` when they came from the store, `no-catalogue-yet` when
there are none - and the per-language `note` carries the same distinction.
`test_the_note_never_says_probed_when_nothing_probed` fails if the note claims a probe while
`live` is false.

**A manifest with no catalogue, and what raises on the app's path.** With the catalogue
removed from `measurements.json` and the network blocked, `build_manifest` used to raise
`ProviderError: could not list Edge voices and no cached list exists`. Nothing on the app's
path catches it: `manifest()` and `refresh_manifest()` call `build_manifest` and neither is
wrapped. The counts now come from the state store when it has them, and when it does not the
refusal is named - `catalogue_unavailable`, with the provider's own error chained - because a
manifest needs counts and this engine will not publish invented ones. That is a limit to
know rather than a crash to discover: a bad `measurements.json` produces a named refusal from
a call the app makes at startup, not an exception from a library call inside it.

**A guard with no test is a fix the next reader deletes.** The stored-catalogue row missing
its `id` raised a `KeyError` until the guard went in, and only the guard's existence kept it
closed. `test_a_catalogue_row_without_an_id_does_not_raise` pins it now.

**And the pinned constant is checked against the artefacts.**
`test_the_pinned_date_is_the_latest_artefact_date` requires `PINNED_DATE` to equal the latest
`recorded_at` in `measurements.json`, so the next re-measurement cannot leave the policy
envelopes on an old date without a test going red.

## 25. Twelve declarations, six that did not bite, and a record that cannot be half written

**Six of the twelve declaration tests proved nothing until they were run by mutation.** The
reviewer's finding was exact: five held, six did not, one had nothing to drop. Each of the six
was rewritten and then checked by breaking the code the test is supposed to defend.

- *Binaries.* The test had replaced `check_binaries` itself, so it asserted its own fake. It now
  writes a real `ffmpeg` script on `TTS_FFMPEG` that prints `5.0`, and asserts the refusal names
  `binary_missing` and the `6.0` it needs. `M61` (binary check disabled) turns it red.
- *The core count.* The old test asserted that synthesis was sequential, which is a claim about
  the code's shape rather than about what it does. It is replaced by
  `test_declares_the_concurrency_its_own_limit_publishes`, which measures the peak number of
  provider requests in flight and asserts it equals the manifest's `limits.max_parallel`. `M70`
  (that limit 4 -> 8) turns it red on `(8, 4)`.
- *Cancel granularity.* Nothing observable distinguishes a cancel that arrives between units from
  one that arrives inside a unit, so the test does not claim it. It is now
  `test_a_cancel_between_units_returns_no_partial_delivery`, and the coverage record says in
  words that the granularity itself is not provable from outside the engine.
- *The detection bound.* The test asserted a cancel was noticed within five seconds while the
  manifest declares 100 ms. It now asserts the measured latency against
  `manifest["cancellation"]["detection_bound_ms"]["value"] + 500`, so the number it checks is the
  number the engine publishes.
- *Subtitle formats.* It asserted only that the run failed. It now asserts the error code
  `run_failed` and the sentence "no cues parsed", so a run that fails for another reason cannot
  satisfy it.
- *Output kinds.* It asserted that some output was written. It now compares the manifest's
  declared `produces` list against the kinds a real run emits, including the muxed video case.

**And the one with nothing to drop.** The manifest says `translates: false`, and nothing in the
engine implements translation, so there is no enforcement to remove and no mutation that could
prove a test of it. The coverage record says that plainly rather than counting a test that cannot
be broken as if it had been. `test_declares_no_translation` pins the observable half: the
subtitle the engine produces carries the source text unchanged.

**`cpu_cores` was worded about the wrong thing, and the sentence now says what happens.** The
entry read "synthesis and rendering run sequentially in one process". Rendering is sequential;
synthesis is not - the run measured four provider requests in flight inside that one process,
which is what `limits.max_parallel: 4` publishes. The published limit was right and the sentence
beside it was not, and the sentence is what a reader believes, so the sentence changed rather
than the limit: "rendering runs sequentially in one process; synthesis issues up to max_parallel
concurrent provider requests". Naming `max_parallel` inside the sentence is the part that keeps
the two from drifting apart again; the test that measures the peak against the limit also
requires the name to be there, and `M71` (the name replaced with "many") turns it red.

**The record cannot be half written.** One `--only` run rewrote `records/mutation-table.json`
with two rows, and the next archive was 11 KB short of the table it claimed; a killed run left a
source mutated and a journal behind. `tools/mutation_check.py` now refuses to write the shipped
record unless every entry in the table ran, writes it to a temporary path and moves it into
place, cleans that temporary up when it refuses, and a subset run must pass `--partial-record`,
which writes `.mutation-table.partial.json` and leaves the record alone.
`test_the_shipped_mutation_record_describes_the_whole_table` requires the row count and the row
ids to equal the table's, and `test_a_subset_run_refuses_to_write_the_shipped_record` runs the
guard against a copy of the tree: exit 3, the shipped record's bytes unchanged, no partial file
written.

**Two codes that a substring chooses.** `state_lock_timeout` and `state_unreadable` are picked
out of the store's own message text, so a test can only pin that the code appears, not where it
came from. Warnings carry no structured code the way errors do; that is a contract item and it
goes in the revision with the other five rather than in a local patch. Until the shape changes
the coverage record says so in words instead of implying a test proves it.

## 26. A sentence the engine outgrew, and the sweep for its siblings

**`cancellation.granularity` said the cancel waited for a boundary. It does not.** The claim
lived in three shipped places and all three were false: the manifest field `mid_unit` with the
comment behind it in `contract.py`, the vocabulary row in `ENGINE-NOTES.md`, and the sentence
"a cancel is noticed between provider requests or between steps, never inside one: the run stops
at the next boundary, not mid-sentence". The code denied it: `dub.py`'s watcher is documented as
noticing "a cancel while a request is in flight, not only between cues", the same manifest's
`detection_bound` says the cancel is "polled every 50 ms while a provider request is in flight",
and a shipped measurement records a cancel returning while a request was in flight.

The reviewer measured it instead of reading it: a provider whose `synthesize` sleeps 2.0 s per
cue, with a cancel visible 320 ms in. The cancel became visible at +320 ms and the run returned
cancelled with no outputs one millisecond later. The engine interrupts the request; the sentence
said it could not. The engine was not touched - the sentence was.

The true sentence now stands in all three places: a cancel lands mid-unit, it is polled during
work (every 50 ms while a provider request is in flight, every 100 ms while an external tool
runs) and interrupts that work rather than waiting for the next boundary, and a cancelled run
publishes nothing partial. `test_a_cancel_interrupts_an_in_flight_request_and_publishes_nothing`
is that measurement: a 2.0 s provider, a cancel 320 ms in, cancelled with no outputs and back in
under 1.8 s. `M72` (the watcher stops cancelling its workers) turns it red.

**The detection bound was measuring the wrong interval.** It timed the return against the moment
the engine happened to ask, so a run that asked every two seconds looked instant. It now measures
from the moment the cancel became available, against the number the manifest publishes.
`M75` (the poll interval 50 ms -> 2.0 s) turns it red.

**Two rows the record said it did not have, now added.** `accepts[].formats` and
`operations[].produces` carried "no mutation row yet" in `records/code-coverage.json`. Both now
have one: `M73` removes the parser's no-cues refusal and the `.ass` file stops failing with
`run_failed` and "no cues parsed"; `M74` drops `report_md` from the file list and the run stops
producing the `text` kind its `produces` list declares. The record is now stronger than the cut
it described before this round.

**The sweep, because this was the third sentence of its kind in one night.** The `cpu_cores`
sentence, the decode clause in a `measure_failed` message, and this one are one pattern: a
published sentence outliving the code it describes, caught every time by someone measuring. Every
string in the manifest was read for "never", "only", "always" and "cannot". Seven were found.
Five are statements about a measurement or a rule and stand as written. Two were checked by
running the case rather than reading it: a `.docx` and a `.csv` fed to the engine as subtitles
both fail with `run_failed` and "no cues parsed", which is what `scope_excluded` says they do. And
the cost rule's "an expired envelope is never used as a number" was read against the code that
sets `cost_state` to unknown and `usable` to false when an envelope has expired.

## 27. Who measured, and the sentences cleared by reading

**A date is not an identity.** `records/matrix-2026-12-26.json` said
`"measured_on": "26 December 2026, on the tree this archive was built from"`, and both matrix
writers wrote "a fresh run of this archive". A reader of that record could not tell whether the
cost in front of them was measured on their machine or on the builder's, and the tree it gestures
at travels inside the package, so it says the same thing everywhere and answers nothing.

The manifest now publishes `build_identity`: the content digest of every external binary the
engine runs, over the lines `<name> <sha256>`, ffmpeg first and ffprobe beside it because the
duration and the track checks both come from them. It is deliberately not the build value. The
build value is a digest over the files the package ships - what was shipped, never who measured -
and a version string is not an identity either, since two builds of one ffmpeg version can return
different durations for the same audio. The located path is not published: a machine path is true
on one machine and false everywhere the manifest is read. `test_the_machine_identity_is_the_bytes_not_the_tree`
pins the digest to the bytes (a changed binary changes the identity, and the tree hash is not
involved); `M76` (the identity computed from the build value instead) turns it red.

When no binary can be located there is no identity, and the block says so with `current: false`
and a reason rather than inventing one.

**The 26 December record is not current, and now says so.** Its machine's binary digests were
never recorded, so it cannot be stamped: `measured_on` is null, `measured_current` is false, and
`measured_on_reason` names what could not be found and how to re-stamp it by running
`tools/matrix_run.py` on a machine whose binaries can be hashed. Both writers now write
`measured_on`, `measured_current`, `measured_on_reason`, `measured_with` and `measured_at` at the
moment they run. A row that says "I do not know whose machine this is" is honest and reads as
not-measured-here; a row stamped with a guess is the defect the check exists to catch, and it
would pass.

**The five sentences cleared by reading, and the one that was false.** The prose sweep in section
26 found seven strings and two were checked by running the case. The other five were cleared by a
person reading them. One of those five was wrong, which is the whole lesson:

- `verification_rule` - **false, and now fixed.** It said the audio was "compared with the report
  within 250 ms" while the comparison outputs[].checks makes is 1 ms for a wav and 48 ms for an
  mp3; 250 ms is the run's aggregate length error, a different check two keys away. Reading
  `verify.py` beside the sentence did not catch it, because the number was real and belonged to
  something else. The reviewer caught it by shortening a wav by 100 ms and watching the
  verification fail with "tolerance 1 ms". The sentence now names the format tolerance from
  `audio_length_tolerance` and the aggregate separately, both interpolated from
  `AUDIO_LENGTH_TOLERANCE_MS` and `AGGREGATE_DURATION_ERROR_MS` so they cannot drift, and
  `test_the_verification_sentence_quotes_the_tolerances_the_code_compares` holds the sentence to
  the manifest's values and to `verify.THRESHOLDS`. `M77` (the aggregate 250 -> 500 in the
  contract only) turns it red.
- `disk_mb_per_minute.sample` ("published files only ..., flat from 10 to 40 minutes") - cleared
  by reading here, then **verified by the reviewer's measurement**: flat at 4.1 across 10 and 40
  minutes on all four basis rows.
- `audio_length_tolerance.wav_ms` ("a wav is sample-exact: the only slack is rounding") - cleared
  by reading here, then **verified by the reviewer's measurement**: 4250.042 ms against a report
  of 4250.
- `not_applicable.accepts[].codecs.audio` ("output-only") - still cleared by reading: a statement
  about the contract's vocabulary, checked against the vocabulary.
- `cost_rule` ("an expired envelope is never used as a number") - still cleared by reading: the
  code sets `cost_state` to unknown and `usable` to false on an expired envelope.

Two of the five now rest on a measurement and two still rest on judgement. They are listed as such
because reading is the method that missed the first one, and a reader deserves to know which
sentences in this document were cleared that way.
