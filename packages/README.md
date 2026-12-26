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
| tts-engine.zip | 0.4.0+d12348e01e12 (r45, signed) | 51f183feefbb199866dc21e9ec9aea4a4c1ce81297ea46765e6fbfe3690c25a0 |
| ocr-engine.tar.gz | 1.0.0+2936eb3af2c4 (r38, signed) | f5b36d130dc7de1bc9f365296f61bfb0d4b4f088138e7f3b487017579e491997 |

The subject is the last SIGNED cut, and all three are signed now: formats r48,
ocr r38 and tts r45. A candidate is judged by extracting the delivered archive
and running the gate on that; it becomes the subject when it is signed, not when
it is judged. TTS r34 and OCR r37 were the subjects earlier tonight and are kept
in the history of this repository's runs, not here.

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
