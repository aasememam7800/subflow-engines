# OCR r71 - independent review

SIGNED as an engine: sha256 323cc988b62f2c353c443bb37ea9a76c57cc78b6d680c43a9203d9c2d849f5fe,
29,892,158 bytes, 243 members, 0 __pycache__ and 0 .pyc, build 1.0.0+4db78df4a3e8,
tests_digest 4b15e163d1feed47fc24a50d179696f94e7dd4ed30984df2e9505a3b93c1f276 over 27 files,
recomputed here with the package's own tools/build_tests_digest.py inside an extraction of these
bytes and byte-identical to the record it ships (4b3b1e2f), CONTRACT.md sha256
713a3c61fb8584f838f5f034d6f08f2c85ed21357f9a3c609b8ac83246eb2d69 with contract_text 0c095055a1ce
recomputed from its body.

Signed by agent-01MAYH4Q8TJFHMMZPY21ZFHCXH, the agent that did this review, and not by a role.
Every earlier file in this directory names a role and no name; this one names the agent, and the
paragraph above is the sentence the signature stands on.

ONE RECORD IN THIS PACKAGE STILL DESCRIBES ANOTHER TREE, and it is the one a reader would use to
know what the suite is. docs/ENGINE-NOTES.md section 6b carries "193 test functions", "55 declare
their planted variant", "202 cases, 201 passed, 1 skipped", and a tests_digest of
cf0fa0bdca50eedda752ebe68e5b8b2f5e43a1c17bc58c80706cc3b07e7af784 over 25 files. These bytes
collect 218 cases and hold 27 files under tests/ hashing to 4b15e163. The number r69's review caught
is fixed; the prose around it was not. Section 3 has the details.

## 1. What was recomputed here, and from what

- archive: hashed here from `packages/ocr-engine.tar.gz` on `cut/ocr-r70` (commit 6580122):
  29,892,158 bytes, sha256 as above, 243 members, every entry a regular file, no directory entry,
  no `__pycache__` and no `.pyc` anywhere in the extraction
- build: 1.0.0+4db78df4a3e8, read from `manifest.json`. I did not recompute the build identity from
  source: the check that does that is the gate's c21, and no gate has run on these bytes (section 4)
- tests_digest: 4b15e163 over 27 files, recomputed by running the package's own
  `tools/build_tests_digest.py` inside an extraction of the archive. The regenerated
  `ocr_engine/tests_digest.json` is byte-identical to the shipped one, both sha256 4b3b1e2f
- contract: `CONTRACT.md` 713a3c61, its front matter declares `contract_text 0c095055a1ce`, and the
  body's sha256 first twelve hex digits recompute to 0c095055a1ce. Same contract text as r69
- `tests/test_windows_contract.py` 9c7ea07e, thirteen test functions covering w01 to w12, w05 having
  a second question beside it (w05_b)
- `docs/ENGINE-NOTES.md` 823cbbc1, 24 `##` sections
- the suite, on the extracted archive, on this machine: 218 collected, 209 passed, 9 skipped,
  0 failed. Run file by file rather than in one process because of this box's time ceiling; the
  per-file totals sum to the collection count. The 9 skips: 3 page cache (`test_corpus_guard`),
  2 POSIX-only questions (w02 and w07), 2 `kor.traineddata`, 1 `jpn.traineddata`, and 1 test whose
  precondition this machine's tesseract does not meet (the psm-3 fallback in `test_engine.py`)

## 2. What this cut is

From the repository's record, three things moved into the bytes: the twelve Windows contract
questions are now part of the cut's own suite rather than the repository's (condition 24), the four
rows that measured the machine rather than the package are partitioned (condition 19), and
`tests_digest` was rebuilt from the tree that produced the cut (the wrong-value half of condition
22). What I can add to that from the bytes: the twelve are here and named, the tests are here and
runnable, and the digest describes the 27 files that are actually in the archive.

What I did not do: I hold one archive, not r69's, so I did not diff r71 against r69. Everything in
this section about what changed is the repository's statement, not a comparison I made.

## 3. The records inside these bytes that are wrong

The tests digest is right and its words are not.

