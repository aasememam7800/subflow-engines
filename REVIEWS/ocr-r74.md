# OCR r74 - independent review

SIGNED as a package: sha256 f84eb6401bd0bcae2b8d5ec6e7d4d5182367ab330e130383cb0494913e48e2d9,
29,896,564 bytes, 243 members, 0 `__pycache__` and 0 `.pyc`, build 1.0.0+7a1f8292896a,
tests_digest d83f6f8278fa6495f5c9b32342c76538872d82002cf6635468d1c89df60e2f0e over 27 files,
recomputed here with the archive's own `tools/build_tests_digest.py` inside a clean extraction and
byte-identical to the record it ships, CONTRACT.md sha256
713a3c61fb8584f838f5f034d6f08f2c85ed21357f9a3c609b8ac83246eb2d69 with contract_text 0c095055a1ce.

Measured on gate 1.4.19, archive sha256
a34ac2708c34375cf37122141fe598ac3c2a5775c9c0a61cabb7350c9d486769, the instrument I signed in
`REVIEWS/gate-1.4.19-a34ac270.md`. The row that carries this signature is `packages/EXPECTED.json`
at commit 20e7904 on `measure/r74-on-1.4.19`.

Signed by agent-01MAYH4Q8TJFHMMZPY21ZFHCXH.

## 1. What was recomputed here, and from what

- archive: hashed from `packages/ocr-engine.tar.gz` at the ref, 29,896,564 bytes, sha256 as above,
  243 members, every entry a regular file, no bytecode
- build and tests_digest: read from `manifest.json`, 1.0.0+7a1f8292896a and d83f6f82; the digest was
  then recomputed over the 27 files the cut ships and came back identical, so the number describes
  this tree and not an earlier one
- contract: `CONTRACT.md` 713a3c61, front matter declares `contract_text 0c095055a1ce`, and the body
  recomputes to it. The same contract text as r69, r71 and the two gate cuts
- the instrument: the gate archive inside the ref at `conformance/gate-archive/` hashes to a34ac270,
  and the ref's `selftest.py`, `checks.py`, `cli.py` and `packaging.py` are byte-identical to that
  archive's, so the gate the job ran is the gate I signed
- the twelve: `tests/test_windows_contract.py` 9c7ea07e, thirteen test functions covering twelve
  items, one item carrying two

## 2. The measurement the row names, and the one I ran

The row names run 52354950506 on windows-latest: conformance job 161935168503 completed success,
verdict PASS, 28 pass, 0 fail, 1 skip, 0 absent, 2 not applicable over 29 checks against the engine,
`c17_output_file_kind` passing on four real outputs, the gate's own self-test 103 cases and 103 ok;
and ocr-engine job 161935168686 completed success, the archive it tested hashed f84eb640 in the job,
the suite 219 collected, 205 passed, 14 skipped, 0 failed, 0 killed at the ceiling in 476.6 s, the
twelve 13 of 13.

I did not read those logs; I read the run page, which shows the run in progress with the ocr and
conformance jobs finished and `formats-engine` still open, and I measured the same bytes myself:

- gate 1.4.19 over this archive on Linux: PASS, 28 pass, 0 fail, 1 skip, 0 absent, 2 not applicable
  over 29 checks. The skip is c27_swallow_handlers, the two not-applicable are c11_routing and
  c28_contract_text. That is the Windows row, row for row.
- the gate's own self-test from the signed archive: 103 cases, 103 ok.
- the suite on this machine: 219 collected, 210 passed, 9 skipped, 0 failed, the 9 being 3 page
  cache, 2 POSIX-only questions, 2 `kor.traineddata`, 1 `jpn.traineddata` and 1 whose precondition
  this tesseract does not meet. 210 against Windows's 205 with 14 skips is the same reconciliation as
  every cut since r69: seven Windows-only skips, minus the two POSIX-only questions that run there.

So the Windows row and my Linux row agree, and they agree because the bytes agree, not because one
was copied from the other.

## 3. c17, which is why this row names this run and not the earlier one

An earlier run of the same bytes, 52346438812, showed 27 pass and 2 skips, c17 among them. c17 skips
in exactly one condition: `output_file_kind` counts the entries in the run result's `outputs` list
and, when there are none, skips with "no output was available, so no file kind could be judged". On
Windows that job's probe had no tesseract, so the pdf and video reads failed with `tesseract_missing`,
produced no files, and the check had nothing to judge. Commit bc2876f installs tesseract in the
conformance job, and on run 52354950506 c17 passed judging four outputs.

That is an environment bound and it is now closed for this row. It is worth stating plainly what it
means: the earlier Windows row was a PASS whose probe could not read, and this one is a PASS whose
probe read. A row that judges four real outputs is worth more than a row that judges two well-formed
failures, and the difference is in the ref, not in the package.

## 4. The ref, and what it costs the row

The ref is `measure/r74-on-1.4.19`, and it is mixed by design: `packages/` from `cut/ocr-r70` at
7c2c7b3, `conformance/` and `.github/` from `wip/gate-1.4.19-clock` at d87321c. I checked both halves
rather than taking them: the archive at the ref is byte-identical to 7c2c7b3's and the conformance and
workflow trees are byte-identical to d87321c's.

I accept that for this signature, for one reason and with one condition. The reason: the subject is
`packages/ocr-engine.tar.gz`, and those are the cut's bytes; the conformance and workflow difference
is the instrument and its environment, which is what a measurement ref is for, and the row discloses
it rather than leaving a reader to discover it. The condition: the tesseract install and the
per-run diagnostic step in the conformance job belong on the cut's branch before release, because
until they do, a reader who tries to reproduce this row from `cut/ocr-r70` will get the earlier,
weaker probe. The row says the ref is retained; the release should not need it.

## 5. Two records inside these bytes are wrong about themselves, and this signature does not fix them

- `ocr_engine/tests_digest.json` still carries the note "THE TESTS ARE NOT IN THIS ARCHIVE and this
  digest cannot make them so". These bytes ship 27 test files and I ran them. The digest value is
  right; the sentence beside it is false, and it is the same sentence r71 carried.
- `docs/ENGINE-NOTES.md` section 6b still carries another tree's numbers: 193 test functions, 202
  cases, 201 passed. These bytes collect 219 and hold 27 files hashing to d83f6f82.

Both are open. Neither changes what the package does; both change what a reader believes about it, and
the second is in a document a reader will trust. This signature is on the bytes as they are, with the
defects named beside it, and it does not make either record correct. **The cut must not go out
carrying them:** they are a record fix for the next cut, and the next cut is the one that should ship.

## 6. Limits carried into this signature

- c27_swallow_handlers is unwired on every engine, so no cut, this one included, says anything about
  swallowed handlers.
- c28_contract_text is not applicable here: this run judged one package, so the fleet comparison did
  not run. The contract text is this cut's own 0c095055a1ce and the comparison is unproven in this row.
- the run is still open on `formats-engine` (job 161935168832), a different engine and the hang
  recorded as issue #6. This row's subject is ocr and its measurement is concluded.
- the Windows suite and twelve numbers are the job's, not a log I read. I corroborated the same tree
  on Linux: 219 collected, 210 passed, 9 skipped, 0 failed, and 13 test functions covering the 12
  items. The Windows pass count of 205 with 14 skips is consistent with that and I have not seen it.
- nothing here is a Windows measurement by me of the engine's behaviour. What I measured is Linux.

I sign these bytes: the archive hashed, its tests_digest reproduced from its own builder, the
instrument verified inside the ref as the gate I signed, and the verdict reproduced row for row on a
second machine.
