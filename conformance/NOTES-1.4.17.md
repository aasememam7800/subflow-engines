# 1.4.17, beside the digest

1.4.17 exists because three checks in 1.4.14 could not fail a cut, and because a correction to
a signed cut is written beside its digest rather than inside it. 1.4.14's signature stands as
the record of what it did; this is the record of what the gate does now.

## What 1.4.14 did that this cut corrects

- `c21_build_identity` compared the manifest the engine ANSWERS to the gate's recomputation of
  the tree. Two engines answer `manifest()` by recomputing (ocr `docs.py:213`, formats
  `contract.py:694`), so both sides were the code's opinion: a shipped `build` of
  `1.0.0+deadbeefcafe` passed, and so did a tree edited under an unchanged manifest.
- `c28_contract_text` and `c30_free_text_copy` were advisory, and advisory rows do not reach
  the verdict: both printed FAIL while the verdict line read PASS.
- `GATE-ARCHIVE.txt` carried a block naming the 1.4.12 archive as the tree's source, measured
  false against the tree's own members - sixteen differing files.

## What 1.4.17 does instead

- c21 reads the shipped `manifest.json` and compares its `build` to the value the tree
  produces. A package that ships no manifest at its root is a SKIP that says what was not
  compared.
- `c31_shipped_manifest` is new: every declared field of the shipped manifest is compared with
  what the engine answers. If `build` was compared to nothing, the others were too.
- c28 and c30 are hard. c30 compares version, field names, field reasons and token values, and
  does not read the note: a package whose copy is the gate's list with its own note passes.
- The provenance block is replaced by a paragraph that asserts nothing about the other
  archives, because a claim about which archive a tree came from is true for one commit and
  would need re-measuring at the next.

## What is still not held

`c23_refresh_window` and `c27_swallow_handlers` remain advisory, and `RELEASE-CONDITIONS.md`
says so. Condition 12 - the app at 668bdb5d references `formats_engine` nowhere - is open.

## The first Windows contact with c31, and what it changed

c31 was written to compare the shipped manifest with the manifest the engine answers, and on
Linux it found nothing to say about the three signed packages. On its first run on
`windows-latest` it reported the ocr package as broken: ten leaves, `expires_at`
`2027-03-27` shipped against `2026-12-27` answered, and `measured_on_note` and
`build_identity_reason` present in the answer and absent from the file.

Both documents were right. On Windows the engine cannot read the binary it measured
against, so its measurement rows are not current there: the envelope it answers for a
foreign row carries zero days, a sample sentence saying so, and a note; the shipped
manifest was written on the machine that did measure, and says the numbers are good to
`2027-03-27` on the installation it names. c31 compared the two raw and called a machine
difference a package defect - the defect c05's machine-relative partition exists to
prevent, reappearing in the check built to catch its cousin.

c31 now partitions the leaves the currency test derives (`expires_at`, `sample`,
`measured_on_note`, `build_identity_reason`, and anything under `build_identity`), prints
each with both values, and counts them in the sentence that carries the count. Every other
field is still compared, so a stale shipped value still fails on a foreign machine - there
is a self-test case for exactly that. Two kinds of exclusion are counted separately, and a
package whose date leaves were left out is told, in its own note, that its green is a
weaker statement than a pinned one.

## How a reviewer runs the foreign-machine path

c31 reads the engine's answer from `evidence["perturbation"]["regenerated"]["value"]`, which
the probe produces by regenerating the manifest with the clock pinned to the day the document
carries. To make the engine answer for a FOREIGN machine, run it with its measured binary off
PATH - for ocr, strip tesseract from PATH - and the engine answers with
`build_identity_reason: binary_missing`, the run-day expiry and the notes that say so. That is
how the Windows answer was reproduced on Linux and sent to the reviewer as a file, and it is
what the self-test's record-shape cases stand in for when no engine is at hand.

## The foreign-machine verdict: a ruling, and what it costs

Run end to end with the measured binary off PATH, ocr r63's verdict is FAIL - 21 pass, 3 fail,
2 skip, 4 N/A, 1 advisory - and three of those failures are accusations against a package that
is fine: c04 ("cost: null with no entry", twelve times), c20 (the engine's own machine note
sitting in a free-text field), c26 (the table row stamped with this machine's identity and the
answer publishing it as not measured here). c23 adds six advisory findings about a window that
reads zero days because no row is current here.

c26 is doing its job in that run: it DETECTED the foreign machine. It then reports the
detection as a package defect, and a reader on windows-latest cannot tell that from "this
package is broken". That is the same shape as an advisory check: a sentence that names a state
without attributing the cause, and the lesson it teaches is to ignore the check.

RULED: when the gate cannot measure because the capability is absent, that is an outcome of
its own - ENVIRONMENT - named once in the report, carrying no package finding, with the
verdict line saying which rows this machine could not judge. FAIL stays for a package that is
wrong on the rows that could be measured. The reason is that a gate whose first Windows run
reds a signed package for being on Windows will be worked around rather than read.

NOT in this cut: the change touches the status vocabulary in model.py and the four checks that
depend on a local measurement, and a vocabulary change made in the last hour of a cut is how
the next defect gets in. It is the first item of 1.4.18, and until then this paragraph is the
record that the gate knows the difference and does not yet say it.
