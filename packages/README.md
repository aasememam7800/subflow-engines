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
| formats-engine.tar.gz | 1.3.2+fde38766f0f2 (r48, signed) | ec8298e7c5a403989d423147d013cfd604eff5fbd591c25cd8f5a531ecc1337d |
| tts-engine.zip | 0.4.0+c14acfd5e2e9 (r34, refused cut) | 906f739d567a7593f8fb6e00cb4a021ccddbe8212cc89f459647ae4cdab5a8b2 |
| ocr-engine.tar.gz | 1.0.0+2936eb3af2c4 (r38, signed) | f5b36d130dc7de1bc9f365296f61bfb0d4b4f088138e7f3b487017579e491997 |

The subject is the last SIGNED cut. formats r48 and ocr r38 are signed; TTS r34 is
not, and it stays the subject until a signed cut arrives (r42), because a refused
cut is still the newest bytes anyone can be handed. A candidate is judged by
extracting the delivered archive and running the gate on that; it becomes the
subject when it is signed, not when it is judged.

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
