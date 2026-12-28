# OCR r69 - independent review

SIGNED as an engine: sha256 38c9e83b3e4dcc99ca03d8075e6c37d2d2aee62050364c6e34acc7a9814f2244,
33,702,486 bytes, 323 members, 0 __pycache__ and 0 .pyc, build 1.0.0+fe5e13c16934,
CONTRACT.md sha256 713a3c61fb8584f838f5f034d6f08f2c85ed21357f9a3c609b8ac83246eb2d69 with
contract_text 0c095055a1ce recomputed from its body by c28's rule.

ONE RECORD IN THIS PACKAGE IS WRONG, and it is the one a reader would use to identify the tests:
`ocr_engine/tests_digest.json` and the manifest's `tests_digest.value` both carry
fbac94dbc1459bf8a15659faa85edf7d079f3499e8510b62628f1ba73854d08c over 25 files. The tests that
ship in these bytes are 26 files, and the package's own builder, run inside the archive, produces
961afca399e620b02ddd1c8aa61df8365581b1def2c0b784e9572b3fde3bbd21. Section 3 has the details.

## 1. What was recomputed here, and from what

- archive: the file I hold, hashed after reassembly from four parts: 33,702,486 bytes, sha256 as
  above, 323 members, every entry a regular file, no bytecode anywhere
- build: 1.0.0+fe5e13c16934, read from manifest.json and confirmed by the gate's c21_build_identity
- contract: CONTRACT.md sha256 713a3c61..., its front matter declares contract_text 0c095055a1ce,
  and the body's sha256 first twelve hex digits recompute to 0c095055a1ce
- the tests: 26 files under tests/, hashed here, compared against the record the package ships
  (section 3)

## 2. What this cut is

A re-cut of a number that was signed and refused. The first r69 (96156497) shipped
`reports/suite_on_archive.json` inside the archive, a report naming another archive's digest and
carrying zeros where its counts belong, while its own tool's comment said such a report belongs
beside PROOF.md and not under reports/. These bytes do not contain that file, and the docstring of
`tools/prove_suite.py` now says where the report goes and why it cannot go inside the archive it
names. Against 96156497 the diff is one member removed, one docstring, and the build and manifest
lines that follow from them: nothing under ocr_engine/ or tests/ moved between those two.

The cut also carries the c26 fix that matters for the gate: the process's installation identity
moved out of `measurement_table`, which describes the shipped record, and into the answer's own
`build_identity`. A runner whose tesseract is absent no longer makes the record describe itself
wrongly. I checked that guard by mutation rather than by reading its test: putting
`build_identity_reason` back into `measurement_table` fails
`test_a_machine_that_cannot_name_its_binary_does_not_rewrite_the_record`, and renaming the answer's
`build_identity` block fails it too.

## 3. The tests_digest record is stale, and its own tool says so

The record's fields, as shipped: value fbac94dbc1459bf8a15659faa85edf7d079f3499e8510b62628f1ba73854d08c,
file_count 25, format "sha256 over newline-joined `<sha256>  <path>` lines, two spaces", sort "whole
lines", hashed_from "tests/ in the tree this record was built in", and a note that begins "THE
TESTS ARE NOT IN THIS ARCHIVE and this digest cannot make them so".

What is in these bytes:

- tests/ holds 26 files, not 25
- `tests/test_suite_artefacts.py` ships and is not in the record at all
- `tests/conftest.py` and `tests/test_machine_faults.py` ship with different bytes than the record's
  hashes for them
- running the package's own `tools/build_tests_digest.py` inside an extraction of this archive writes
  961afca399e620b02ddd1c8aa61df8365581b1def2c0b784e9572b3fde3bbd21 over 26 files
- and the note is false for this cut in both directions: the tests ARE in the archive, and a holder
  of it CAN run them - I ran them, 204 collected, 197 passed, 7 skipped, 0 failed, with nothing
  copied in

So the tests moved between r68 and r69, in exactly those three files, and the number that was
supposed to follow them did not. Anyone who takes fbac94db as the identity of this cut's tests is
naming a set that is not here. The number to publish for these bytes is
961afca399e620b02ddd1c8aa61df8365581b1def2c0b784e9572b3fde3bbd21.

What closes it, and it is a record fix rather than an engine fix: rebuild `tests_digest.json` with
the package's own builder in the tree that produces the next cut, so the manifest's value follows
it, and let the note say what is true of a cut that ships its tests - that they are here and can be
run, and which of them need corpora the archive does not carry.

## 4. The gate it was measured on

- conformance 1.4.18, sha256 149eea5f074a5986e33868fca95983b5e1d256e095f5404fda843a607307a5b0
- three packages in one run over these digests: ocr r69 38c9e83b..., formats r63 1ffed363...,
  tts r76 81075726...: PASS, 86 pass, 0 fail, 4 skip, 0 absent, 3 not applicable over 90 checks,
  c28_contract_text PASS "3 packages ship the same text, 0c095055a1ce", zero FAIL rows
- the checks this cut was made for, on this package: c04_not_applicable PASS, c20_free_text PASS,
  c21_build_identity PASS, c26_foreign_table PASS, c28_contract_text PASS
- the four skips are c27_swallow_handlers on each engine and c17_output_file_kind on formats; the
  three not applicable are c11_routing on each engine. A skip is not a pass, and nothing in this row
  says anything about swallowed handlers.
- the run took its contract set from --contract-versions "1.4,1.3" rather than from the layer, and
  the gate says so in its own source line

## 5. Limits carried into this signature

- r69 has not been judged on real Windows. Every Windows measurement in this project is on r68's
  bytes (b62f3f94), not on these: release condition 19's four machine-measuring assertions (on
  windows-latest, run 52274679956, job 161659915319, which passed on Linux against the same package)
  and condition 20's w07. Nothing here should be read as a Windows result.
- the suite result in section 3 is a fact about the Linux machine it ran on, not about these bytes
  everywhere; 7 skips are that machine's missing models and missing page cache
- `tests_digest` is stale as described in section 3, so this signature does not certify the tests by
  that number. It certifies the engine bytes and names the number that is wrong.
- the cut's own SUITE-ON-ARCHIVE.json has a second wrong field: `extracted_files` 346 against 323
  members, because the count is taken after the run has written bytecode into the extraction. No
  PROOF claim uses it.
- c27_swallow_handlers is unjudged on every engine, so no signed cut says anything about swallowed
  handlers
- nothing in the application references these engines: this signs a surface no application exercises
  yet
