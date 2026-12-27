# 1.4.14, outside the container

This file sits beside the archives and inside none of them, which is why it can be corrected
without moving a digest. The container that ships is
conformance-gate-1.4.14.tar-33c277f8-2720e7a7.gz, sha256
33c277f8460eea9ebac52b6c5087e48fdd3c0c57b608268a792979334b3572cd, 262,460 bytes, 63 entries,
tree 2720e7a7. Prose that is about how the cut was made rather than about what it ships belongs
here: a note added to a shipped container invalidates the digest, and a digest that moves every
time a sentence improves stops being a digest of a cut.

## Which archive this tree came from, stated once

GATE-ARCHIVE.txt says "the tree in this directory came from one archive" and names 1.4.12
(748589c5, 219,220 bytes, 61 entries); elsewhere the same file records 1.4.13's archive as one
the script built and checked. Read together those two statements look like two answers to one
question, so the intended one, with its evidence:

  The tree was last unpacked from 1.4.12. 1.4.13 and 1.4.14 were BUILT FROM this tree rather
  than unpacked over it.

Evidence: the 1.4.12 archive's members are identical to the tree at 291d7219 (the commit that
added that archive) except GATE-ARCHIVE.txt, whose copy inside a container always names the cut
before it. No commit after 291d7219 replaces the tree: 1.4.13's archive was added by a build
commit (81ca10d) and 1.4.14's by builds of this branch, and every one of them was produced by
build_gate_archive.py from `--root conformance`. So "came from" means where the tree's last
unpack came from, and the cuts after it are children of the tree rather than of a container.

## Why 1.4.14's self-test record was regenerated

Because conformance/conformance/checks.py changed in this cut - c30 was added and
Check.not_applicable changed what it sets - not because a notes file gained paragraphs. The
record's authority comes from having been re-run after that change. A record regenerated only
because prose moved would be a timestamp dressed as evidence.

## What the archive's two digests mean

The tar below the gzip is a function of member names, contents, order and fixed metadata, and
it reproduces exactly from this tree. The gzip layer above it does not: deflate output depends
on the zlib build, so two machines compressing the same tar produce the same tar and different
compressed bytes. The digest in the archive's name is therefore a statement about that FILE,
verified by hashing it (which is what MANIFEST.txt and the signature do); the tree digest beside
it is the reproducible one. --check compares the tar and states which layer it judged, because a
check that refused on the gzip layer would red every cut on every machine but the one that
packed it.
