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
| `ocr-engine/` | OCR engine | not built yet. The folder is a placeholder so it lands in its own place instead of in someone else's | — |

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

## What this does not prove: no current package has a Windows gate result

The `conformance-gate-1.4.5` job unpacks the gate, verifies its archive hash and
prints its version, and then stops: the gate's own selftest fails on Windows at one
case, `c19d-timestamp-drifts-between-calls`, because that fixture makes its drift by
reading a wall clock and CPython 3.11 on Windows ticks about every 15.6 ms, so the two
probes the check compares are byte-identical and the finding it is looking for cannot
fire. The gate is frozen at 1.4.5 until a Windows run reports, so the fix - a fixture
that drifts on purpose - rides the next cut (1.4.6).

The consequence is worth stating plainly rather than leaving in a chat. The gate has
judged on Windows exactly once: **1.4.2**, on 26 Dec, against the three cuts in this
tree at the time, under the **1.3** contract set (the source line said "contract set:
1.3, implemented: 1.3, asked the integration layer"). Its verdict was FAIL with 42
pass, 2 fail, 4 skip and 15 not applicable. TTS and OCR passed every check that
applied to them; both failures were formats (`c04_not_applicable` and
`c06_cost_arithmetic`); and the 1.4-only checks were not applicable because those cuts
declared 1.3. Since then the run step has not executed at all, so **none of the current 1.4
packages has a Windows gate result**, and every gate number quoted for them is a Linux
number. The identity rows this repository does print on Windows (`Print each package's
build identity as the gate computes it`) come from the gate's own arithmetic imported
into the job, not from the gate's run step, which is why that step exists and why it
runs with `if: always()`.

And a third fact, which is the counter-argument to the two above: the 1.4 gate has now
judged exactly one package, and it found two defects in it that three separate reviews
had passed - `c19_live_volatile`, where the engine answers `live: true` with the network
blocked, and `c20_free_text`, twelve sentences in fields the 1.4 closed list does not
cover. That is the case for running it on the other two packages rather than a case
against the gate.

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

## Adding the OCR engine

Drop it in `ocr-engine/` with its own tests, add a `required, offline` job to
`.github/workflows/windows.yml` shaped like the two that are there, and add its
row to the report job. Nothing waits for it: the two engines that exist are
tested on their own.

## Where the pieces came from

- `formats-engine/` — `formats-engine-1.0.0.tar.gz`, 26 Dec 2026.
- `tts-engine/` — `tts_engine_2026-12-26.zip`, 26 Dec 2026.

Both were delivered as standalone pieces with their own tests. The files in
this repository are those pieces as delivered, with no changes to their code.
