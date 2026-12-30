# The formats suite builds one catalog, not thirteen

2026-12-30. The formats suite took 31 to 40 minutes of wall time. Almost none of it
was the tests: it was thirteen identical ffmpeg catalog builds, and the suite had no
name for the thing that made it slow.

## How it was measured

The suite does not emit timings. It runs `unittest` with `verbosity=2`, there is no
`--durations`, and no artifact carries a time column - the artifacts are the
`formats-win-part-*` shards, the two engine reports and the conformance report. But the
Actions log stamps every line to 0.1 ms, so the gap between consecutive test lines is
that test's time. From run 52676348121 (suite 1967.328 s):

- 184 printed test lines. Median delta 0.4 s; 113 of them under 1 s.
- 13 deltas of 60 s or more, holding 1600 s - 82% of the suite.
- The slowest real test is 45.4 s, then 18.8 s. Nothing else is near a minute.

Every one of the 13 sits at a class boundary, on the first line of the next class, and
they precede exactly the classes that build a catalog: ApiTests, ArtifactTests,
AuditGateTests, AuditTests, three inside CatalogTests, the Contract14Tests subtest,
ContractTests, MeasuredOnStampTests, RealMediaTests, TailCheckTests, VideoRowAudioTests.

The same 13 gaps, in the same order, appear in 52648628990 (102-128 s each) and
52660656485 (143-164 s each), and in the cancelled 52638033519. The run-to-run
difference is those 13 moving together with runner speed, not new work.

## Why a build costs two minutes

`build_catalog()` calls `read_inventory(with_help=True)`, which runs
`ffmpeg -h muxer=<name>` and `ffmpeg -h demuxer=<name>` for every format it found - one
subprocess each. The shipped table has 426 formats: 187 muxers and 369 demuxers, so
556 ffmpeg processes per build. On windows-latest that is about 120 s, at roughly
0.2 s a process; on Linux the same build takes 2.9 s. The cost is process creation, not
parsing.

## What changed

- `tests/test_engine.py` has `live_catalog()`, which builds the live catalog once per
  test process and returns it to every caller. All 12 `build_catalog` call sites go
  through it, so 13 builds become one.
- `ShippedTableTests` compares the live build with `data/capability.json` - version,
  configuration, then the whole document - using `tools/pack_check.py`'s own
  `first_difference`, so the suite and the pack gate cannot disagree about what a
  difference is.

## The two ways it can fail, and why they read differently

A red here can mean two different things, and they are kept apart on purpose:

- **The machine's ffmpeg is not the build the table describes.** The message says
  so, names both versions, and says the shipped table was not checked here. That is a
  fact about the machine - a developer's laptop is not the runner - and it says nothing
  about whether the table is right.
- **The live build IS the build the table describes, and the document disagrees with
  it.** That is the table being wrong about a build it claims to describe, and the
  message says that, with the first difference.

A skip would have covered neither: it says "not checked" with nothing to read. The
first case is a failure with a fact in it, and the two messages cannot be mistaken for
each other.

## When this takes effect

This change is in the repository tree and the formats-suite job does not run the tree: it
extracts `packages/formats-engine.tar.gz` and runs the tests inside that cut. So the gate
keeps building the catalog thirteen times, and keeps taking 33 to 40 minutes, until the
engine is repacked as r67 and landed with its sha256 and build string in
`packages/EXPECTED.json`. The note for whoever packs it is in `packages/README.md`.

The first run of `test_the_live_ffmpeg_agrees_with_the_shipped_capability_table` on
windows-latest is the one that says whether the shipped `data/capability.json` matches the
runner's ffmpeg. A red there is the test's second message - the table is wrong about a
build it claims to describe - and that is a real finding rather than a flake. A red on a
developer's machine is the first message, which says the table was not checked there.

## What it does not cover

- **The cache is the live build, not the shipped table.** That is deliberate: a class
  whose behaviour depends on a capability this ffmpeg has and the table lacks must
  still see the live answer, and building from the shipped file would hide exactly the
  runner the comparison exists to catch. The shipped table is only ever read by the
  one test that compares it.
- **The comparison is about declared capability, not measured behaviour.** It compares
  formats, extensions and codec names. A runner whose ffmpeg declares the same
  capabilities and encodes differently passes here; the measurement jobs are what
  catch that.
- **The floor is now one build per job, about two minutes on windows-latest,** not
  zero. The expected suite is roughly seven minutes; the first run after this change is
  the number to record.
- **A class that mutated the catalog would leak into every later class.** Checked when
  the cache went in: no class mutates it. The two `mock.patch` uses patch the class or
  an instance and are undone by the context manager.

The 60-minute timeout on the job stays as it is for now: it was set to the smallest
round number that held a 40-minute suite, and the number it holds is now much smaller,
which is a separate tidy-up rather than part of this one.
