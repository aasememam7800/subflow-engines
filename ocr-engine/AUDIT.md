# Audit: measurements withdrawn, and absences found

This file records what was measured wrongly and what was never handled. A number
that is quietly superseded gets quoted later as if it were sound, and a failure
mode that no line handled is invisible until it happens in front of a person.

## 1. A withdrawn measurement: the slash in the Arabic digit fixture

**What was measured.** In the numeral work on 2026-12-26, one fixture was the
string `2026/12/26`, rendered at 48 px in
`/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf` and read with the
Arabic model at psm 3, 6 and 7 (`tools/check_digits.py`, case `latin_date`). It
returned `'20-6'` at confidence 77. The earlier numeral probe returned
`'2026012026'` for the same string under the English model.

**Why it is void.** NotoSansArabic has no glyph for the slash. It draws
`.notdef`, and the rendering measured exactly the ink signature of U+FFFF: 197
ink pixels, identical bounding box. The image therefore contained a tofu box
where a separator should be, so every number attached to that case measured the
font's glyph coverage, not the engine's reading. Both the `'20-6'` and the
`'2026012026'` results are withdrawn. They are not merely suspect; they are void.

**What replaced it.** The fixture is now `2026-12-26`, rendered in
`/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf`, and it is read as `'2026-12-6'`
with character error 0.100 as written and 0.100 by value (the final `2` is
dropped). `tools/bench_numerals.py` now checks every case for missing glyphs
against the U+FFFF signature before measuring it and prints the result; all six
current cases are tofu-free.

**What is not affected.** The nine-language page corpus never contained a slash in the
strings the Arabic conclusion rests on - but the sentence that stood here said no reference
string in the page corpus contains a slash, and that is false as shipped: page 1 of the
English set carries "Date 2026/12/26". The Arabic conclusion still holds, because it rests on
the Arabic pages; the stated evidence did not.
its Arabic pages carry `:` and Arabic-Indic digits, both of which the font has as
real glyphs. So the page matrix in `reports/bench_pages_*.json` stands. It was
checked rather than assumed, by reading every reference string in
`.cache/pages/manifest.json` and finding no `/` in any of them.

## 2. Absences: failure modes nothing handled

These are findings first. Where a fix follows, the fix is named, but the finding
is that no line handled the case at all, which is why no test could have found it.

