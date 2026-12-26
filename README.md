# subflow-engines

The standalone engines the app needs, kept together so they can be tested on
**real Windows** instead of on a Linux machine that happens to have
Python.

Nothing here is imported by the app and nothing here is part of its build.
Each engine is its own piece: its own folder, its own tests, its
own job. This repository is where they are tested, not where they are shipped.

Nothing here is secret: it holds no keys, no credentials and no build output.

## The pieces

| folder | piece | what it does | its own tests |
| --- | --- | --- | --- |
| `formats-engine/` | formats engine 1.3.2 | measures the FFmpeg build it is pointed at: can this build read this file, can it write this container (proved by a real write-and-read-back), what command converts one to the other | 135 `unittest` tests, many of them against real media made with the local FFmpeg |
| `tts-engine/` | TTS engine | subtitle file to a spoken track whose speech lands on the cue timings, retimed subtitles, word-level VTT, and a verifier that re-reads the rendered audio | 36 offline `pytest` tests; 3 live tests behind a switch |
| `ocr-engine/` | OCR engine 1.0.0 | reads text out of images: the engine, its tessdata, and the audit that proves the shipped table on a real build. Its tree here is the development copy; the checks are given the shipped archive | 170 `unittest` tests |

Each folder carries its own README, and those are the real documentation: what
the piece does, what it refuses to do, and what it has not implemented.

## CI: what runs where

`.github/workflows/windows.yml` runs on `windows-latest` only. The job names say
which kind each one is:

| job | kind | what it proves |
| --- | --- | --- |
| `formats-engine (required, offline)` | required | the engine's own suite, then a full catalog of the runner's FFmpeg, a round trip through every container that build offers, the report, and a read of a file sitting in a path with a space and Arabic characters |
| `tts-engine (required, offline)` | required | the offline suite (the live file skips itself and the log says so), then the end-to-end dub run again with the engine's own folder copied under a path with a space and Arabic characters |
| `tts-live (optional, network)` | optional | the three live tests that call Microsoft's Edge voice service. Never runs on a push or a pull request; runs only when the workflow is dispatched with `run_live_tts`; `continue-on-error`, so it cannot turn this workflow red |
| `report (required, offline)` | required | per-engine pass/fail in the run summary, and it fails the run if a required engine job failed |

Why it is built this way:

- **Windows is the only place these are tested.** The failures that matter for
  these pieces are Windows failures: path separators, non-ASCII paths, the
  console and default file encoding (the subtitles are Arabic), subprocess
  quoting, which FFmpeg build is on `PATH`, and the asyncio loop policy.
- **No piece needs a display or a sound device.** Both engines render to files
  through FFmpeg; neither opens a window nor plays audio. The environment step
  records the runner's screen and sound-device state anyway. The day a piece
  does need a real display, it gets a job shaped like the app's
  `windows-qt-tests.yml`: the real `windows` platform plugin rather than
  offscreen, with the platform and the screen count asserted before the tests.
- **FFmpeg is not on the runner image**, so it is downloaded and its SHA-256
  checked before anything uses it. Two pinned sources are tried in order,
  because the primary host answers 503 under load and a red job caused by a
  third-party site is not a fact about these engines. The two sources are
  different distributions of FFmpeg 9.1, so nothing may depend on one
  distribution's configuration.
- **The network job is separate and named as such.** The live TTS tests reach
  Microsoft's voice endpoint. That is the only thing here that can fail for a
  reason that is not in this repository, so it gets its own job, it is skipped
  by default, and its result never decides this workflow's.

## What the gate says on Windows

