# REVIEWS/

One file per verdict, named `<engine>-<cut>.md` - the name the locator spells, which is the file a
reader of `packages/EXPECTED.json` is sent to. Each file is the reviewer's text as it was sent,
extracted rather than retyped. This index says which file is current for each engine and what the
others are; it does not summarise them and does not rank them.

| engine | current | digest | superseded or refused |
| --- | --- | --- | --- |
| formats-engine | formats-r62.md | 9a1b8117b6d31e1eb8a414fea4bb3676a124b8faad6c5a7ee16d4eed430d92fd | formats-r61.md (signed, superseded), f7c2e5881a5a5ef88af71ae9ed7439027a2deff247b6ef9e1eb97c33a17a9fd7 |
| ocr-engine | ocr-r71.md | 323cc988b62f2c353c443bb37ea9a76c57cc78b6d680c43a9203d9c2d849f5fe | ocr-r69.md (signed, superseded), 38c9e83b3e4dcc99ca03d8075e6c37d2d2aee62050364c6e34acc7a9814f2244; ocr-r68.md (signed, superseded), b62f3f946e91c1e216c8a907860cd3d35727aa2db14a85503b268bcb3d233b73; ocr-r67.md (signed, superseded), 6645c2c7849016839d1d18c231b1fae9bfac18601d7a938f0830397aee97d3b5; ocr-r63.md (signed, superseded), 0adff21441a948bc468ce6d23c2905d1dd54f89d1936a8d9fa5784b94cb1ecfe; ocr-r62.md (signed, superseded), b8f6ff39fd37b4b817c71637cdb9243c31077fe8803a0d4f4d4dbecb2ab49a4b4a |
| tts-engine | tts-r75.md | 628bb45087d8e969f79abfa911e8c3219eb77609285abfa9647eb4d9a43e5a09 | tts-r73.md (refused on its own bytes, not withdrawn), eff4b1aa3b462b057fc82ef15fa44b496e99bec352eb003872bf7622f959868f |

Two files here are not engine verdicts, and they are listed so that this index covers the directory
it indexes: `gate-1.4.15-refused.md` and `gate-1.4.16-refused.md`, the record of two gate cuts that
were refused. They are not ranked against the engine rows and they are not superseded by a later
engine signature; they are the record of those gate bytes.

Two rules for this directory:

- a superseded file stays. A refusal or an earlier signature is the record of those bytes, and the
  bytes did not change when a later cut answered them. Supersession is stated at the top of the
  later file, so a reader who opens either one learns which is current.
- the digest column is the archive digest the verdict names, not the build string. A file whose
  digest does not match the archive it is filed against is a filing error, not a verdict - and so is
  a file in this directory that the table does not list.

The naming rule above is why this file changed on 2026-12-28: it named `REVIEWS-<engine>-<cut>.md`,
which no file here is called, and it listed ocr's current verdict as r68 while r69 and then r71 had
been signed. An index that names files that are not there and omits files that are is the same
filing error the second rule describes, one level up.

Open condition that applies to all three engines, recorded here because it will appear in consecutive
verdicts until it closes: the three signed cuts carry three different contract texts (formats r62
9c9a26d8e9a9, ocr r71 0c095055a1ce, tts r75 ac94e9d540d9), so a multi-engine run fails c28 on every
engine. It closes when all three carry one text, adopted in a single change, and a multi-engine run
reports c28 PASS with that digest on every engine.
