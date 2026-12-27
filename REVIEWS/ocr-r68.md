# OCR r68 - independent review

SIGNED: ocr r68, sha256 b62f3f946e91c1e216c8a907860cd3d35727aa2db14a85503b268bcb3d233b73,
24,443,266 bytes, 107 members, 0 __pycache__ and 0 .pyc, build 1.0.0+8322c2dc844c recomputed over
the 106 files under shipped_paths, contract_text cb9d5dec5674 unchanged.

This is a carry-forward from r67, and the reason is the shape of the cut rather than the size of the
diff: every file in this archive that runs is byte-identical to r67, which I signed. What changed is
the record and the build string that follows from it, plus the test tree the record points at - and
the test tree is not in the archive. So this signature certifies the archive, and names exactly what
it does not certify.

## What the bytes are

- archive: 24,443,266 bytes, three parts of 8,147,755 / 8,147,755 / 8,147,756 joined, sha256
  recomputed here
- members: 107; no __pycache__, no .pyc, walked from the archive
- build: 1.0.0+8322c2dc844c, recomputed with the gate's own tree_build over the 106 files the
  manifest's shipped_paths cover; the declared value matches
- contract_text: cb9d5dec5674, unchanged from r67
- my diff of r67 against r68: two members - manifest.json and ocr_engine/tests_digest.json. Inside
  manifest.json, two fields: build, and tests_digest.value. Nothing else in the archive moved.

## What this cut's change is, and what the bytes can say about it

The subject of r68 is a test guard for Windows: a test that chmods a directory 0555 and expects
state_unwritable, which Windows does not honour, so the run returns ok and the assertion fails. The
guard is in the test tree, and the test tree is not shipped. The archive therefore cannot show the
guard.

What it can show is which test files moved. The record carries 25 per-file sha256 lines, and
comparing r67's list with r68's:

- files: 25 in both, none added, none removed
- hashes changed on exactly two paths: tests/test_defects.py and tests/test_machine_faults.py
- the record's value recomputes from those lines with its stated sort (whole "<sha256>  <path>"
  lines, newline-joined): fbac94dbc1459bf8a15659faa85edf7d079f3499e8510b62628f1ba73854d08c, which
  is the value the manifest carries. r67's value was cf0fa0bdca50eedd...

So a holder of this archive can see WHICH test files the change is in, by path and hash, and cannot
see what changed inside them. That is the honest description of this signature: it certifies that
the shipped engine is unchanged, that the record names two files and only two, and that the record
is internally consistent. It does not certify that the guard exists or that it works. A Windows run
of this cut's suite is what would certify that, and no Windows run has yet tested a signed cut.

## The gate it was measured on

- conformance 1.4.17, sha256 80b992338657f2e49c9585783043307b42fc2fc2c68d3575d26724e7a8ef2a8b,
  278,009 bytes, 64 members
- ocr r68 on 1.4.17: PASS, 29 checks, 28 pass, 0 fail, 1 skip, 2 not applicable, 0 advisory
  - skip: c27_swallow_handlers (no pinned tool digest in the baselines)
  - not applicable: c11_routing (one engine), c28_contract_text (needs more than one package)
- counts by field: c12 190 measured envelopes over 106 files; c21 106 files recomputed, and its own
  note says "the shipped manifest.json declares build 1.0.0+8322c2dc844c, and the tree it packs
  produces exactly that"; c26 30 rows accounted 16 judged / 14 unverified publishing no cost / 0
  unreadable, with 7 published costs each behind a verified row

## Limits carried into this signature

- the guard this cut exists for is not in these bytes, and this signature does not certify it; the
  archive names the two test files that moved and their new hashes, nothing more
- Windows has run no signed OCR cut, and the guard is a Windows-only behaviour
- c28 is not applicable solo, so the fleet leg is unjudged here; the three signed cuts still carry
  three contract texts and a multi-engine 1.4.15 run fails c28 on every engine
- the suite is not a fact about this archive: the tests are not shipped, so the tests_digest is
  attribution rather than a run
- nothing in the app calls these engines yet: this signs a surface no application exercises
