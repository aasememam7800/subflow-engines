# tts_engine - voices and subtitle synchronisation

A standalone piece: it turns a subtitle file into spoken audio whose speech lands
on the subtitle timings, in one or more languages, and writes back subtitles and
word timings that match the audio it produced. It is not wired into the app and
nothing here is imported by the app build.

## The one call the application makes

```python
from tts_engine import DubRequest, Target, dub

result = dub(DubRequest(
    subtitles="in.srt",
    out_dir="out",
    languages=[Target("ar", "ar-EG-SalmaNeural"), Target("en", "en-US-AriaNeural")],
    provider="edge",          # chosen explicitly; there is no default provider
    online_consent=True,      # only after the app showed the privacy notice
))
if result.ok:
    print(result.outputs["ar"].audio)      # out/ar/dub_ar.mp3
    print(result.outputs["ar"].subtitles)  # out/ar/dub_ar.srt
```

`DubRequest`, `DubResult`, `LanguageOutput`, `dub()` and `dub_async()` are the
stable contract (`API_VERSION = 1`). Everything else in the package is internal
and may change. Inside an event loop use `await dub_async(...)`.

**This is not translation.** The engine speaks the text it is given. The app
translates and hands each language its own subtitle file. A target is therefore
"speak this text with this voice", and if the text's script does not match the
voice's language the call is refused with a message that says so rather than
reading Arabic with an English voice. `allow_script_mismatch=True` (CLI:
`--allow-script-mismatch`) says "I know, speak it anyway".

## What it does

1. **Voices follow the language.** Each target is a language plus a voice. A
   voice that does not cover the language is refused with a message naming what
   it does speak and which voices do cover the request; there is no silent
   fallback to another language.
2. **Several languages in one run.** Each language gets its own directory, its
   own audio, its own retimed subtitles and its own word timings, because those
   describe that language's audio and nothing else. File names carry the
   language: `dub_ar.mp3`, `dub_ar.srt`, `dub_ar.words.vtt`, `report_ar.json`.
   The directory is the full language tag, so `ar-EG` and `ar-SA` are `ar-eg`
   and `ar-sa` and cannot overwrite each other; two targets that would land in
   the same directory are refused.
3. **Synchronisation.** A cue's slot ends where the next cue starts. Speech that
   fits plays from the cue start; longer speech is time-compressed with `atempo`
   (pitch kept) up to `max_speed`; what still does not fit is reported as
   overflow instead of drifting across the video.
4. **Silence trimming.** Provider audio arrives padded with leading silence
   (120-260 ms measured on Edge). Each clip is trimmed to its audible speech
   before placement, which is what makes the speech start on the cue.
5. **Level matching.** Every cue is brought to the same RMS (-20 dBFS target,
   capped boost, peak guard).