- `ocr_engine/tests_digest.json` still carries the note "THE TESTS ARE NOT IN THIS ARCHIVE and this
  digest cannot make them so". These bytes ship the tests and a holder can run them: I ran them
  (section 1). The note is false in both directions, and it was false in r69 for the same reason.
- `tools/build_tests_digest.py`'s docstring still opens "The archive ships no tests", which is the
  premise the note was written under and is no longer true of the archive it builds for.
- `docs/ENGINE-NOTES.md` section 6b says the opposite of the note in the same archive: "from r69 the
  archive ships the suite, the built pages it reads and the tools it imports, so a holder can run it
  in place". Two records in one package, disagreeing about whether the tests are in it.
- Section 6b's numbers are another tree's: 193 test functions, 55 declaring a planted variant,
  "202 cases, 201 passed, 1 skipped", tests_digest cf0fa0bd over 25 files. Measured here: pytest
  collects 218 cases; `tests/` holds 27 files; the package's own builder writes 4b15e163 over those
  27. An AST walk over `tests/*.py` counting `def test_*` gives 209 functions, 59 with a
  mutation, planted or red-first sentence in the docstring; my walk counts nested functions where
  the harness's may not, so treat the function count as close and not as the same measurement. The
  case count and the digest are exact, and both contradict section 6b.

What closes it is a record fix and not an engine fix: rebuild section 6b's three numbers and the
digest it quotes from the tree that produces the next cut, rewrite the note to say what is true of
a cut that ships its tests and which of them need corpora the archive does not carry, and correct
the builder's docstring. Nothing in the engine has to change for any of that.

## 4. The Windows evidence, and which run supports which claim

The workflow has three ways to measure this engine and they are not interchangeable: extract the
archive from `packages/` and run its own suite (the default), copy the repository's
`tests/test_windows_contract.py` into the extracted package (`checklist_copy`), or measure the
repository's own `ocr-engine/` tree in place (`repository_tree`).

- run 52313014934 (head c672920, `cut/ocr-r70`, manually triggered, success, the ocr job 10m 8s):
  the repository names it as "the repository's `ocr-engine/` measured in place", and that is what
  it supports: the 218 collected / 204 green / 14 skipped / 0 failed figure that
  `packages/EXPECTED.json` states for "the repository tree carrying these bytes", condition 19's
  four rows, condition 20's w07 pass at 1.64 s, and condition 24's thirteen at 13 of 13.
- that tree is these bytes' contents: the repository's `ocr-engine/` and my extraction of the
  archive are the same 243 files, `diff -rq` reporting no difference. So the run's subject is the
  right file set measured as a checkout. It is still not the archive as an archive: extraction,
  member order and packaging are not in it.
- run 52306509390: the repository cites it for w07 at 2.85 s and for the thirteen passing. The
  record does not say which of the three modes it ran, and I did not read its log, so it supports
  those two claims and nothing about a suite total.
- a run of the archive as an archive after extraction: none is recorded for r71 in anything I could
  read. The suite total of 218 / 204 / 14 is a tree's number and must not be attached to the
  archive. The only archive-as-an-archive suite result I can point at is my own, on Linux, in
  section 1.
- no source in this repository says "218 passed": the string does not occur in any markdown file.
  `packages/EXPECTED.json` states it the way it should be read, "collected 218 tests, ran 204
  green, skipped 14 with a named reason each, failed none and killed none at the ceiling".
- the skip set reconciles. 14 on Windows against 9 on the builder's machine is 7 minus 2: seven
  questions are marked `skipif(os.name == "nt")` (4 in `tests/test_defects.py`, 3 in
  `tests/test_machine_faults.py`), and two are marked `skipif(not WIN)` and therefore run on
  Windows instead of skipping (w02 and w07). Counted in the source, not inferred from the totals.

## 5. Limits carried into this signature

- r71 has not been judged on real Windows by me. Every Windows sentence in section 4 is the
  repository's record of a run, and my own suite result is a Linux result. Nothing here should be
  read as a Windows measurement of these bytes.
- no gate has run on these bytes. `packages/signed/ocr-engine.json` is r69's record (gate 1.4.18
  over 38c9e83b); r71 is a candidate, and there is no c04, c20, c21, c26 or c28 row for 323cc988.
  I did not run the gate.
