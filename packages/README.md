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
| formats-engine.tar.gz | r70, 1.3.2+6962b0f7af97 (signed) | 15b7f534f5e7c81a020f9f76c5d471428f6057c88529d246de4b22ed26001e19 |
| tts-engine.zip | r87, 0.4.0+98e9fd863046 (signed) | 56c3a5913a112b4b958356de8c9c7015000051ac592ea0f022ddb1eed6365249 |
| ocr-engine.tar.gz | r80, 1.0.0+ea94623e7872 (signed) | f0a872a19c062a41dca7783e5b67278291507c842300c2606e157d73af38726d |
| line-quality-engine.tar.gz | r2, 0.1.0+d61201b0f2b1 (signed) | 52abff1e229f6dea88cd7bf786d128fadf2fe9e3464dcb2ddeaedda47862cdd9 |
| media-player-engine.tar.gz | r1, 0.1.0+574612361bdc (signed) | b51b4d5d0d92b03e3bc5d14eca5d9a068b5cbd27f639b3938423b857ea7fca3d |

These rows are the files in this directory - the bytes the jobs extract - and they
are copied from EXPECTED.json, which is the authority.
<!-- current-cut-note:start -->
Current cuts: formats r70 (signed), tts r87 (signed), ocr r80 (signed), line-quality r2 (signed), media-player r1 (signed). OCR languages declared unproven and not offered: hi, id, ms, ur. TTS languages declared unproven: ur, hi, id, ms, it, fa, bn, vi, ru, uk, pt-BR. This note is generated from EXPECTED.json and the engine manifests when a cut is signed; the per-cut status in EXPECTED.json carries the reasons and limits for each cut.
<!-- current-cut-note:end -->

They said r64, r76 and r69 while
EXPECTED.json had moved to r66, r77 and r72, which is the kind of stale row this
repository is supposed to catch rather than carry.

The subject is the last SIGNED cut: formats r63, ocr r69 and tts r76. Every archive in
the table above is a candidate that supersedes one of those and has not been signed
yet. A candidate is judged by extracting the delivered archive and running the gate on
that; it becomes the subject when it is signed, not when it is judged. Earlier subjects are kept in the history of this repository's runs,
not here.

These three were re-cut onto contract 1.5 in one change, the change that makes the
consent refusal and the explicit-provider rule contract, and then re-cut once more when
the engines' own CONTRACT.md files were moved to 1.5 - they ship inside the archives, so
the document is part of the cut. formats and ocr still come from that pack job,
164100453612 in run 52999078094, and EXPECTED.json quotes the line it printed for each.

tts has been re-cut since, because `tts_engine/state.py` changed and a shipped source
means a new cut. It is r85, from pack job 164520607113 in run 53128733127, packed from
main `017f058`. ocr has been re-cut since too, because its `measured_on` field became a
record: r77, from pack job 164560903492 in run 53141629084, packed from main `156ae71`.

Two facts about reproducibility came out of packing three engines three times, and they are
different per engine, which is worth knowing before someone treats a recorded digest as a
reproducible build:

- **formats and ocr pack to identical bytes from a different commit.** Both came out
  `94b5879b81f1...` and `b29d076f3b6e...` again, the digests their rows already carried, so
  only the engine whose sources changed needed a new row.
- **tts does not.** The same tree packed `3e182aa0...` in run 53128733127 and `29340852...`
  in run 53141629084, so its archive is not byte-reproducible across runs and the digest in
  its row identifies the bytes in this directory, not a build anyone can re-create. The r85
  row keeps the archive that was committed, which is the one every check extracts.

The record used to carry `contract_text: 0c095055a1ce`, the digest of the 1.4 text,
beside a three-package run on conformance 1.4.18 that reports c28_contract_text PASS
on every engine: 86 pass, 0 fail, 4 skip, 0 absent, 3 not applicable over 90 checks,
zero FAIL rows. That field is gone. Nothing in this repository derives the digest and
nothing reads it, so it could only ever be carried forward by hand, and a reader who
found the old value beside a contract at 1.5 had no way to know it described 1.4. A
removal with a reason is a fact; a stale digest beside a moved version is a trap.

The engines' CONTRACT.md files now open with `contract_version: 1.5` and say what 1.5
adds, because the version they stated is the thing a consumer opening the archive reads
first. ocr's `contract_text` line is gone with the paragraph that defined it: the
paragraph does give a derivation, but nothing in this repository computes it and nothing
reads it - the only implementation was gate 1.4.18's c28_contract_text, and the gate this
repository ships carries no such check. A field whose only producer is a sentence in the
same document is not evidence.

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

## What the old-gate job judges, and what it found

`conformance-gate-1.4.9` runs gate 1.4.9, which implements contract 1.4. Once these
packages declare 1.5 that gate cannot judge them: given the current packages it
answers, before judging a single check,

    GATE ERROR: the runtime is ahead of the gate: it reads ['1.5', '1.4', '1.3'] and
    implements 1.5, and this gate implements 1.4; nothing it passes is what the app will run

(run 52980548049). That sentence is the gate working: the harness was handing a 1.4
gate a 1.5 declaration, and the gate refused to produce a green from a tree it does not
describe rather than quietly judging something else.

So its subject is the last cuts that gate was signed for - formats r63, tts r76, ocr
r69 - and the layer that declares their contract set. Both come from one pinned commit,
`c38f71166bd548a032a83fa4f1b1252fa8bf0207` (2026-12-27), the commit that made them the
subject: the archives from its `packages/`, the record from its `packages/EXPECTED.json`,
and `--layer-root` pointed at its `engine-link`. A 1.4 gate judging 1.4 cuts against a
1.5 declaration would be a test of a combination that never shipped, so the layer has to
come from the same place as the bytes or the verdict is about a fiction. What that green
covers is the cuts against the layer they were made for; the 1.5 layer has its own gate
and its own green in the `conformance` job.

A short sha is not a ref: `git fetch --depth=1 origin c38f711` fails with
"fatal: couldn't find remote ref c38f711", which reads as "the commit is not there" when
the commit is fine. The full object name is what the fetch needs.

Given that subject, gate 1.4.9 does not pass it: formats r63 PASSES, and tts r76 and ocr
r69 carry four findings between them - `c05_manifest_from_code` (tts's served manifest
differs from the generated one in `build_identity.binaries[*].sha256` and
`build_identity.identity`, because that identity was measured on the machine that cut
it), `c20_free_text`, `c21_build_identity`, `c23_refresh_window` on tts, and
`c04_not_applicable` on ocr (null `cost`, `tolerance` and `samples` with no
`not_applicable` entry explaining them). Verdict: pass 61, fail 4, skip 3, not
applicable 3, advisory 1 (run 52982335248, job 164044482561).

Those are findings about the signed 1.4 cuts, not about this change, and they are
recorded rather than fixed: bending the subject to make an old gate green would be the
one thing this record exists to prevent. What to do about a required context that cannot
be green on either subject - the current fleet it cannot judge, or the cuts it can judge
and finds wanting - is a protection-rule question, and it is open.