6. **Encodings.** UTF-16 (Notepad's "Unicode"), UTF-8, UTF-8 with a few damaged
   bytes (replaced, warned), then cp1256/cp1252 chosen by content. A UTF-8
   Arabic file is never mistaken for cp1256 mojibake: the damaged-UTF-8 check
   runs before the legacy code pages.
7. **Outputs.** `<prefix>.wav`, `.mp3`, `.srt` (retimed), `.words.vtt` (inline
   word timestamps), `report_<lang>.json`, `report_<lang>.md`, and optionally a
   video carrying the dub (`replace`, or `mix` with the original at -12 dB).
8. **Verification.** `verify` re-reads the rendered track, finds where speech
   actually starts, and compares it with the plan after subtracting each clip's
   own attack. It fails on drift, on failed cues, on overlapping speech, on
   clipping, on a retimed subtitle that overlaps or loses a line, and on a cue
   it cannot find.

## Quick start

```bash
pip install -r requirements.txt          # edge-tts + numpy
# ffmpeg and ffprobe on PATH (TTS_FFMPEG / TTS_FFPROBE override)

# --provider is required: no provider is chosen for you. Edge is an online,
# unofficial service, so it also needs --online-consent (the text of every
# subtitle line is sent to it over the internet), unless consent is already
# recorded in the state file named by --state-dir.
python3 -m tts_engine voices --provider edge --online-consent --lang ar
python3 -m tts_engine dub --srt in.srt --out out --lang ar=ar-EG-SalmaNeural --provider edge --online-consent --verify
python3 -m tts_engine dub --srt in.srt --out out --lang ar=ar-EG-SalmaNeural --lang en --provider edge --online-consent --verify
python3 -m tts_engine dub --srt in.srt --out out --voice en-US-AriaNeural --provider edge --online-consent --video in.mp4 --video-out dubbed.mp4
python3 -m tts_engine verify --dir out/ar
```

## Options that matter

| flag | default | meaning |
| --- | --- | --- |
| `--lang LANG[=VOICE]` | none | repeatable; the voice is chosen for the language |
| `--voice` | none | single-language run; the language comes from the voice |
| `--max-speed` | 1.6 | hardest time-compression allowed (1.0-4.0) |
| `--min-gap` | 40 ms | silence kept between two cues' speech |
| `--start-mode` | `cue_start` | or `center` inside the slot |
| `--overflow-policy` | `report` | or `shift` (push later cues, 1.5 s for the whole file) |
| `--total-ms` | subtitle end + 250 ms | fixed track length; shorter than the subtitles is an error |
| `--max-parallel` | 4 | the most requests in flight at once; a ceiling the caller sets, not a rate. Pacing is the provider adapter's job |
| `--provider` | required | voice provider, chosen explicitly (`edge` = online Edge service) |
| `--online-consent` | off | affirm the privacy notice for an online provider; without it (or a recorded consent) the run refuses with `privacy_consent_required` and nothing is sent |
| `--state-dir` | none | directory holding `engine-state.json`, where a consent record persists |
| `--keep-clips` | off | keep the per-cue clips (about 4.5 MiB per minute of film, per language); dropped by default |
| `--drop-clips` | deprecated | clips are dropped by default |
| `--allow-script-mismatch` | off | speak text whose script differs from the voice |
| `--mux-mode` | `replace` | or `mix`; the picture is never cut to the dub |

## The nine languages

Development provider is Edge, which has voices for all nine. Each row was
produced by dubbing a two-line file in that language and verifying it; the
number is the measured placement error, not a claim.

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

Regenerate with `python3 -m tts_engine.language_check --out out/languages`
(add `--languages ar,zh-Hans` for a subset). Chinese is requested as `zh-Hans`
and only Simplified voices (zh-CN) cover it; `zh-TW`/`zh-HK` are refused.

## Re-measuring the matrix

`records/matrix-2026-12-26.json` is the record the characters-per-second bound
and the coverage floor were derived from: nine languages with two cues each, plus
the four shipped samples, 48 cues, every one dubbed live and verified. It carries
each cue's character count, speech length, characters per second, coverage and
verdict, so a published number can be checked rather than trusted.

```sh
python3 tools/matrix_run.py --out /tmp/matrix        # the nine languages
python3 tools/matrix_samples.py --out /tmp/samples   # the four samples
```

Both scripts re-run the matrix on whatever tree they sit in and print their
numbers beside the shipped ones. They need `edge-tts` and `numpy` installed
(`requirements.txt`), `ffmpeg` and `ffprobe` on `PATH`, and a network, because
the voices come from Microsoft Edge's live service. With no network they fail at
the first request and say so; what a reader without one has is the shipped
record, which is evidence of what was measured rather than a fresh measurement.

## Running the suite, and proving it can fail

Four things, and they are all consequences of a test that passed for the wrong reason:

- Run from a **fresh extraction of the archive**, not the tree you have just edited.
- Set **`PYTHONDONTWRITEBYTECODE=1`** (and clear any `__pycache__`). Python caches
  bytecode on source size and whole-second mtime, so a mutation and its restore that
  differ by the same number of bytes inside one second can make the next run import
  the previous source and report a mutation as caught.
- **Never trust a count from a tree you have just edited.** A number is only evidence
  when it comes from bytes you can name.
- The **mutation table is `tools/mutation_check.py`**: one mutation per claim, each
  naming the test that must go red, an inert control that must stay green, byte sizes
  recorded for every edit, and every restore verified by sha256. It reports the test's
  own words for each failure, and it declares the entries the platform has to prove
  (a line-ending mutation cannot go red on Linux). Run it with
  `python3 tools/mutation_check.py`; it writes `records/mutation-table.md`.

## Engine contract

`CONTRACT.md` is the shared shape: a manifest (`manifest.json`), a capability
query, one run call, and state under the engine's own key. Every number in the
manifest and the capability answer is a measurement envelope (`value`, `unit`,
`basis` measured or derived, `measured_at`, `sample` or `derived_from`); fields
that do not apply are present and empty (`limits.max_minutes: null`,
`not_applicable: [...]`).

```python
from tts_engine.contract import engine
e = engine(state_path=STATE)      # the app supplies it: argument, ENGINE_STATE_DIR, --state-dir
m = e.manifest()
caps = e.capabilities(live=False) # from the last stored catalogue, no network
res = e.run({"job_id": "j1", "operation": "dub",
             "inputs": {"subtitles": "in.srt"},
             "options": {"languages": [{"tag": "ar", "voice": "ar-EG-SalmaNeural"}]},
             "outputs_dir": "out"}, progress=print)
```

`tts_engine.dispatch` is a reference router: it reads manifests and capability
answers only, picks by coverage and measured cost, and returns the reason list
the app can show next to the choice.

## Layout

```
tts_engine/api.py           the stable boundary: DubRequest, DubResult, dub()
tts_engine/targets.py       language -> voice, and the refusal rules
tts_engine/models.py        Voice, Cue, WordTiming, SynthResult
tts_engine/subtitles.py     SRT/VTT parse and write, encoding fallback, wrapping
tts_engine/audio.py         ffmpeg/ffprobe, PCM, tempo, trim, level, envelope
tts_engine/sync.py          slot fitting: rate, overflow, placement, retiming
tts_engine/dub.py           orchestration, multi-language runs, reports
tts_engine/verify.py        independent measurement of the rendered track
tts_engine/mux.py           dub onto the picture
tts_engine/providers/       base contract, edge (network), tone (test double)
records/                    the language matrix record the bounds came from
tools/                      matrix_run.py and matrix_samples.py, which re-measure it
```

Providers synthesize at natural pace; the synchroniser owns timing. A new voice
source implements `list_voices` and `synthesize` and nothing else changes.

## What a run keeps on disk, and what it drops

A run writes into its own output directory:

| file | what it is | size, measured |
| --- | --- | --- |
| `dub.wav` | the mixed track, 24 kHz mono 16-bit PCM | 2.8 MiB per minute of film |
| `dub.mp3` | the same track, 96 kbps | 1.2 MiB per minute |
| `dub.srt` | the retimed subtitles | kilobytes |
| `dub.words.vtt` | word timings for the retimed speech | kilobytes |
| `report.json`, `report.md` | what was planned, placed and measured | kilobytes |
| `clips/<namespace>/` | one provider clip and one trimmed wav per cue | 4.5 MiB per minute |

Measured on this build's own run of the English sample (9.2 s of audio, 3 cues):
1,357,934 bytes with the clips kept and 630,422 without, which is 8.4 MiB per
minute of film with clips and 3.9 MiB per minute without. A two-hour film is
therefore about 1.0 GiB with clips and 0.46 GiB without. The independent
reviewer's figure of 0.8 GB for a two-hour film falls inside that bracket.

Clips are dropped by default: the run's clip directory, and the `clips/` parent
when no other run is using it, are deleted after the report is written.
`--keep-clips` keeps them, at the size above. Everything `verify` measures
(`dub.wav`, the retimed SRT, the report) stays either way, so a run with
dropped clips still verifies.

The namespace under `clips/` is the first 12 hex digits of a hash of the
subtitle path, the voice, the file prefix, and the cues' start times and text.
A namespace is unique per run, so two runs never share a clip directory, and a
re-run of the same input into the same directory reuses its own namespace
instead of leaving a second copy behind.

Two runs at once are a different matter, and the engine refuses them: a run
takes an exclusive lock on its output directory (`<out>/.lock`) and a second run
on the same directory fails at once with `output_busy`, naming the directory and
the holder, rather than interleaving two sets of files. Two runs into two
different directories run in parallel and produce byte-identical audio for
identical input; the test suite checks exactly that. A lock left behind by a
process that no longer exists is treated as stale after six hours, and one held
by a live process is never broken.

This is not optimised. Clips are PCM wav; a compressed cache or a
delete-on-success policy is a later change, and the sizes above are what it
would have to beat.

## When a cue's audio is not usable

A cue that had text must come back as speech a person could have said. Three
checks run on every clip, and a cue that fails one is `failed`: it is not
`ok`, it is not quietly skipped, its line stays in the retimed subtitles so the
failure is visible, the run's total `failed` count rises, and `verify` reports
the run as not ok.

| check | bound | why |
| --- | --- | --- |
| audible content | under 120 ms above -55 dBFS is nothing | a provider can answer with a file of exactly the right length and no sound in it; trimming cannot see that, because an all-silent clip has no peak to trim against |
| characters per second | above 24, or below 4 for 20 characters or more | 24 is a third above the fastest real delivery measured in this build's 52 live cues (18.0 characters per second, English). A provider that answers a long line with a short clip, as a per-request character cap does, lands at 32 to 36 and is caught |
| spoken coverage | under 75% of the given letters and digits | when the provider reports word boundaries, they say how much of the line it actually spoke. This catches a truncated line whose pace still looks plausible. Punctuation is counted on neither side: it is not spoken, and word boundaries never cover it, so a line written the way dialogue is written ("لا، لا، لا، لا..." and "أنا... مش... عارف...") is not punished for its commas. Recomputed from the 48 recorded live cues, the boundaries cover 100% of the letters; a line cut at 60 of 125 characters covers about 48% |

## Where the voice catalogue is cached

The Edge adapter can cache the voice list so a second start does not pay for a
network call. That cache is state, so it lives where the app put the state:
`<state directory>/cache/edge_voices.json`. With no state directory there is no
file cache at all, and every start fetches the list.

Nothing the engine does writes beside its own code. That matters beyond tidiness:
a wheel in `site-packages`, a container with the code mounted read-only, or an
install under `Program Files` is a read-only package directory, and an engine
that insists on writing a cache there cannot list voices at all. A failed cache
write now costs a re-fetch, never a run.

The consequence, stated because it is a real one: with no state directory and no
network, `python3 -m tts_engine voices` fails instead of answering from a stale
cache. With a state directory, `capabilities(live=False)` answers from the
snapshot the engine recorded there.

## Pacing, retries, and what a provider declares

Retrying and pacing belong to the provider adapter, because only it knows what
its service does when it is pushed. `TTSProvider` carries the knobs and the
engine honours them:

| attribute | default | meaning |
| --- | --- | --- |
| `retry_attempts` | 1 | total attempts for one request |
| `retry_delays` | `(0.0,)` | seconds before attempt 2, 3, ... |
| `requests_per_second` / `min_interval_s` | 0 | the adapter's quota, as a rate or as a gap |
| `rate_limit_backoff_s` | 2.0 | how long the whole run pauses after a refusal |
| `is_rate_limit(exc)` | no | whether a failure was a refusal |
| `retryable(exc)` | `is_rate_limit` | whether a failure is worth another attempt |

A declared rate is enforced on every request, retries included: the engine
spaces request starts by the declared interval, so twenty cues never leave in a
quarter of a second. A refusal trips a cooldown that every request in the run
waits on, and lowers the run's own concurrency, rather than failing the cues
around it. The run says what happened in its warnings ("the provider refused 2
request(s) as rate limiting; the run paused 0.5 s and lowered its own concurrency
from 4 to 1"). `max_parallel` is the caller's ceiling on concurrency; it is not
a rate, and lowering it does not pace anything.

`edge-tts` publishes no quota, so the Edge adapter declares no rate: it declares
three attempts with 0.6, 1.2 and 1.8 second gaps, and recognises a refusal as
one. A paid provider should declare its published quota and let the engine hold
the run to it.

## Not implemented

- Translation. The engine speaks the text it is given, in as many voices as you
  ask for; it never translates.
- ASS/SSA input; SRT and WebVTT only.
- Offline voices. Edge needs internet. `tone` is a test double, not speech.
- Per-character voices inside one language; one voice per language.
- Phoneme-level lip sync; alignment is per cue.
- EBU R128 loudness and ducking curves; per-cue RMS and one fixed gain in `mix`.
- Automatic text shortening when a cue cannot fit at `max_speed`.

## Notes for the commercial build

Edge voices come from Microsoft's service through the `edge-tts` client. That is
fine for testing; shipping it commercially needs a terms check or a licensed
provider (Azure Speech, ElevenLabs) or a local model (Piper, Libra) behind
`TTSProvider`. The engine has no code that assumes Edge.

## Contract rules the app relies on (contract v1.0)

- Every number is an envelope: `basis` (measured, derived or policy), `measured_at`,
  `expires_at`, `measured_version`, `sample` or `derived_from`. A bare number is
  a bug, and `tests/test_contract.py` fails on one.
- Envelopes expire 90 days after measurement or on a version change, whichever
  comes first. The capability answer marks each cost entry `expired` and carries
  `refresh_after` (24 h).
- A cost envelope carries `range {low, high}` beside `value` (the median of the
  same sample set; five ok runs kept, three needed), and `tolerance` is half the
  spread. `cost_state` is `current` or `unknown`; an expired envelope is never
  used as a number, the dispatcher routes on capability and says so.
- An envelope stored before versions were recorded keeps its measurement date,
  gets `measured_version: null` with a reason, and counts as expired. The next
  **ok** run replaces it; a failed run never writes a cost envelope. There is no
  probe: a synthetic short job reads several times high, so it is not a
  measurement.
- A language the catalogue covers but the matrix has not proven runs and warns;
  it is marked `proven: false` in the capability answer.
- A measured number carries `sample_ref`, the artefact behind it, and it must
  resolve: state rows, or an entry in `measurements.json`, which ships with the
  engine and records the date, the evidence and how to reproduce each number.
- `verified` on an output means the file was read back and parsed just now, not
  that a writer said so. `outputs[].readback` carries the sentence from that
  check.
- The engine speaks the text it is given and does not translate; a job whose
  `text_language` no voice covers is refused before dispatch, naming the
  language.
- A field that does not apply is present and empty, with the reason in
  `not_applicable`; a member with no measured cost is named in
  `costs_not_measured` with a reason, never left out of a list.
- `Engine.conformance_checks()` gives the shared conformance test a list of
  named checks it can read.

## Licence

The engine is proprietary, all rights reserved: Copyright (c) 2026 Aasem Emam.
See LICENSE. Third-party components keep their own licences and are listed with
their versions and obligations in THIRD_PARTY.md; the manifest carries the same
answer in `licence` so the app can show it. Two of them matter for a sale:
edge-tts is LGPL-3.0-only (ship its licence, keep it unmodified and replaceable),
and the ffmpeg build found here is GPL-3.0 (ship it in a bundle and its source
obligations come with it). The Edge voice service itself is not licensed for
commercial audio, so a commercial build needs a licensed provider behind the same
interface.
