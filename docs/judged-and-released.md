# Judged and released are not separated in this repository

2026-12-30. A row about a gap, not a policy and not a change to what ships. Its job is to
get the boundary written down and owned.

## What is recorded

- `packages/README.md`: "The subject is the last SIGNED cut... A candidate is judged by
  extracting the delivered archive and running the gate on that; it becomes the subject
  when it is signed, not when it is judged." The same file: EXPECTED.json "proves the
  subject is the one this repository says it is, not that the cut is good. That stays with
  the builder's signature."
- `packages/EXPECTED.json`: a status line per cut. On 30 December 2026 all three were unsigned candidates -
  formats r66, tts r77, ocr r72 - each carrying its own "Not a sign-off".
- The last signed cuts named in `packages/README.md` are formats r63, ocr r69 and tts r76.
  Every archive in the directory supersedes one of those without a signature.

## What is not recorded

- Nothing in the tree states that shipping an unsigned candidate is acceptable. Nothing in
  the tree states that it is forbidden either.
- No workflow, script or document in this repository publishes `packages/` anywhere. The
  only things that read those archives are this repository's own jobs, which extract them
  and judge them, and - per `engine-link/HANDOVER.md` - a caller that loads a package and
  verifies its inventory. **What ships, and under what conditions, cannot be answered from
  this repository.**

## Why it is a row rather than a note

`packages/README.md` reads as a rule: only a signed cut is the subject. The directory reads
as a fact: the bytes every check judges are three unsigned candidates. Both are true about
different things, and nothing on the page says where judging stops and releasing starts. A
reader who takes the rule as the release rule will believe the engines ship signed; a
reader who takes the directory as the release set will believe unsigned is fine. Neither
has a sentence to point at.

The next pack makes this concrete: r67 carries the formats suite's single-catalog change
(`docs/formats-suite-builds-one-catalog.md`). If it is released without an attestation,
nobody will be able to point at a decision that allowed it - only at a directory that
already contains two others like it.

## What this row does not do

It does not speculate about the external release path. That path is outside this
repository and cannot be verified from here, and a row that guessed at it would be worse
than a row that says the boundary is unrecorded. It also does not decide whether unsigned
releases are acceptable; that is a release-gate decision with an owner, and naming the
owner is the first thing this row asks for.
