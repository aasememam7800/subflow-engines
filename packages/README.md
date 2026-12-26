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
| formats-engine.tar.gz | 1.3.2+8293e07ada59 (r46) | 700335165dc6828972581fa8b09065ccdbedcffaa4ca704ce50939cc942a01aa |
| tts-engine.zip | 0.4.0+c14acfd5e2e9 (r34, refused cut) | 906f739d567a7593f8fb6e00cb4a021ccddbe8212cc89f459647ae4cdab5a8b2 |
| ocr-engine.tar.gz | 1.0.0+92bad1e6c018 (r37) | 3c6d84bc4f9521933d8b68c381ab8274d0fbf24ca441c60a324977799baf14de |

Two of these are cuts whose reviewers have not signed them: TTS r34 was refused
tonight on four places in its shipped prose that still say there is no limit, and
OCR r37 has no mutation-table run. They are here because the checks need a subject
and these are the newest bytes; the table says so rather than leaving a reader to
assume a file in this directory is signable.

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
