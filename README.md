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

Four verdicts in one evening were about what the gate was handed rather than about what
the code does: OCR's `c21_build_identity` under both gates, the layer's build-identity
check, and the 1.4.5 job's whole 54/3 verdict. Every one of them was found by changing
one thing - the subject - and every one of them had been read as a finding about an
engine. The 1.4.5 gate on the shipped archives is 55 pass / 2 fail: TTS's `c19` and formats'
`c06`. **`c06` is the same finding as `c21`**: 1.4.5 has no `declared_absent()` and its
`_judge_cost_row()` takes no capability argument, so it cannot see a row that declares
itself unmeasured, and for a foreign table `costs[].cost` is `None` **by contract** with
`cost_state: not_measured_here`. 1.4.6 added the exemption (its docstring: "a declared
absence is not a measurement") and passes the same field on the same bytes. So the answer
is that **1.4.6 is the gate to trust and 1.4.5 is frozen**; neither is changed here.
The reason the older check was written that way is itself a package defect, and it is on
the builder's list: `CONTRACT.md` never describes `not_measured_here` at all - the shape
is in the code, in `STATUS.md` and in the gate's docstring, so a reader of the contract
alone would write exactly the 1.4.5 check.

The conformance job is red because that verdict is FAIL, and that is the
required/optional split doing its job: a red verdict over one engine's one check fails
the run. A red job whose reason is a named finding is a working gate, not a broken one.

What this does **not** establish:

- It is **one run on one build**. The runner's FFmpeg is `9.1-essentials_build` from
  gyan.dev, which is not the build the shipped tables were measured on, so the cost rows
  the engines publish here are another machine's numbers.
- **`c19d-timestamp-drifts-between-calls` is unreliable on the frozen 1.4.5 cut and fixed
  on 1.4.6.** The 1.4.5 selftest has now been seen red, green and red across three runs on
  this platform with nothing changed - it reads a wall clock, CPython 3.11 on Windows
  ticks about every 15.6 ms, so its two probes are sometimes identical and sometimes not.
  The 1.4.6 selftest has been green in every run where it got that far, because its
  fixture drifts on purpose. So the flakiness belongs to the cut that is frozen, not to
  the platform: read neither of the 1.4.5 case's verdicts as information. That job's run
  step now executes with `if: always()`, so a coin flip in the selftest can no longer
  decide whether the gate is ever given an engine - the job still goes red on the
  selftest, which is the required/optional split working.
- The **`conformance-gate-1.4.5` job** was still pointing the gate at the folders in
  this repository rather than at `packages/`, so its `c21_build_identity` finding on OCR
  was `corpus/arabic_0_*.png` - the development tree again, in the one place the fix had
  not reached. It now extracts the same shipped artefacts. Until that job runs with
  them, its verdict (54 pass, 3 fail) is a verdict about trees and cannot be compared
  with the 56/1 above.
- TTS r34 is a **refused cut** and OCR r37 has **no mutation-table run**. A green gate
  over those bytes is consistency, not a signature; `packages/EXPECTED.json` says so on
  every run.

## What is actually known, as of 26 December 2026

Every line is a measurement on this repository's Windows runner, with the run that made it.
Nothing here is inferred from a green elsewhere.

**The repeats are same-day repeats.** The five and six identical gate verdicts were all made
on 2026-12-26 UTC, and for two of the three engines the day is written into the document the
gate regenerates: regenerating the tts manifest one day later moves 187 leaves (`measured_at`
2026-12-26 to 2026-12-27, `expires_at` 2027-03-26 to 2027-03-27), the ocr manifest moves 11
(`expires_at` only), and the formats manifest moves none, because it carries no date the check
compares. So a repeat on another day is a different comparison for tts and ocr, not a repeat
of the same one; and because `expires_at` is computed from the build day, rebuilding without
a new measurement moves the 90-day expiry forward.

**The two reds that gate 1.4.7 produced are both cleared by signed cuts, and the subject
now holds those cuts: tts r45 and ocr r38.** What follows is the record of what they were
and why, because the next cut can reintroduce either.

- The tts subject (r34) fails `c22_measurement_dates` from 00:00 UTC on 2026-12-27, on one
  envelope: `capabilities.costs[0].samples` carries `measured_at` equal to the day the
  capability answer is built, while the artefact it cites records 2026-12-26. The document
  claims a measurement it did not take, and the claim becomes false when the run date
  moves. Nothing in the gate changed. The remedy is a re-cut whose dates are derived from
  the artefacts, which is what r39 does: 1.4.7 on r39 is 21 pass, 0 fail, and c22 is clean
  on all 101 measured envelopes.
- The ocr red that was on this list - r37 failing `c05_manifest_from_code` on 11
  `expires_at` leaves, because its capability expiries were computed from the run date -
  is CLEARED and off the board: the subject is now ocr r38, whose expiries are anchored to
  the newest `recorded_at`, and 1.4.7 on it passes c05 with no date-leaf note on a machine
  a day past its measurement day, which is the only machine that could show it.
- The tts reds are CLEARED by r45, which is now the subject: c22 passes on its 101
  measured envelopes, and c19's blocked leg is fixed - r34 let the gate's own
  `OSError: network disabled by the conformance gate` escape out of
  `capabilities(live=True)` where the contract requires a record, and r45 catches it and
  answers a degraded record with `live: false`.
- The formats suite's two Windows failures are NOT cleared by any cut and are not in the
  shipped bytes: they are the repository's dev tree, which still asserts the all-or-nothing
  foreign-table rule that r48 replaced with the row-level one. See below.

| what | result | build / subject | run |
| --- | --- | --- | --- |
| gate 1.4.6 over the three shipped archives | **56 pass, 1 fail, 3 skip, 3 n/a** - formats PASS, ocr PASS, tts FAIL `c19_live_volatile` | formats `1.3.2+8293e07ada59`, tts `0.4.0+c14acfd5e2e9`, ocr `1.0.0+92bad1e6c018` | [51993016239](https://github.com/aasememam7800/subflow-engines/actions/runs/51993016239), reproduced in [51998776815](https://github.com/aasememam7800/subflow-engines/actions/runs/51998776815) and [52004055706](https://github.com/aasememam7800/subflow-engines/actions/runs/52004055706) |
| gate 1.4.5 over the same archives | 55 pass, 2 fail, 3 skip, 3 n/a - tts `c19`, formats `c06` (a check written before the `not_measured_here` shape existed) | same three | [52002089274](https://github.com/aasememam7800/subflow-engines/actions/runs/52002089274), reproduced in [52004055706](https://github.com/aasememam7800/subflow-engines/actions/runs/52004055706) |
| formats engine's own suite | **222 ran, 2 failed, 2 skipped** - same two failures and same two skips by name on every run | `1.3.2+8293e07ada59` (r46) | [51984630469](https://github.com/aasememam7800/subflow-engines/actions/runs/51984630469), [51993016239](https://github.com/aasememam7800/subflow-engines/actions/runs/51993016239) |
| the layer against the three packages | 1 failed, 243 passed, 4 skipped - the corpus dev-tree red is gone | formats/tts/ocr shipped archives | [51991042641](https://github.com/aasememam7800/subflow-engines/actions/runs/51991042641), [51998776815](https://github.com/aasememam7800/subflow-engines/actions/runs/51998776815) |
| the run summary | names every required job and every failure | - | [51993016239](https://github.com/aasememam7800/subflow-engines/actions/runs/51993016239) |
| gate 1.4.6 self-test | green in every run that reached it | 1.4.6 | 51993016239, 51998776815 |
| gate 1.4.5 self-test | **unreliable**: red, green, red, green, red across runs - its `c19d` case reads a wall clock. Now labelled: the step prints `selftest verdict: FLAKED` and a `##[warning]` naming the case, and the gate still runs | 1.4.5, frozen | 51984630469, 51993016239, 51998776815, 52002089274, 52004055706, [52007384782](https://github.com/aasememam7800/subflow-engines/actions/runs/52007384782) |
| the self-test labeller's own tests | **ran on the runner**: "Ran 7 tests in 0.000s / OK" on two runs | labeller at 90bc382 | [52007384782](https://github.com/aasememam7800/subflow-engines/actions/runs/52007384782), [52009274426](https://github.com/aasememam7800/subflow-engines/actions/runs/52009274426) |
| the labeller's four labels, on the runner | **PASSED seen twice, FLAKED seen twice, FAILED never, UNREADABLE never.** The two that can only be reached by a red on a case other than the clock one, or by unreadable output, have not been seen; their evidence is the synthetic-outcome tests and the real red table of 52002089274 | labeller at 911842b | 52004055706 and 52012711047 (PASSED), 52007384782 and 52009274426 (FLAKED) |
| the tts engine's state store on Windows | **a flake, observed once**: `test_two_processes_cannot_lose_one_anothers_state_update` failed with "22 of 50 updates were lost" because `os.replace` raised `PermissionError [WinError 5]` inside a worker thread; the same suite was 298 passed / 0 failed on the run before and the run after | tts `0.4.0+c14acfd5e2e9` (r34) | failed in [52010954798](https://github.com/aasememam7800/subflow-engines/actions/runs/52010954798), passed in [52012711047](https://github.com/aasememam7800/subflow-engines/actions/runs/52012711047) |

Not this repository's to fix, and named so nobody waits for them here: the TTS engine's
`c19_live_volatile` finding, the `c19d` case in the frozen 1.4.5 cut, and the missing
`not_measured_here` description in the formats contract document.

Two limits stated rather than implied. The self-test labeller is **proven to say the right
thing about a red** (its tests drive it with synthetic outcomes, and it was broken against
the real red table of run 52002089274 before it worked); it is **not proven that the
runner goes red**, which is a different claim. And the labeller parses a **printed table**,
detecting the `yes`/`NO` column by its padding because the column is right-aligned and
arrives glued to the field before it ("c19_live_volatileyes", "the finding that firedNO").
That works and it is tested against real output, but it is a check that reads layout. The
named follow-up, not done here: if the self-test can emit one JSON record per case - id, ok,
finding - the labeller becomes a field read and the whole class of "the column moved"
disappears, along with the padding rule and the glued-token fixtures. Worth weighing before
anyone changes that table's formatting.

Two follow-ups from the same hour, both about the same class of mistake:

- **Put `working-directory` on every step, including the ones that want the repository
  root.** A step that sets none inherits an ambient default nobody wrote down, which is how
  `../.github/scripts` was correct in one step and wrong in the next. Done for the four steps
  that invoke a script by a repository-relative path, which is the class that bit; the rest
  still inherit the default and are the remaining work.
- **The labeller was two steps in two directories** - one unpacked the gate and changed into
  it, another stayed at the root, and the same relative idea had to be right in both. The
  label call now uses `$env:GITHUB_WORKSPACE`, which makes it one absolute path; the
  follow-up is to move it into the step that already has the gate unpacked, so there is one
  process and one directory and the class of error goes away instead of being documented.

## Rules this workflow follows

Written down because each one was learned by getting it wrong first, and the next
person to add a step will not think of any of them.

- **The subject is the shipped artefact, not the tree.** The gate and the layer judge
  `packages/<engine>` - the archive a user would get - extracted into a fresh directory
  by the job. The tree in this repository is a development copy: for OCR it is the only
  copy that has tests at all, which is exactly why a check handed the tree answers a
  question about a subject nobody ships. A subject whose manifest does not cover what is
  at its root is a dev tree, and the step says so by name ("no verdict was produced")
  instead of letting the checks produce findings about it. The refusal is a row.
  **The finding was the subject, not the layer:** the layer's build-identity check went
  from red to green on the same code when it was handed the shipped OCR package instead
  of the dev tree, and every `c21_build_identity` line in this repository's history was
  the harness asking about the wrong tree.
- **The archive hash is the identity, and a stale subject is a red row.**
  `packages/EXPECTED.json` records each engine's archive, its sha256, its build string
  and the status of that cut. The extraction steps compare the digest, then the
  package's own manifest build string, and print both beside the cut's status. It
  proves the subject is the one this repository says it is, not that the cut is good;
  that stays with the builder's signature.
- **A path relative to a working directory is checked against that directory in the same
  commit.** A step with `working-directory: conformance` that says
  `sys.path.insert(0, 'engine-link')` is looking for `conformance/engine-link`. That cost
  a run: "ModuleNotFoundError: No module named 'engine_link'" from a step that was
  correct on the machine it was written on and wrong on the runner, where the working
  directory is the only thing that differs.
- **A value defined in one step does not exist in the next.** Steps are separate
  processes, so a version set or a path is re-read where it is used, and an empty value
  fails with its own sentence ("no contract set reached this step") rather than being
  passed to a tool that answers with its argument parser.
- **A check may not decide whether another check gets to look.** The gate 1.4.5 job ran its
  selftest first, and the run step only ran if the selftest passed - so a flaky case in the
  selftest made the gate's verdict on three engines *absent* rather than failed, and absent
  is the one outcome nobody reads as a failure. Both steps now run with `if: always()`; the
  job still goes red on the selftest, so nothing is excused. When a measurement sits behind
  another check's verdict, the measurement has a way to never happen.
- **A check that reads the clock is a coin flip, and a coin flip is worse than a red.**
  Two cases here were built on elapsed time: the gate's `c19d-timestamp-drifts-between-calls`,
  which compares two probes and passes only when the platform's clock happens to tick
  between them, and an OCR cancellation test whose 15 s bound sat above the 11.4 s
  uncancelled read, so it could not tell a cancelled run from a slow one. Inject the
  clock and advance it, or assert the engine's own stop detail instead of a duration.
  A case that has to be re-run until it goes green teaches everyone to re-run until
  green, which is the habit that lets a real red through. And the same applies to the
  code that JUDGES such a case: deciding whether a red self-test is a flake or a finding
  is a pure function in `.github/scripts/selftest_label.py`, driven with synthetic
  outcomes by its own tests on every run, because a branch that is only reachable when
  the runner misbehaves is a branch that is never tested on a good day.
- **A section replacement must name the headings it removes and confirm each one
  survives.** Replacing a range of a document by index is a deletion with a diff that
  reads like an edit: rewriting the CI section took the slice from one heading to the
  next, the rules section sat between them, and it went - silently, past review, because
  the diff looked like a section rewrite. The invariant is the same as the report job's:
  enumerate what must still be present and fail if it is not.
- **An instrument that reports on the thing is not itself checked by anything.** The
  hand-written step list exists so that a step which vanishes is reported, and it had
  silently fallen behind the workflow: five steps existed and were listed nowhere, so if
  any of them had disappeared nothing would have said so and the list would have been
  green. Both directions are checked now - the run-time assert compares the list against
  what RAN, and `check_expected_steps.py` compares it against what the workflow DEFINES -
  and the second one has a floor (eight known jobs, at least one step each, at least
  seventy steps) because a parser that cannot see the file would otherwise report that
  nothing is missing, which is failing open in the one direction that matters.
- **A green that does not name its build is not a result.** Every Windows number here is
  quoted with the commit and the build it came from, and every row of the run summary
  names the engine it is about.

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

## Rebuilding the gate archive, and why `--out` is part of the procedure

The archive in `conformance/gate-archive/` is a function of the tree **and** of the directory
it is written into, so both are part of the reproduction and neither is a preference:

    python3 .github/scripts/build_gate_archive.py --root conformance --out conformance/gate-archive

`--out` is not a scratch destination. `GATE-ARCHIVE.txt` travels inside the archive and lists
the cut before it and every archive under `<out>/refused/`, so a build pointed somewhere else
produces a different file with nothing wrong in the tree: on 2026-12-28, `--out` on an empty
directory gave `0f43f2c7`, 283,677 bytes and a different tree digest. A reproduction that does
not name `--out conformance/gate-archive` is not a reproduction of this archive.

What the 1.4.18 cut must reproduce:

    sha256  149eea5f074a5986e33868fca95983b5e1d256e095f5404fda843a607307a5b0
    size    284,178 bytes
    files   58
    entries 65
    tree    1abb3ae4530bbcd2d19496f1f553c9698cbfbdab09d7fa46cb60cd8a20200a2d

and the check that answers "is this tree that cut" is the one that compares members:

    python3 .github/scripts/build_gate_archive.py --root conformance \
        --verify-against-tree \
        conformance/gate-archive/conformance-gate-1.4.18.tar-149eea5f-1abb3ae4.gz

`--check` is not that check: it rebuilds the archive from the archive's own members, so it
passes for an archive that has nothing to do with this tree.

`--regenerate-records` is not part of reproducing this archive. It re-runs the self-test and
the gate and writes `selftest.txt`, `selftest.json`, `report.json` and `report.md` from that
run, and those four records carry the run's clock - `generated_at`, and one timestamp per
embedded case report - and the random name of the fixture directory the self-test created.
Measured on 2026-12-28: regenerating them from the same tree gave a different archive,
283,491 bytes and tree `e959d131`, with every member identical except those four records and
one blank line in `GATE-ARCHIVE.txt`. The signed archive carries the records of the run that
produced it, which is why the tree that reproduces it carries those records rather than new
ones.