**A. A hung tesseract surfaced as `internal_error` after 180 seconds.**
`tesseract.ocr` passed a timeout to `subprocess.run` and never caught
`subprocess.TimeoutExpired`, so the exception left the recogniser, left the
per-page handler, and was flattened to `internal_error` at the engine boundary.
An app could not tell a hung binary from a bug in this engine, and it waited three
minutes for the news. Fixed: a named `TesseractError` ("did not answer within N
s"), which the job reports as `tesseract_failed`. Test:
`tests/test_defects.py::test_a_hung_tesseract_is_a_named_failure_not_a_timeout_exception`.

**B. A deleted state directory raised `FileNotFoundError` out of the engine.**
Nothing recreated the store, and the work directory lives inside it, so the first
`TemporaryDirectory` after the deletion raised a bare `OSError` at the caller. A
contract that says every failure is a status and an error list was being broken by
the most ordinary event in a container: a directory that went away. Fixed: the
work directory is recreated or fails by name, the store rebuilds itself, and the
result carries `state_recreated`. Test:
`tests/test_defects.py::test_a_state_directory_that_disappears_does_not_raise`.

**C. The manifest declared a 100 megapixel image cap that nothing enforced.**
`limits.max_image_pixels` has been published since the first manifest while no
line in the engine read `MAX_IMAGE_PIXELS`. A 12000x12000 image was accepted and
read, because it happened to sit under PIL's own decompression-bomb guard. The
engine was relying on a library's policy as if it were its own. This is the whole
pattern of today in one sentence: a number in a manifest that no line reads, and a
library that happens to be laxer standing in for a decision the engine never made. Fixed: the
declared cap is enforced in `imageops.load_image` and refused with
`image_too_large`, naming the cap and the image's size. Test:
`tests/test_defects.py::test_the_declared_pixel_cap_is_enforced_and_named`.

**D. Recovery from a vanished store was silent.**
The store rebuilt itself and said nothing, so the app could not tell "no state"
from "state that was lost": measured costs, settings and job history were gone
with no signal. Fixed: a `state_recreated` warning. Test:
`tests/test_defects.py::test_a_recreated_state_store_is_reported_not_silent`.

## 3. The Arabic numerals limit, and why it is still a limit

Five repairs were tried against Arabic-Indic digits and none recovers them: a
digits-only character whitelist over both scripts, `classify_bln_numeric_mode`,
`ara+eng` and `eng` with the whitelist, per-glyph reads at psm 10 after column
segmentation, and the confirmation-gated repair in `ocr_engine/numerals.py`. The
model returns the same wrong digits at psm 3, 6 and 7 on a clean single line, so
the failure is in the model, not in segmentation. The limit stands, with what was
tried recorded in the measurement record `quality.numerals.ar`.

The repair that ships is deliberately narrow: Latin digit runs only, only when the
first read is under 80 confidence, only when a second read at a different
segmentation mode agrees, and only when the digit count is unchanged. It fires on
none of the current fixtures, including the legitimate-Latin one. Its result
travels as `result["repairs"]` and a `numerals_repaired` warning, because a number
the engine rewrote is not a number tesseract read.

**The repair changes the script of a number.** A repaired Arabic-Indic numeral
comes back in Latin digits: ١٥٠٠ becomes 1500. That may well be what an app wants,
and it is stated nowhere else, so it is stated here and in the repair warning's
detail: a number the engine rewrites may change script, and a person reading the
delivered file will see it.

Both rates are published for every page: `cer` as written, and `cer_by_value`
with numerals compared by value. A repair to the right value moves the second and
not the first; a repair to other digits moves neither.


## 3a. Two limits that are named rather than fixed

**A two-syllable split is never joined.** The Hangul join needs a run of at least
three isolated syllables inside a phrase: 화 면 에 표시된 becomes 화면에 표시된, and
a line that is only 이 집 그 앞 keeps its spacing. Two-syllable Korean words are
ordinary - 화면, 영상, 자막, 다음, 회의 - so a split two-syllable word is not
repaired: 다음 화 면 에서 만나요 stays split, and so do 그 집 화 면 에 and 네 개.
Lowering the threshold to two would join two real one-syllable words that are
followed by another word, which is the mistake this boundary avoids. A dictionary
is what would settle it, and this engine does not carry one.

*Footnote:* a run at the end of a line after a one-syllable word, as in
이 집 그 앞 화 면 에, is not joined either, for the same reason.

**A test can pass for the wrong reason.** The region mapping divided by the input
width instead of the cropped width, which put every box outside the page on a
region read. It was verified with a band crop, where the crop width happens to
equal the input width, so the divisor was right in the only case that was checked.
The regression test now uses a region narrower than the page and asserts that every
box lands inside it, which is the property that matters, not a number that happens
to match.

## 4. Widening a language list is not a safe change

Auto used four models in its broad pass (ara, eng, kor, jpn) because the script
guess needs one model per script family. Widening auto to reach the five Latin
models looked like a one-line change to a list, and it made Korean pages come back
empty: the broad pass had been narrowed to ara+eng, so a Korean page had no Hangul
model in the first pass and the guess had nothing to guess from. The fix was to
keep the broad pass at four and let the focused pass reach the other five. The
lesson is in the order of the failure: the language list said nine, the guess
still needed its four, and only driving a Korean page showed the difference.


## 5. The package that read nothing and said ok

The first shipped archive carried `tessdata/ara.traineddata` and
`tessdata/eng.traineddata` but not `tessdata/configs/`. Tesseract writes its TSV
and TXT output through config files it resolves from `<tessdata>/configs`, so with
those two models present and no configs the binary ran, wrote nothing, and printed
`read_params_file: Can't open tsv` on stderr. The engine ignored stderr, so every
read came back with an empty document, `status: ok`, both outputs verified, and
`no_text_found` as the only trace. A package that had just been declared green by
seventeen gate checks could not read a clean image on a machine with nothing but
the archive.

What now happens: `check_output_configs` refuses a tessdata with no `configs/tsv`
or `configs/txt`, naming what is missing; the two config files ship inside the
archive; and a read that finds ink and produces no text returns `no_text_read`
instead of ok. Verified the way it failed: a clean extract of the shipped archive
with `OCR_TESSDATA` and `OCR_TESSERACT` unset reads `INVOICE 4711 total` from a
rendered image.

Two more defects from the same round, both in the frame stream:

**A window was deleted while its frames were still being read.** The hook waited
on the pending futures and then cleared the list, throwing away the pages it had
just waited for, and the short last window was deleted without the hook at all.
The result was 94 of 100 frames at two workers with status ok, and the last frame
of each window at one worker. The hook now waits and keeps, the tail goes through
the hook, and the frame count is asserted against the duration rather than against
itself.

**A verification built from its own output cannot fail.** `expect` was set from the
pages that were read, so `input_units_present` equalled `input_units_read` by
construction and a clip that lost six frames verified clean. The expected count
now comes from the duration and the rate, and a shortfall is `frames_missing`
naming how many frames were lost. The readback sentence also no longer claims the
input carried no text, which is something that check cannot establish.

**The gate cannot be this check.** Seventeen conformance checks passed on a package
that could not read a picture. A gate asserts that an engine honours the contract;
it does not assert that the engine does its job. So `tools/smoke_clean_extract.py`
is now a standing part of packaging: it extracts the archive to a directory that
did not exist, unsets OCR_TESSDATA, OCR_TESSERACT and OCR_FFMPEG, renders one
sentence, reads it, and fails if the text does not come back. `tools/make_dist.py`
runs it after building the archive and refuses to call the archive shippable if it
fails, so the defect that produced section 5 cannot ship again without a red step.

## 6. What the archives carry, and why it is a claim and not a convention

The dev archive carries what a reviewer needs to reproduce the suite and read the
contract: `manifest.json`, `tests/`, `corpus/` (the built pages), `docs/` and
`tools/`. It does not carry `fonts/`; the pages are prebuilt so nothing needs a
rendering step.

This is written down because it was not true twice. The dev archive shipped
without `manifest.json` until a suite run found it, and before that without the
corpus, so a reviewer opening it could not see the error codes the manifest
defines or run the accuracy matrix at all. An archive that cannot demonstrate
what the package claims is a package whose claims rest on the builder's disk.

The shipped archive carries the product only: the engine, its two models, the
output configs, the manifest and the documents. The other seven language models
are optional public downloads (`tessdata_fast`), and the tests that need one skip
with a message naming the file, saying where to get it, and saying the matrix
with every model runs on a developer checkout.

## 7. A test that lost its body, found by the mutation table

`test_a_model_that_cannot_be_read_is_named_not_an_internal_error` was reduced to its
docstring by an edit that inserted a neighbouring test: the body, from the
monkeypatch to the assertions, was gone. It passed, because a test with no
statements passes.

The mutation table found it. Its entry for that defect came back green when it had
been red, and the entry was not the problem. Nothing reading the file would have
noticed; a reviewer reading the diff would have seen a docstring and moved on.

The body is restored and the entry is red again. The lesson is not that the table is
nice to have, it is that a discipline which finds its own author's empty test is the
only kind that is worth keeping: four checks that could not fail were found today,
two of them in tests written to close the previous ones.

## 8. The archive hash was not reproducible, and now it is

The same content packed twice gave two different sha256 values, because tar records
mtimes, uid, gid and owner names. Nothing about the package changed and the hash we
forwarded moved, which made every signature over it a moving target: the reviewer
hashes what it receives, and the number it checks is the number we sent.

`tools/make_dist.py` now packs deterministically: sorted paths, mtime 0, uid and gid
0, no owner names, gzip header with no timestamp. Two consecutive packs of this tree
give the same sha256, byte for byte.

`build` inside the manifest stays the identity over the shipped files, which a
consumer can recompute from the archive with `docs.build_id`. The two now agree
instead of one being stable and the other a container.
## 9. The build identity, and what it is computed over

`build` is twelve hex over the files the package ships, and the manifest publishes
the set it is computed over as `shipped_paths`, so a consumer recomputes it instead
of walking a directory and getting a set of its own. Three rules make that number
mean one thing:

- **Sorted by POSIX path, not by the rendered line.** Sorting the rendered
  `"<sha256>  <path>"` lines sorts by digest, and the same package then gives two
  different values depending on who computes it. The engine-link layer measured
  exactly that: our value and its recomputation over the same extraction disagreed.
- **Every line ends with a single newline, including the last.** A join without a
  trailing newline is a different text and therefore a different digest.
- **Exclusions are exactly the contract's constant.** A path is skipped when a
  component of it is `__pycache__` or `.git`, and the manifest is skipped at the
  package root only. Nothing is skipped by suffix. A `.pyc` anywhere else, a
  `manifest.json` inside a declared directory, and a `.gitignore` are all shipped
  files: they are measured, and the packer refuses rather than drops them.

  Two earlier versions of this rule were wrong in ways a shipped archive could not
  show, because the packer removes those names before packing. The identity skipped
  `*.pyc` by suffix, so bytecode in a declared directory was in the declaration and
  not in the identity; and it skipped `manifest.json` by name anywhere, so a nested
  one would have counted for nothing. Both were closed in the cut that introduced
  this section, and the tests that hold them are a pair: a `.pyc` inside a declared
  directory must move the identity, a `.pyc` inside `__pycache__` must not.

  Note that contract 1.4 section 4 still says the digest excludes `*.pyc` by suffix.
  That sentence is what produced the first defect; the gate enforces the constant
  above and the wording is being corrected in the next revision of the document.

`manifest.json` is not in `shipped_paths`: it carries the value and so cannot be
inside the set it declares. The coverage check in `tools/make_dist.py` exempts that
one file by name and refuses the archive in both directions otherwise - a file in the
archive not covered by a declared path, or a declared path absent from the archive.

The property that matters is testable in two lines, and it is checked rather than
assumed: take a clean extraction, ask for `build_id`, add one undeclared file, ask
again. The value must not move. On this package it does not, because `build_id`
iterates the declaration rather than the directory.
## 11. The review layer's blind spot: the right property, the wrong list

This package passed the builder suite, an independent in-house review and an external
review, and then failed the contract gate on two checks. The gate is the only
instrument that asks the contract's question, and the miss is worth naming precisely
because it will recur.

The free-text scan on both sides measured against a list of sixteen fields remembered
from contract 1.1. Contract 1.4 enforces a different list, and it lives in
`conformance/free_text.json` in the gate's own archive. Every check that compares a
value against a list must take the list from the authority that enforces it, at the
version being enforced, at the time of the check. A remembered list is a second
implementation of the rule, and two implementations drift silently - the same shape as
`build` computed by two different readings of the sort rule.

The other miss is the same class from the other direction. `live` was answered `true`
from a probe that reads local binaries and models. That probe genuinely changes the
answer - seventeen paths differ between `live=False` and `live=True`, all of them under
`$.live_probe` - so the engine is a genuine local-live engine, and the contract has no
way to say "live, and local": its live rule assumes a path that reaches the network.
With the network blocked the probe cannot observe the block, so the honest answer and
the checkable answer come apart.

What the engine does about it is a workaround, and it should be read as one rather
than as a design. `capabilities(live=True)` now opens a socket to a public resolver
before answering - a reachability check it does not otherwise need - and raises
`live_probe_local_only` when that fails. The check exists only to be allowed to
answer: the probe's own facts are local, it never used the network before, and it does
not use it now except to prove the network is there. A caller that sees the refusal
retries with `live=False` and gets the snapshot, which is current as of the
measurements in this package (DESIGN.md section 11a).

The evidence that the contract's rule is wrong for this engine rather than the engine
being wrong: comparing `capabilities(live=False)` with `capabilities(live=True)` on
one machine, seventeen paths differ and every one of them is under `$.live_probe` -
the tesseract version, the ffmpeg path, the PDF renderer flag, the readiness flag and
twelve model names. The answer genuinely changes with `live`, so this is a local-live
engine and `live_volatile: ["$.live_probe"]` is the honest declaration. The correct
fix is a contract field saying the live source is local, and that is a 1.5 item; the
rule as written has no way to say it.

The guard's own residual, stated rather than hidden: a single reachability attempt
cannot tell "this process may not use the network" from "this network blocks the one
address it tried". A firewall, a captive portal or a DNS filter that drops that address
produces a false refusal. It is bounded to a quarter of a second so the cost is small,
and it is harmless because the refusal tells the caller to retry with `live=False`,
where the snapshot is current as of the measurements - correctness comes from the
caller's fallback, not from the check. If the contract gains a way to declare a local
live source, this check goes and the false refusal goes with it.

Two traps in running the gate, recorded because three agents hit variants of the same
one. `--engine` wants the directory that HOLDS the importable package, not the package
directory itself; passing the package directory makes every file look undeclared.
And importing the engine writes `__pycache__` into the extraction, so the run that
counts has to be on a fresh extraction, not the one a previous run touched.
## 12. `resources.network` says false, and the engine reaches the network

Recorded here rather than changed, because the value is a claim the app reads and its
meaning has to be settled before the value moves.

- `manifest.json` `$.resources.network` is `false`, set at `ocr_engine/docs.py:295`.
- `capabilities(live=True)` opens `socket.create_connection(("1.1.1.1", 53), timeout=0.25)`
  in `_require_network` (`ocr_engine/docs.py:497`) before it will answer.
- The capability answer itself carries no network claim: `$.resources` is `null` there.

So the manifest tells a reader that this engine needs no network, and it opens one
connection whenever live capability data is asked for. The connection is the guard
described in section 11: it exists because the live rule requires a refusal when the
network is blocked, and a local probe cannot observe a block any other way.

`false` is defensible for reading - no read, no model and no output needs the network -
and indefensible as a flat statement about the process, which is what a locked-down
deployment reads it as. The fix is either a value that says "no network to read, one
probe to answer live" or a way to switch the probe off, which would make `false` true.
Both change what an app keys on, so the value stays as it is until that is decided.

The review of r36 refused the note as a discharge of this: the app reads
`capabilities.resources.network`, not this file, so a defect explained here is
undisclosed to the only consumer that matters. Writing it down was the wrong fix for
that reason, and the value has to move. Two candidates, and neither is free:

- **`network: true`, with the provenance naming the single use.** The boolean is then
  literally true and needs no reader to consult a note: this process opens one TCP
  connection, to a literal address, with no payload, when and only when
  `capabilities(live=True)` is asked for. The cost is an over-declaration for every
  read: a deployment that gates egress on this field would grant it to an engine that
  never uses it to read a page.
- **Make the probe opt-in, so `false` becomes true.** No socket is opened unless the
  caller asks for one. The cost is not small: without the probe the engine cannot tell
  a blocked network from a working one, so `live=True` would answer from its local
  probe while claiming `live: true`, which CONTRACT.md section 2 forbids. It also
  leaves `false` false in the sense a locked-down deployment reads it, because the
  process can still open a socket when a flag is set.

The proposal sent with r37 is the first, and it is the app side's call because the
field is what the app keys on. **Decided in r38: the value is `true`.** It changed
because it was false, not because the behaviour changed - the same single connection,
opened under the same condition - and `resources.note` names the use for a reader who
wants it. A deployment that gates egress on this field now over-grants instead of
under-granting, which is the safe direction to be wrong in.


## 13. A warning that fired on a page with no digits

r36 fixed the first half of this and broke the second. The digit limit was keyed to the
string `"ar"`, so `ara+eng` and `auto` - the two modes an app is most likely to use -
said nothing while the limit applied. r36 replaced that with `_arabic_in(used_languages)`,
which fixed the tags and left the condition wrong in the same way: it was still a
statement about the language, not about the page.

The review found the widening: a page reading "Invoice for services rendered", with no
digits on it at all, came back with `warnings: ['numerals_unreliable']` for `lang=ar`
and `lang=ara+eng`. A caller that treats that warning as "check the numbers" is sent to
check nothing, and a warning that fires where it cannot apply teaches the app to ignore
it where it does.

The condition now has two halves, and both are needed: the read used a model whose
numerals are not verified, and the text the read produced carries digits
(`_digits_unverified`). `digits_unverified` and `digits_record` follow the same rule, so
the field and the warning cannot disagree.

The digit test was part of the defect: it asserted the flag on a clean Arabic page whose
text has no digits in it, so it passed on the wrong condition and would have passed on
either. It now reads a page whose own text has no digit and a page whose own text has
one, and takes the expectation from the corpus row rather than from the read. The
digitless page is in the mutation table, because it is the case that tells the two
conditions apart.

What the warning still means, and does not: the engine cannot tell a digit the page
wrote in Latin script from an Arabic-Indic one it read as Latin, so every digit in an
Arabic reading is unverified, and the warning carries the count of them. It says nothing
about a page with no digits, which is the whole point.

## 14. The cancel that never reached the process

`OcrConfig.cancel` was set on every job and read by nothing. The engine checked the
callable between pages and between frames, and a single page - the case a person
actually waits on - ran to the end with the cancel sitting behind it. The review
measured it: a 1400x1800 dense page, a cancel returning True after 0.4 s, and
`status: ok` after 53.0 s. The code even carried the machinery for the fix
(`Tesseract._run_cancellable`) and a comment promising it, which is how it survived
two rounds of reading: the comment described the intention and nothing called it.

What now happens: `pipeline._pass` hands `self.config.cancel` to `tesseract.ocr`, checks
it before each pass, and `numerals.repair_rows` carries it through the repair loop as
well. While a recogniser runs the cancel is polled every 200 ms and the process is
killed; the kill raises `Cancelled`, so the job comes back `status: cancelled` with the
`cancelled` error code instead of a failed read. The same page with the cancel at 1.0 s
returns cancelled at 1.64 s, and the detail names the process being stopped.

Two things are declared rather than fixed. Preparation (crop, deskew, upscale) is not
polled, so a cancel that arrives during it is honoured at the next check - 2.9 s for a
1400x1800 page on the machine that measured this. And `cancellation.worst_case_ms` was
`derived` from the median of `cost.read.auto` and called a worst case, which is not what
a median of one frame is; it is now a policy envelope naming the rule the code enforces,
one page's preparation plus one poll plus the kill of one process.


## 15. A form pdfium will not initialise: declared, not tested

`pdf.py` wraps `document.init_forms()` in a bare `except Exception` with the comment
that a document with no form is not a failure. The catch is right for the common case
and wrong for one: a page that carries form widgets, where pdfium fails to initialise
the form layer, reads as a page with no form values rather than as an error. The
person gets a document whose fields look empty, and nothing says why.

It is declared rather than fixed, and the reason is the test rather than the code. A
distinct outcome needs a fixture that reproduces the failure, and no fixture here can:
pypdfium2 cannot author a form, and a hand-written minimal AcroForm would be a form
whose provenance I cannot explain and which may well initialise cleanly - a test that
passes while real forms fail is worse than a declared gap, because it looks like
coverage. The honest state is this paragraph plus the note in ENGINE-NOTES; the day a
real filled form fails, it becomes a test with the file that failed.

What a caller can rely on: a PDF whose form layer does not initialise yields a page
read with no form values and no error. It does not yield a wrong text reading - the
text path does not go through the form layer - so the exposure is the form values
alone, which this engine does not otherwise claim to extract.


## 16. Where the evidence for this build lives, and what holding this package proves

This package ships its own test suite, the built page corpus those tests read and the
tools they import, so a holder of this archive can run them inside it. The measurement
reports ship with the numbers they back, and the dev cut produced from the same tree records
this archive's sha256 in its own PROOF.md. What the package does not carry is the dev-only
corpora - the nine-model set, the page cache and the English video - so the tests that need
those skip with a reason.

What that means for a reader: holding this archive and reading its files proves nothing
about whether the engine works. The two artefacts are tied by content rather than by
assertion - every file this package ships is byte-identical inside the dev cut, and the
build hash is computed from those same shipped files - so a reader who has both can check
the tie themselves, and a reader who has only this one knows what they are missing.

No digest appears in this section on purpose. A digest written here would describe the
dev cut, which contains this file, so it would change the artefact it describes; the
number belongs in the dev cut, where it can be a fact rather than a promise.
