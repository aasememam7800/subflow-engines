# The shipped artefacts

The gate and the layer judge a PACKAGE, and a package is not the tree it was cut
from. This repository stores the development tree for each engine - that is what
the engine's own suite runs against, and for OCR it is the only tree that has
tests at all - but the checks that ask "what does a user get" must be given the
bytes a user gets.

So each engine's signed archive lives here, and the jobs extract these instead of
copying the tree. A step that is handed a tree with `tests/`, `tools/` or
`corpus/` at its root refuses by name rather than producing findings about a
subject it was never meant to judge: a check that cannot see its subject must say
so in the same vocabulary as a check that failed.

| file | build | sha256 |
| --- | --- | --- |
| formats-engine.tar.gz | r67, 1.3.2+5f8dcd7ad3d1 (unsigned candidate) | 9ff77b5674e4631029442d6c17faf15d9f6761b2dee06fb6e5c6fbe5194397de |
| tts-engine.zip | r82, 0.4.0+6112800f1279 (unsigned candidate) | 0cfe1efd188333bf4bd29efac5997978d39c9cff88c34f09f37ea635a7b8ef11 |
| ocr-engine.tar.gz | r74, 1.0.0+9f790c9e9bd6 (unsigned candidate) | dddc76674416659cf2f11b16fd8b17bfe565079bc845dd08928cf721150c2f21 |

These three rows are the files in this directory - the bytes the jobs extract - and they
are copied from EXPECTED.json, which is the authority. They said r64, r76 and r69 while
EXPECTED.json had moved to r66, r77 and r72, which is the kind of stale row this
repository is supposed to catch rather than carry.

The subject is the last SIGNED cut: formats r63, ocr r69 and tts r76. Every archive in
the table above is a candidate that supersedes one of those and has not been signed
yet. A candidate is judged by extracting the delivered archive and running the gate on
that; it becomes the subject when it is signed, not when it is judged. Earlier subjects are kept in the history of this repository's runs,
not here.

These three were re-cut onto contract 1.5 in one change, the change that makes the
consent refusal and the explicit-provider rule contract. All three cuts come from
one pack job, 164003598017 in run 52969628806, and EXPECTED.json quotes the line that
job printed for each of them.

The record used to carry `contract_text: 0c095055a1ce`, the digest of the 1.4 text,
beside a three-package run on conformance 1.4.18 that reports c28_contract_text PASS
on every engine: 86 pass, 0 fail, 4 skip, 0 absent, 3 not applicable over 90 checks,
zero FAIL rows. That field is gone. Nothing in this repository derives the digest and
nothing reads it, so it could only ever be carried forward by hand, and a reader who
found the old value beside a contract at 1.5 had no way to know it described 1.4. A
removal with a reason is a fact; a stale digest beside a moved version is a trap.

One thing this change did not fix, and should not have: tts-engine/CONTRACT.md,
formats-engine/CONTRACT.md and ocr-engine/CONTRACT.md still open with
`contract_version: 1.4`, and ocr's also carries the old `contract_text` line, while the
code each of them documents implements 1.5. Those files ship inside the archives, so
correcting them is a new cut of each engine rather than an edit beside the record.
Until that cut exists, the shipped documentation names a version the code does not
implement.

OCR r69 is a re-cut of a number that was signed and refused: the first r69
(96156497) shipped reports/suite_on_archive.json, a report inside the archive
naming another archive's digest. These bytes do not contain it, and the report
now lives beside PROOF.md where its own tool says it belongs.

**EXPECTED.json proves the subject is the one this repository says it is, not
that the cut is good.** That stays with the builder's signature. A green verdict
printed beside a line that says REFUSED CUT or NO MUTATION ROW is a consistency
result about those bytes and nothing more.

`EXPECTED.json` is the authority for which bytes a check is judging. The
extraction steps compare the archive's sha256 against it, compare the package's
own `build` string against it, and print both beside the status of the cut. A
mismatch is a red row: a stale package would otherwise let the gate pass a
previous cut while a reader takes the green as a verdict on the current one.
Superseding a cut means replacing the archive AND its record here in one commit.

## For the next person who packs the formats engine

r67 carries one change the tree has and the shipped cut does not: the formats suite
builds its ffmpeg catalog once per process instead of thirteen times
(`../docs/formats-suite-builds-one-catalog.md`). Until r67 is packed and landed here with
its sha256 and build string in EXPECTED.json, the formats-suite job still runs r66 and
still builds the catalog thirteen times, and still takes 33 to 40 minutes.

The first run of `ShippedTableTests.test_the_live_ffmpeg_agrees_with_the_shipped_capability_table`
on windows-latest is the one that says whether the shipped `data/capability.json` matches
the runner's ffmpeg (9.1-essentials from gyan.dev, which is what the table records). If it
reds there, it is the second of that test's two messages - the table is wrong about a
build it claims to describe - and that is a real finding, not a flake. If it reds on a
developer's machine, it is the first message, which says the table was not checked there.
