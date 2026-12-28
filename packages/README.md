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
| formats-engine.tar.gz | 1.3.2+bb0292e9b175 (r62, signed) | 9a1b8117b6d31e1eb8a414fea4bb3676a124b8faad6c5a7ee16d4eed430d92fd |
| tts-engine.zip | 0.4.0+584dd4320cbe (r75, signed) | 628bb45087d8e969f79abfa911e8c3219eb77609285abfa9647eb4d9a43e5a09 |
| ocr-engine.tar.gz | 1.0.0+fe5e13c16934 (r69, signed) | 38c9e83b3e4dcc99ca03d8075e6c37d2d2aee62050364c6e34acc7a9814f2244 |

The subject is the last SIGNED cut, and all three are signed now: formats r62,
ocr r68 and tts r75. A candidate is judged by extracting the delivered archive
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
