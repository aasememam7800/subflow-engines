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
| formats-engine.tar.gz | 1.3.2+a847bdff34a6 (r63, signed) | 1ffed3633cce34520ec938968d044604056522ca8f7d81fcda691d94f75fae45 |
| tts-engine.zip | 0.4.0+5cc57704f105 (r77, candidate, unsigned) | 273cb41ddfb67cf81f95377c11bb5689f2361a21160615659b0ec7b7953fe96a |
| ocr-engine.tar.gz | 1.0.0+fe5e13c16934 (r69, signed) | 38c9e83b3e4dcc99ca03d8075e6c37d2d2aee62050364c6e34acc7a9814f2244 |

The subject is the last SIGNED cut, and formats r63 and ocr r69 are signed; tts r77 is a candidate, unsigned, awaiting independent reviewer signature: formats r63,
ocr r69 and tts r76. A candidate is judged by extracting the delivered archive
and running the gate on that; it becomes the subject when it is signed, not when
it is judged. Earlier subjects are kept in the history of this repository's runs,
not here.

All three carry one contract text, 0c095055a1ce, adopted in a single change, and
a three-package run on conformance 1.4.18 reports c28_contract_text PASS with that
digest on every engine: 86 pass, 0 fail, 4 skip, 0 absent, 3 not applicable over
90 checks, zero FAIL rows. The four skips are c27_swallow_handlers on each engine
and c17_output_file_kind on formats, so the green says nothing about swallowed
handlers, and the run took its contract set from --contract-versions rather than
from the layer.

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
