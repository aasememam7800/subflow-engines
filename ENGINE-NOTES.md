# Engine notes

Findings that the next cut has to read before it is cut. Each one is a defect that
shipped, what made it invisible, and the rule that closes it.

## A signed cut the repository cannot rebuild is not reproducible

2026-12-27, while bringing ocr r68's suite to Windows.

`packages/ocr-engine.tar.gz` is ocr r68 (sha256 `b62f3f94...`, build `1.0.0+8322c2dc844c`,
106 shipped files). The repository's `ocr-engine/ocr_engine/` package was **r52's dev tree**,
landed by `b97beaa` with the dev tree's own digest `025b5b52...` over 33,658,260 B, and never
advanced afterwards. Compared byte for byte against the signed archive's package on 2026-12-27:
24 files, 17 identical, 7 differing, 1356 differing lines - `const.py`, `docs.py`,
`engine.py`, `measurements.json`, `measurements.py`, `pipeline.py`, `tesseract.py`. Sixteen
cuts of drift, and the repository could not produce the bytes that were signed.

The symptom was loud and misleading: `identity.py` was absent, the delivered test tree could
not import `ocr_engine.identity`, and collection stopped. Fixing only that file made the
ImportError go away while six other modules still disagreed with the archive - a tree that
could pass a suite having never run the code that was signed. **The missing module is the
symptom; the defect is that the cut was signed from a tree the repository did not hold.**

From the next cut, no archive is signed before its source is committed and the source folder
is proven equal to the archive.

Why no check saw it: `.github/scripts/assert_packages_are_the_signed_cuts.py` compares
`packages/` against `packages/signed/`. Nothing compares those archives against the source
folders the engine jobs execute, and the ocr job ran `working-directory: ocr-engine`, so its
suite never executed a signed cut's package code.

The cleanest statement of it is one gate against two trees, from the gate reviewer's re-runs
on 2026-12-27 with the repository's own gate, 1.4.17 sha256 `80b99233...`:

- against the repository's own archive, `packages/ocr-engine.tar.gz` at `b62f3f94...`,
  unpacked: **PASS**, 28 pass / 0 fail / 1 skip / 2 not applicable over 29 checks, identical
  to the signature;
- against the repository's `ocr-engine/` folder: **FAIL**, 22 pass / 7 fail / 1 skip /
  1 not applicable over 30 checks, with c25 reporting "7 of 7 rows judged as current,
  0 stamped, 0 compared: there is no printed host to compare against".

Same gate, same day, same engine named in both. The archive passes, the folder fails, and the
folder is what the Windows job was running.

What has to be true from the next cut on:

1. A signed cut lands in its engine folder in the same commit as its signature, and the folder
   is proved equal to the archive by a machine - `diff` against the extracted archive, zero
   differing lines - not by reading. `tests_digest.json` is packer metadata and exists only in
   the archive.
2. A check that the source folder each engine job executes equals the signed archive's package,
   not only `packages/` against `packages/signed/`. This is a 1.4.18 release condition.
3. Every engine job prints, next to the commit it tested, the path of the test tree it ran and
   whether that tree came from the archive or from the repository. Where both exist, the
   packages job compares them.
4. A job whose suite runs the repository's copy is testing the repository. Saying "this cut's
   suite passed on Windows" is only true of the bytes that job actually imported.

## The fleet ships three contract texts, and the current one is in this repository

2026-12-27, from the c28 finding in the conformance job on run 52120602182. The gate reads the
three packages, so this comparison is between archives and not between folders.

| what | contract_text | body | sections it carries |
| --- | --- | --- | --- |
| `packages/formats-engine.tar.gz`, r62 | `9c9a26d8e9a9` | 338 lines | 1-5 |
| `packages/ocr-engine.tar.gz`, r68 | `cb9d5dec5674` | 390 lines | 1-6, section 6 in its first draft |
| `packages/tts-engine.zip`, r75 | `ac94e9d540d9` | 423 lines | 1-6, plus R22-R25 restating section 6 |
| `formats-engine/CONTRACT.md` in this repository | `b9f937eb8a40` | 517 lines | 1-8 |

Each archive declares the digest of its own body, so each is internally consistent. They
disagree with each other.

Subject and counts, so this is not a number without one. The repository's conformance job on
run 52120602182 judged the three signed archives - formats r62 `9a1b8117...` (43 files), tts r75
`628bb450...` (92 files), ocr r68 `b62f3f94...` (107 files), each digest checked against
`packages/EXPECTED.json` before it was unpacked - with the repository's own gate: version 1.4.17,
archive sha256 `80b99233...`, the same gate archive the signature names. Its verdict line, as
printed, was:

    verdict: FAIL   pass 72  fail 6  skip 7  absent 0  not applicable 7   advisory 1   (86 checks against the engine, 7 not applicable)

That line does not close: 72 + 6 + 7 + 0 is 85, and adding the 7 not applicable gives 92, while
the line calls the total 86. The count this note stands behind is the six failing checks named
below; the totals in that line are the gate's own arithmetic and are not a number to quote.

The six, by check and package: c28 on formats-engine, c28 on tts, and on ocr
c04_not_applicable, c20_free_text, c26_foreign_table and c28. c23_refresh_window failed on ocr
too and is advisory, so it does not move the verdict.

A reviewer's own fleet run on the same three archive digests printed a different verdict: 83
pass / 3 fail / 4 skip / 3 not applicable, with only c28 failing on each engine, and ocr alone
PASS 28/0/1/2 with c04, c20 and c26 all passing. Two runs, one gate archive, the same three
archive digests, two verdicts - so the difference is in the invocation or the environment
rather than in the bytes, and **which of the two it is remains open at the time of writing**.
Whether any of the six is a property of the runner rather than of the bytes is open for the
same reason: the gate asks each engine and judges the documents it answers on that machine, and
c25's own note on the job's run says there is no printed host to compare against. An open
question recorded as open is worth more than a note that resolves it by leaving it out.

A run handed one package cannot compare a fleet, and the check says so instead of passing: that
is why the signature's PASS (28 pass / 0 fail / 1 skip / 2 not applicable over 29 checks
against r68 alone) does not contradict this, and why the fleet defect needs a run that holds
all three.

The most complete text is the fourth row, and it is in this repository rather than in any archive:

- It carries sections 1-6, and its section 6 is the later draft of the section ocr ships: 78
  differing lines, every one of them an addition. 6.3 gains "a row may only exist for a target
  the entry point accepts" and "a published cost must cite the row it came from, and the
  citation is what makes it attributable" - the correction commit `e2fdab5` records as "the
  sentence I added was wrong". It also carries 6.5, which names its own checker.
- It adds 7, "an archive carries what its claims need, or the record does not make the claim" -
  the rule this repository's drift violated - and 8, "what a green run establishes, and what it
  does not", which is the rule a suite run on a dev tree violates.
- The tts text's extra section restates section 6 as R22-R25, and its R25 example is a fact
  about tts ("c26 reached six artefacts on tts"). That makes it commentary, not fleet text.

The gate reviewer has since refused `b9f937eb8a40` as it stands, on four grounds with five
named amendments. So no text is adopted: the most complete one is not yet acceptable, and none
of the three shipped ones is complete. Nothing is edited toward any of them until the
amendments land and the reviewer rules again. What the fleet needs is one text shipped verbatim
by all three; what it has is three, and a fourth that is the best candidate and is not yet
good enough.

For completeness, the repository's own `ocr-engine/CONTRACT.md` carries `contract_version: 1.4`
and no `contract_text` line at all - it would fail c28 on that ground alone if it were ever the
document a package shipped.