Gate **1.4.6**, run [51993016239](https://github.com/aasememam7800/subflow-engines/actions/runs/51993016239),
commit `ddf855b`, contract set **1.4, 1.3**, implemented **1.4**, over the three
**shipped archives** in `packages/` extracted fresh by the job - not the trees in this
repository. Its own source line says the layer was **not** consulted, so nothing here is
the layer having agreed to the contract set.

```
verdict: FAIL   pass 56  fail 1  skip 3  absent 0  not applicable 3
```

| engine | build | verdict | what is not green |
| --- | --- | --- | --- |
| formats-engine | `1.3.2+8293e07ada59` (r46) | PASS | `c12_sample_provenance` and `c17_output_file_kind` skip; `c11_routing` not applicable |
| tts | `0.4.0+c14acfd5e2e9` (r34) | **FAIL** | `c19_live_volatile`: "field=capabilities(live=True) with no network: expected a refusal with a named code, or live=false; found OSError: network disabled by the conformance gate" |
| ocr | `1.0.0+92bad1e6c018` (r37) | PASS | `c17_output_file_kind` skips; `c11_routing` not applicable |

So the engine that answers `live: true` with the network blocked and then raises a bare
`OSError` is TTS, and that is the one finding over shipped bytes. `c21_build_identity`
passes on the shipped packages and always would have; **the finding was the subject.**
The `c21` lines this repository produced before it stored the archives were the harness
judging a development tree.

The conformance job is red because that verdict is FAIL, and that is the
required/optional split doing its job: a red verdict over one engine's one check fails
the run. A red job whose reason is a named finding is a working gate, not a broken one.

What this does **not** establish:

- It is **one run on one build**. The runner's FFmpeg is `9.1-essentials_build` from
  gyan.dev, which is not the build the shipped tables were measured on, so the cost rows
  the engines publish here are another machine's numbers.
- The gate's **own self-test** passed on this run - "result: every check was seen to
  fail on its own variant", `c19d-timestamp-drifts-between-calls` included ("2 findings,
  the named one present") - but the same case was **red** two runs earlier on the same
  gate. It reads a wall clock, and CPython 3.11 on Windows ticks about every 15.6 ms, so
  it is timing-dependent: it passes when the clock happens to tick and fails when it
  does not. A self-test case that is a coin flip is a finding about the gate, not a
  green about the platform, and it is not fixed by having passed here.
- The **`conformance-gate-1.4.5` job** was still pointing the gate at the folders in
  this repository rather than at `packages/`, so its `c21_build_identity` finding on OCR
  was `corpus/arabic_0_*.png` - the development tree again, in the one place the fix had
  not reached. It now extracts the same shipped artefacts. Until that job runs with
  them, its verdict (54 pass, 3 fail) is a verdict about trees and cannot be compared
  with the 56/1 above.
- TTS r34 is a **refused cut** and OCR r37 has **no mutation-table run**. A green gate
  over those bytes is consistency, not a signature; `packages/EXPECTED.json` says so on
  every run.

## Running a piece on your own Windows machine

Formats engine:

```
cd formats-engine
python -m unittest discover -s tests -v
python -m formats_engine.cli catalog
python -m formats_engine.cli probe "C:\some folder\clip.mkv"
```

TTS engine:

```
cd tts-engine
python -m pip install -r requirements.txt
python -m pytest tests -q
python -m tts_engine voices --lang ar
python -m tts_engine dub --srt samples/ar_demo.srt --voice ar-EG-SalmaNeural --out out\demo --verify
```

Both need `ffmpeg` and `ffprobe` on `PATH` (or `--ffmpeg` / `--ffprobe`, or
`FORMATS_ENGINE_FFMPEG` / `TTS_FFMPEG`).

The live TTS tests are opt-in on purpose:

```
set RUN_LIVE_TTS=1
python -m pytest tests\test_edge_live.py -q
```

## What the first Windows run found

Run [51889453912](https://github.com/aasememam7800/subflow-engines/actions/runs/51889453912), 26 Dec 2026, on `windows-latest` (Windows Server 2025, image `win25-vs2026`):

- Both required engines pass. formats-engine: 39 tests in 38.35 s, none skipped. tts-engine: 36 passed and 3 skipped, the skips named in the log as the live voice file. The end-to-end dub suite: 14 passed with the engine's folder copied under a path with a space and Arabic characters.
- The runner has one screen (1024x768) and no sound device. Neither engine needs either: both render to files through FFmpeg.
- The console code pages are 65001 and stdout is utf-8 only because the workflow sets `PYTHONUTF8` and `PYTHONIOENCODING`. On Windows' default ANSI code page the Arabic log output raises, so a step prints Arabic and asserts the encoding.
- The event loop is `WindowsProactorEventLoopPolicy`, and the async synthesis path runs on it unchanged.
- The runner's FFmpeg 9.1 essentials build measures 369 demuxers, 187 muxers, 208 write extensions, 229 audio decoders, 86 audio encoders and 11 subtitle encoders. Audit shard 0/8: 33 attempts, 21 verified, 7 excluded, 5 failed. The "Name every container that did not verify" step prints each one with its reason; the artifact keeps the rows.

## Adding an engine

Drop it in its own folder with its own tests, add a `required, offline` job to
`.github/workflows/windows.yml` shaped like the ones that are there, put its
shipped archive in `packages/` with a row in `packages/EXPECTED.json`, and add it
to the extraction list in the conformance and engine-link jobs and to the report
job's table. A job that is added to the workflow but not to that table is a job
whose red the summary will not name.

## Where the pieces came from

- `formats-engine/` — `formats-engine-1.0.0.tar.gz`, 26 Dec 2026.
- `tts-engine/` — `tts_engine_2026-12-26.zip`, 26 Dec 2026.

Both were delivered as standalone pieces with their own tests. The files in
this repository are those pieces as delivered, with no changes to their code.
