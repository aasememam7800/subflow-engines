# tts packs to different bytes from the same tree

2027-01-01. A row about a gap, not a policy and not a change to what ships. Its job is to
get the asymmetry written down and owned, the way `judged-and-released.md` did for the
release path.

## What is recorded

Three pack runs on 1 January 2027 packed all three engines from the same trees:

- **formats** came out `94b5879b81f1...` in run 52999078094, in run 53128733127 and again in
  run 53141629084 - byte for byte, from three different commits.
- **ocr** came out `b29d076f3b6e...` twice, in runs 52999078094 and 53128733127, before its
  sources changed and it was re-cut.
- **tts did not.** The same tree packed `3e182aa0...` in run 53128733127 and `29340852...` in
  run 53141629084.

So two of three packers are reproducible from a different commit and one is not, and the
difference is not the tree: it is the packer.

## How this was found, which is the argument for the row

Nobody set out to test reproducibility. The packer was run a second time on the same trees for
an unrelated reason - re-cutting another engine - and the printed digests were compared
because they happened to be on the same screen. formats and ocr matched what the earlier run
had printed; tts did not.

That is the whole case for making it a property the packer reports on every run. A property
nobody checks is only ever visible by accident, and this one stayed invisible across three
earlier pack runs. The next person who wonders whether a property is worth a check can read
this row: it was noticed because two runs landed on the same screen, not because anything was
looking.

## Why it matters

`packages/EXPECTED.json` records a sha256 per cut, and the conformance job refuses to judge a
package whose bytes do not match it. That check proves the bytes on disk are the bytes the
record names. It does not prove - and cannot - that those bytes are the ones a given tree
produces, and for formats and ocr that is a fact anyone can verify by packing the tree again.
For tts it is taken on trust.

The practical consequence is narrow but real: a person cannot answer "did this archive come
from this tree" for tts by re-packing and comparing, which is the cheapest way to answer it.
The recorded digest identifies the bytes in `packages/` correctly; it just does not identify
a build anyone can re-create.

## What the row asks for

A tts pack that is **byte-identical across two runs on the same tree**. The normalisations
that usually get there, in the order worth trying:

1. Sort the archive's entries.
2. Fix every timestamp in the archive to a constant.
3. Fix the permission and owner fields.
4. Find and remove anything that leaks a build id, an absolute path or a run id into the
   archive.

The proof is two packs of the same tree compared by sha256 - not one pack that looks tidy.
The same check should run for formats and ocr, so that reproducibility becomes a property the
packer reports on every engine rather than something a person happened to notice twice.

## What it does not do

It does not say the current tts archive is wrong. The committed `r85` bytes are the ones every
check extracts and the record names them correctly; nothing needs replacing to close this row.

## A caution for whoever picks it up

A packer change moves the archive bytes of every engine it touches, which is the pinned-literal
trap in `DECISIONS.md`: grep every record for the old digests before the push, because a
record that quotes a cut's sha256 goes stale the moment the packer changes. It belongs in its
own change with its own run, and if it moves tts's digest, the record that names `r85` gets a
note saying the archive was re-cut for reproducibility and not for content.
