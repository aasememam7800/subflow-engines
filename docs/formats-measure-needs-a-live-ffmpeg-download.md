# formats-measure depends on a live third-party download

A required check should not be able to go red for a reason nobody on this
project controls. On 30 December 2026 it did, three times in an hour, on two
different pull-request heads.

## What happened

The measure shards put a pinned FFmpeg on PATH before they run. When both
sources fail to answer, the step refuses rather than testing an unverified
binary:

    download-failed from gyan.dev 9.1 essentials: Response status code does not indicate success: 503 (Service Unavailable).
    download-failed from FFmpeg-Builds 9.1 gpl: Response status code does not indicate success: 404 (Not Found).
    ffmpeg sources: gyan.dev 9.1 essentials=download-failed FFmpeg-Builds 9.1 gpl=download-failed
    | no ffmpeg source could be downloaded and verified; refusing to run the tests without a known binary

## The evidence

| head | branch | job | shard | when (UTC) |
| --- | --- | --- | --- | --- |
| 69b0187 | fix/ocr-merge-readiness | 163365879059 | formats-measure (2) | 2026-12-30T15:23:31Z |
| 5b8e5a5 | fix/tts-explicit-provider | 163369284119 | formats-measure (1) | 2026-12-30T15:31:17Z |
| 5b8e5a5 | fix/tts-explicit-provider | 163369284213 | formats-measure (6) | 2026-12-30T15:31:34Z |
| 81fc2e6 | fix/ocr-merge-readiness | 163373245010 | formats-measure (0) | 2026-12-30T15:34:5xZ |
| 81fc2e6 | fix/ocr-merge-readiness | 163373245181 | formats-measure (1) | 2026-12-30T15:34:5xZ |
| 81fc2e6 | fix/ocr-merge-readiness | 163373245559 | formats-measure (5) | 2026-12-30T15:34:5xZ |
| 81fc2e6 | fix/ocr-merge-readiness | 163373245110 | formats-measure (6) | 2026-12-30T15:34:5xZ |
| 81fc2e6 | fix/ocr-merge-readiness | 163373244939 | ocr-engine | 2026-12-30T15:34:57Z |
| 8ecc996 | fix/tts-explicit-provider | 163440468168 | conformance-gate-1.4.9 | 2026-12-30T17:23:43Z |
| 8ecc996 | fix/tts-explicit-provider | 163440468448 | formats-suite | 2026-12-30T17:23:21Z |
| 8ecc996 | fix/tts-explicit-provider | 163443464362 | report (cascade) | 2026-12-30T17:28:16Z |

The same shard that failed this way on one head passed on the next one
(formats-measure (2) on ea81813), which is what an upstream outage looks like
rather than a branch defect.

## It is not confined to a shard either

On head 8ecc996 the same two hosts took the gate job and the whole formats
suite, not a measurement shard. The gate (job 163440468168) failed its own
"Put a pinned FFmpeg on PATH" step at 17:23:43Z with the same pair of answers,
then reported "FAILED: Run gate 1.4.9 against the engines in this repository
ran and failed, which is a result rather than a gap". The suite (job
163440468448) died in its first minute at 17:23:21Z, and `report` (job
163443464362) followed at 17:28:16Z with "required jobs did not succeed:
formats-suite=failure conformance-gate-1.4.9=failure".

So the blast radius is not one shard of one job: it is every job that wants a
verified binary, which on this workflow is the gate, the suite, the measure
shards and the ocr engine. All three contexts came back green on the re-run of
the same head, which is the same comes-and-goes behaviour as above.

## The dependency is not confined to formats-measure

The ocr-engine job downloads the same FFmpeg as its fourth step, so the same
outage reaches it. On head 81fc2e6 (job 163373244939) that step failed, and the
steps after it were skipped: installing tesseract, installing the test
dependency, and the tesseract discovery probe. The job then failed with

    import: FAILED to import the package: ModuleNotFoundError: No module named 'numpy'

which reads like a packaging defect and is not one: numpy is in the engine's
requirements, and the step that installs them never ran because it sits
downstream of the FFmpeg step. The same job on main (163316104834) installs the
same requirements from the same file and is green.

So one third-party outage can turn several required contexts red at once, and
the errors it leaves behind name the wrong thing.

## Why this is a finding and not a flake

Refusing to run against an unverified binary is the right behaviour: the
alternative is a measurement of a binary nobody can name. The defect is the
dependency. `formats-measure` is a required context, so its availability is
tied to two third-party hosts answering at that moment, and a merge can be
blocked by an outage on either.

## What is not recorded here

No fix is proposed and nothing was pinned to a mirror. The options - a
committed binary, an action cache, or an internal mirror - each change what
the measurement means or who controls it, and that decision is not this
document's.