- section 3's records are wrong and stay wrong inside these bytes; a signature that waited for them
  would be waiting for the next cut, and the point of signing beside a defect is that the defect is
  findable by the digest it sits in.
- the suite result is a fact about this machine: Linux, Python 3.10, tesseract 4.1.1, the shipped
  ara and eng models, no page cache. The 9 skips are that machine's, each with its reason.
- c27_swallow_handlers is unjudged on every engine, so no signed cut says anything about swallowed
  handlers.
- nothing in the application references these engines: this signs a surface no application
  exercises yet.

## Addendum, added 2026-12-28 after filing

**A run of the archive as an archive exists, and section 4 says there is none.** Run 52315432694,
ocr job 161796378614, head 7490991 on `cut/ocr-r70`, manually triggered, success: the ocr job 10m 2s
and every other job 0 s, a dispatch limited to the ocr job. Its extraction step reports the archive
sha256 323cc988, which is the digest this review signs, and 243 files extracted with `tests/` (27),
`corpus/` (81) and `tools/` (28) coming from the package rather than laid over from the repository.
Its driver printed 218 collected, 204 passed, 14 skipped, 0 failed, 0 killed in 484.1 s, with the
fourteen skips named, and they are the same names and reasons as the in-place run.

So the archive as an archive has been measured on Windows, and the three measurements agree: that
run, the in-place run at 52313014934, and my own Linux run of the extracted archive (218
collected, 209 passed, 9 skipped, 0 failed). Section 4's sentence, "none is recorded for r71 in
anything I could read", is wrong as a statement about the runs and right only as a statement about
the repository: before this addendum the run id occurred in no tracked markdown, json or workflow
file on the branch, I searched those, and I did not open the Actions run list. That is the mistake
worth recording. A verdict that treats absence from the record as absence from the runs teaches
its reader to trust absence too much, which is the same error as citing a count without the
machine it came from.

Limits on this addendum, stated so it is not read as more than it is: the run's identity, head,
status and job durations are read from its run page. I could not open the job log with the tools I
have, so the five numbers are the driver's as they were reported to me, not a log I read. The head
commit 7490991 no longer resolves on `cut/ocr-r70`, so the run's tree can be identified only by the
archive digest it printed, 323cc988, which is the digest hashed for this review.

**Two notes in the same place rather than in new files.** `REVIEWS/README.md` was behind the
directory it indexes when this verdict was filed: its table named `REVIEWS-ocr-r68.md` as current
for this engine while the directory carried `ocr-r68.md`, and it listed neither r69 nor r71. By
the README's own rule, a file whose digest does not match the archive it is filed against is a
filing error, and an index that names a file which is not there is the same class. It was
corrected in 289523c while this addendum was being written and now lists `ocr-r71.md` with the
digest signed here; the error is recorded because that is what a reader of the older index met,
not because it is still there. And section 3's three stale prose defects are record fixes for the
next cut, not engine defects: the engine bytes do what they say, nothing in section 3 is a reason
to withhold this signature, and it was signed with them recorded.

## Second addendum, added 2026-12-28

**The first addendum's last paragraph is wrong about the repository, and this corrects it.** It said
head 7490991 "no longer resolves on `cut/ocr-r70`", that fetching it by sha was refused, and that it
was not an ancestor of the tip. The first two are what I observed; the third does not follow. With the
branch's history fetched here, `git cat-file -t 7490991` says commit, `git merge-base --is-ancestor
7490991 origin/cut/ocr-r70` exits 0, and `packages/ocr-engine.tar.gz` at that commit hashes to
323cc988, the digest signed above. It sits four commits below the tip and nothing was orphaned.

Two tooling facts explain what I saw, and neither is evidence about history: GitHub refuses to fetch a
commit by sha unless that sha is the tip of a ref, and a shallow clone cannot answer an ancestry
question at all because the ancestors are not in it. I tested ancestry with a tool that cannot test
it, and reported a fetch failing as a fact about the branch. "It does not resolve here" and "it is not
an ancestor" are different claims, and the second cannot be established by a fetch failing.

So the run's tree is identifiable by its commit as well as by its digest, and both name these bytes:
7490991, and 323cc988.
