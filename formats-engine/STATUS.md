# State of this package

Written for whoever opens the archive next. It describes what is measured,
what is deliberately not published, and how each fix is proven. It is not a
release note and it is not a claim of sign-off.

## What this build does

Converts media between the containers and codecs the local FFmpeg build can
actually do, and publishes a cost only for the conversions it has measured on
that build. It runs on the user's own ffmpeg: no binary is bundled.

## Coverage, measured on this build (ffmpeg 8.1.3-instinct, identity
## 424aaf08a1a1fbff)

| intent | advertised | converted through run() | failed |
| --- | --- | --- | --- |
| audio | 66 | 66 | 0 |
| video with audio | 47 | 47 | 0 |
| subtitle | 13 | 13 | 0 |

Reproduce with `python3 tools/coverage-gap.py .` and
`python3 tools/advertised-capabilities.py .`; both exit non-zero on a failure.

## Rows deliberately not published, and why

| row | reason |
| --- | --- |
| cpk / audio | this build refuses to write an audio stream into film_cpk: three codecs tried, each exits 234 with "Nothing was written into output file" |
| roq / audio | the container's duration field is not the duration of its audio (an intact 10 s file reports 5.05 s), so a truncated file cannot be told from a complete one by either the tail or the decode |
| swf / audio | the same: intact 10 s reports 10.61 s, a 60% cut reports 6.36 s and still decodes 94.8% of its own header |

A general completeness check (full decode against an expected duration or frame
count taken from the source) would settle roq and swf, and it is not built: it
is only available at conversion time, it carries its own failure modes in
filters that change duration and in stream copy, and it is its own piece of
work rather than a patch to this one.

## How each fix is proven

`python3 tools/mutation_check.py .` breaks every fix on purpose, runs the test
that should catch it, restores the file byte for byte, and prints the file size
before and after each edit. It clears `__pycache__` between runs, because a
size-preserving mutation can otherwise import a stale `.pyc` and report a false
green; the one size-preserving mutation in the set is flagged in its output.

## The launch behaviour

A table whose identity matches the build in front of it is used as it is, live,
with no measurement. On a build the table was not measured against, nothing is
measured at load: the engine comes up not live, publishes no costs, and answers
`Engine.verified_here(format, intent)` without measuring. The first job that
asks for a format measures that one row, writes it through the atomic path, and
reports the cost in `metrics.measurement_seconds`.

## What a pass costs

One measurement pass on this build is 348 attempts and 57.0 s. On the Windows
runner's gyan 9.1 it is 358 attempts and 186.0 s. `run_all.sh` runs three
passes and merges them, so a full run is three of those figures.
