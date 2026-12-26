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

## What the pack-time check proves, and what it does not

`pack.sh` runs `tools/pack_check.py` before it writes the tar, and refuses to
pack on any difference. It regenerates `manifest.json` and `data/capability.json`
and compares them with the committed files, so the archive cannot ship a
manifest describing different code.

The audit table is the weaker half, and the clean line it prints must not be
read as more than it says: it proves the table was measured on this build, and
that each verified row records the revision of the measuring code that produced
it, not that the table is the one this code would produce today. Producing it
again costs a whole measurement pass. A row measured by a different revision of
the measuring code refuses the pack; a row carrying no revision at all is named
in a note rather than refused, because rows measured before rows were stamped
cannot honestly be stamped after the fact.

## The launch behaviour

A table whose identity matches the build in front of it is used as it is, live,
with no measurement. On a build the table was not measured against, nothing is
measured at load: the engine comes up not live, publishes no costs, and answers
`Engine.verified_here(format, intent)` without measuring. The first job that
asks for a format measures that one row, writes it through the atomic path, and
reports the cost in `metrics.measurement_seconds`.

## What a pass costs

One measurement pass on this build is 348 rows (1,620 attempts, an attempt
being one encoder tried for a row) and 55.2 s. On the Windows runner's gyan 9.1
a pass is 358 rows and 186.0 s. `run_all.sh` runs three passes and merges them,
so a full run is three of those figures.

The shipped table is a merged record, not one pass: 463 rows and 1,735
attempts, against the 348 rows a pass of this build produces. The extra rows
are failed rows from an earlier generation that no pass of this build produces
any more. Nothing is published from them; a row is published only when it is
verified.

## Cut notes: what changed in the table, and what the fields mean

Written for the reviewer reading a changed table. Two of these are questions
anyone asks about a table that changed shape, and the rest is the record of two
defects of one shape found in this package.

### Two fields that reported their own bookkeeping as a fact

`capabilities.operations[].available` was `bool(verified rows)`: it promised
whether the build can do the operation and measured whether anything had been
measured doing it. A build that converts perfectly well with an empty table
said "cannot convert". It is now computed from the build (some muxer has an
encoder for some intent), and every operation carries a `reason`: null when
available, a sentence when not, with the null explained in `not_applicable`.

The same shape was in the pass figures: the docs and `cli audit` called 348 the
number of attempts, when a pass makes 1,620 attempts and produces 348 rows.
Nobody's behaviour depended on it, which is why it survived. Both are worth
looking for in fields nobody has examined yet.

### What available True means at run time, measured rather than asserted

On a build whose table is foreign (no published costs, `convert` available
true), a conversion job returns: status `ok`, no errors,
`metrics.measurement_seconds` 0.192394, routing eligible on the row it had just
measured, and the warning "the target was not in the advertised set, so its row
was measured before this job ran". An unmeasured target is answered by measuring
that row and reporting what it cost, never by a made-up number and never by a
refusal that hides a capability the build has. If the measurement fails, the job
refuses with its named error and the row stays unpublished.

### Why this is 1.3 and not 1.4

`reason` is not new to 1.3: the layer's evolution table already lists
`{id, available, reason}` as the 1.3 shape. `available` changing meaning is the
part that matters, and no consumer could have relied on the old value without
relying on the field being wrong: the only state where it changes is a build
that can convert with an empty table, and there the old answer told a caller to
stop. Consumers see `available` true where it was false, on builds that can
convert.

### The row difference, r26 table to r27 table

- 152 of 152 verified rows gained a stamp: provenance appearing, not a
  re-measurement.
- 112 of the 152 shared verified rows moved in elapsed at all; median
  |delta| 0.001 s, maximum 0.048 s, none beyond half its old value, so every
  change is inside the tolerance the old table published.
- 0 status changes among shared rows.
- 115 rows disappeared: earlier-generation failed rows for containers this build
  does not list. Nothing was published from any of them.
- Publication set unchanged: audio 66, video 47, subtitle 13.

### Empty costs on a consumer's machine is the normal case, not a bug

The shipped table was measured against FFmpeg 8.1.3-instinct (build identity
424aaf08a1a1fbff). A consumer runs whatever FFmpeg it has: the Windows runner
carries 9.1-essentials_build, identity 2810eef12fb3ae51. So on that machine the
shipped table is foreign, `live` is false, `capabilities.costs` is empty and
`costs_not_measured` names the four gaps - and that is the fix working, because
a cost measured against another build describes another program. The first
conversion of a format measures that row on the consumer's build and publishes
it; the costs fill in as the machine does the work. A reader who expects the
shipped numbers to be usable on a different FFmpeg will read the empty list as a
defect. It is the deliberate state, and it is nearly every consumer's first
state.

### What the header is allowed to stand in for

A row that records which build measured it is believed over the table it sits
in. A row that records nothing is attributed to the build the table's header
names, which is what `build` means, so the table becomes this build's when every
row in it was measured here, or carries no stamp under a header that already
names this build.

That fallback carries real weight, and it is only safe because every writer in
this package stamps `measured_on`. Measured on this tree: with the 255 stamped
rows forged to another build under a header naming this one, 93 rows stay local
and 255 go foreign, live is false and no cost is published, and the 93 left
local are exactly the excluded rows, which publish nothing. With `measured_on`
stripped from every row under a header naming this build, all 348 rows count
local, live is true and 129 costs are published, none of them carrying a stamp.
A writer that stopped stamping would therefore turn the fallback from a
refinement into the whole mechanism.

### The row carries its own provenance through the merge

The shipped table is built in shards and merged. Until r28 the merge rebuilt
each row without `measured_by` or `measured_on`, so a merged table could not
say which revision of the measuring code judged a row or which build it
described, and the pack check refused it for that reason. The merge now keeps
both fields and refuses shards that disagree about the build or the measuring
code. Every verified row in the shipped table names measuring code
c2c4273b322f9569 and build 424aaf08a1a1fbff.

### Why absence from the table cannot read as verified

A pass produces a row for every one of the 182 muxers this build lists. The 348
rows are 152 verified, 88 failed, 93 excluded, 15 written-unreadable. A
container the build has is always present with an explicit status; a container
it does not have is absent for the same reason the manifest's format lists are
silent about it. A build that excludes a container before attempting it produces
an excluded row with its reason, not nothing.
