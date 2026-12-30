# A dispatch-only pack job for the formats engine

2026-12-30. Proposed, not built. This is the reasoning, so the decision can be taken
without re-deriving it.

## Why

`pack.sh`'s first act is `tools/pack_check.py`, which regenerates `data/capability.json`
from the installed ffmpeg and refuses the pack on any difference. That refusal is
correct: a package whose table was regenerated on the wrong build is a lie about the
machine that will judge it. But it also means packing needs a machine whose ffmpeg is the
build the table records - 9.1-essentials from gyan.dev - and a developer machine is not
that machine. Today the only place in this project with the pinned build is a
`windows-latest` runner, which already installs it (`FFMPEG_URL` in `windows.yml`) and
already installs Info-ZIP for the packer tests ("Put Info-ZIP zip and unzip where the
packer can find it").

## What it would do

- `workflow_dispatch` only: no push trigger, no schedule, nothing automatic.
- Check out, Python 3.11, the pinned FFmpeg, Info-ZIP.
- Run `formats-engine/pack.sh <name>`. That runs `pack_check` first, which refuses on a
  tree whose generated tables do not match this build, and then writes the archive with
  sorted paths, mtime 0, uid/gid 0 and a timestamp-free gzip header, so the same content
  gives the same bytes.
- Print the archive's sha256 and the `build` string from its own manifest, and upload the
  archive as a run artifact.
- Never commit, never push, never touch `packages/`.

## What it would not do, and this is the part to be plain about

- **It produces a candidate, not a signed cut.** The signature is the builder's
  attestation, made outside this repository: `packages/README.md` says EXPECTED.json
  "proves the subject is the one this repository says it is, not that the cut is good.
  That stays with the builder's signature." There is no key in this repository or in CI,
  no `.sig`, `.asc` or `.minisig` anywhere in the tree, and `pack.sh` has no signing step.
- **It does not make a candidate the subject.** The same file says a candidate "becomes
  the subject when it is signed, not when it is judged."
- **It does not land anything.** Superseding a cut is a human commit: the archive, its
  sha256 and its build string in `packages/EXPECTED.json`, in one commit, because that
  file is the authority for which bytes a check is judging.

## What it is for

Removing the reason a change cannot be packed from a developer machine - the pinned
ffmpeg - without weakening `pack_check`. The first thing it would carry is r67, which is
the formats suite building its catalog once instead of thirteen times
(`docs/formats-suite-builds-one-catalog.md`); today that change sits in the tree and the
gate keeps running r66.

## What it costs

One workflow file and its steps. No new secret, no new credential. About ten minutes a
run, manual only.
