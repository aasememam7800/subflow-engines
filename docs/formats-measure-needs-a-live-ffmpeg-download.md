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

The same shard that failed this way on one head passed on the next one
(formats-measure (2) on ea81813), which is what an upstream outage looks like
rather than a branch defect.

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
