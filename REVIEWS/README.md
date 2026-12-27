# REVIEWS/

One file per verdict, named REVIEWS-<engine>-<cut>.md. Each file is the reviewer's text as it was
sent, extracted rather than retyped. This index says which file is current for each engine and what
the others are; it does not summarise them and does not rank them.

| engine | current | digest | superseded or refused |
| --- | --- | --- | --- |
| formats-engine | REVIEWS-formats-r62.md | 9a1b8117b6d31e1eb8a414fea4bb3676a124b8faad6c5a7ee16d4eed430d92fd | REVIEWS-formats-r61.md (signed, superseded), f7c2e5881a5a5ef88af71ae9ed7439027a2deff247b6ef9e1eb97c33a17a9fd7 |
| ocr-engine | REVIEWS-ocr-r68.md | b62f3f946e91c1e216c8a907860cd3d35727aa2db14a85503b268bcb3d233b73 | REVIEWS-ocr-r67.md (signed, superseded), 6645c2c7849016839d1d18c231b1fae9bfac18601d7a938f0830397aee97d3b5; REVIEWS-ocr-r63.md (signed, superseded), 0adff21441a948bc468ce6d23c2905d1dd54f89d1936a8d9fa5784b94cb1ecfe; REVIEWS-ocr-r62.md (signed, superseded), b8f6ff39fd37b4b817c71637cdb9243c31077fe8803a0d4f4d4dbecb2ab49a4b4a |
| tts-engine | REVIEWS-tts-r75.md | 628bb45087d8e969f79abfa911e8c3219eb77609285abfa9647eb4d9a43e5a09 | REVIEWS-tts-r73.md (refused on its own bytes, not withdrawn), eff4b1aa3b462b057fc82ef15fa44b496e99bec352eb003872bf7622f959868f |

Two rules for this directory:

- a superseded file stays. A refusal or an earlier signature is the record of those bytes, and the
  bytes did not change when a later cut answered them. Supersession is stated at the top of the
  later file, so a reader who opens either one learns which is current.
- the digest column is the archive digest the verdict names, not the build string. A file whose
  digest does not match the archive it is filed against is a filing error, not a verdict.

Open condition that applies to all three, recorded here because it will appear in consecutive
verdicts until it closes: the three signed cuts carry three different contract texts (formats r62
9c9a26d8e9a9, ocr r68 cb9d5dec5674, tts r75 ac94e9d540d9), so a multi-engine run fails c28 on every
engine. It closes when all three carry one text, adopted in a single change, and a multi-engine run
reports c28 PASS with that digest on every engine.
