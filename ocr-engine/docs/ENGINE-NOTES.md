# Engine notes: decisions that look like details and are not

Each entry here records a choice the code makes deliberately, with the reasoning,
so that a later reader does not soften it back into a defect.

## 1. Fewer than two characters counts as no text

`engine.run` reports `no_text_read` when a page carried ink and the reading holds
fewer than two non-space characters. It used to fire only on an empty string.

**What that allowed.** A page of ink with no text in it, read with the Arabic
model, came back `ok` with a single hallucinated character and two verified
outputs, while the same page read with the English model returned `no_text_read`
and no outputs. The document looked like a reading and nothing said it was not.

**Why the threshold, rather than a confidence rule.** A confidence rule makes the
decision depend on a number whose meaning changes with the language model, so
nobody can say what the guard does without running it. A count of characters is
the same on every model and every platform.

**What it costs.** A page that genuinely holds one character is now reported as
`no_text_read`. That refusal is visible, retryable and honest; a silent wrong
answer is none of those. The engine does not decide what the app should show, it
reports that it read nothing it can stand behind.

## 2. Two Arabic failures that presented the same way, and are not the same

- **The path.** On Windows a `TESSDATA_PREFIX` containing non-ASCII characters
  reaches tesseract through the process's ANSI codepage, so the directory it
  names does not exist, tesseract ignores the prefix, falls back to its build-time
  share path, and the language never loads. The engine answers that with
  `language_not_loaded`, after asking the binary itself (`--list-langs`) and after
  reading the stderr of the pass.
- **The guard.** On Linux the same symptom - `lang=ar` returning no text - had a
  different cause: the no-text guard let a single glyph through. That is fixed
  above.

They are two defects. Fixing the path does not fix a guard that accepts one
character, and fixing the guard does not make a mangled prefix load. A later
reader should not take one fix as evidence for the other.

## 3. What is not established here

The short-path and staging routes for a non-ASCII tessdata path are implemented
and unit-tested for the copy itself, and they are not exercised on Windows in this
package's own tests. The Windows runner owns that proof, with a path that really
contains non-ASCII characters.

## 4. A confident still read of something that is not text

Measured, and recorded here rather than fixed, because the fix is not a threshold.

`low_confidence_reading` fires below a mean confidence of 60. A UI screenshot
with no text in it returns `ok`, text `"1)"`, page confidence **70.0**, one line
at **70.0**, and no warnings at all. The tell is geometric, not statistical: that
single line's box spans the entire **1280x720** page. Confidence measures how
sure the recogniser is of the shapes it matched, and a crisp interface edge is a
shape it matches confidently, so this warning cannot fire on the case it exists
for.

The video path is protected where the still path is not: cues carry a second
floor. The same scrawl that gives 43 characters of dashes as a still gives `ok`
with 0 cues as a two-frame video, plus `lines_below_confidence`, `no_text_found`
and `low_confidence_reading`; a noise video gives `ok` with 0 cues and
`no_text_found`.

`short_reading` now warns when a page yields one to three characters, which
covers the smallest cases, and it does not cover a confident page-spanning
misread of a large picture. If this is ever fixed properly, the signal to use is
the one above: a line whose box covers most of the page is a deterministic tell,
and a deterministic tell is worth more here than another confidence threshold.

## 5. Why there is no short_reading warning

A warning fired when a page came back with one to three characters. Burned-in
subtitles are full of those - "No.", "42", "Go.", a score - so the warning cried
wolf on legitimate content in the workload this engine exists for, and a consumer
that learns to ignore it also loses the reassurance its silence was supposed to
give.

The narrowing that was considered, and rejected: fire only when the text is short
**and** its line box covers most of the page. That separates the two cases in
principle - the reviewer's confident "1)" had a box spanning the whole 1280x720
frame, while a rendered "12" at 48 px has one line, confidence 96.0, and a box of
left 65, top 49, width 52, height 36 - but the threshold would have been a
geometric number nobody measured, which is the same mistake as a confidence
threshold with a different constant.

So the job does not warn, and the evidence stays where a caller can use it: the
page record carries the text, its confidence, and every line's box. An app that
wants the tell computes it from those, with its own rule and its own knowledge of
what it is reading. Do not reintroduce a length or geometry threshold here without
measuring it on the corpus first.

## 6. The memory figures were measured through the parent process

`tools/measure_memory.py` read `ru_maxrss` from `getrusage(RUSAGE_SELF)`. That
counter survives fork and exec, so a measurement taken in a child of a large
parent reports the parent's high-water mark. Measured on this engine, same read,
same machine: **64.6 MB** under a small parent and **229.3 MB** under one holding
220 MB of ballast.

It now reads `VmHWM` from `/proc/self/status`, which belongs to this address space
and is reset by exec; the same child reports 64.6 MB under either parent. The
records are rebuilt from `reports/memory.json` on every quality-records run rather
than left at whatever they said the first time, which is why they had drifted.

**And the three-run fix that followed was measured by a method that could not
answer the question.** `VmHWM` is a high-water mark: it never falls. Measured in
one process - 9.4 MB, allocate 200 MB, free it and collect - it reads 209.7 MB
before and after the free. So three passes inside one process do not measure three
times: pass 1 measures the image read and then the video phase, and passes 2 and 3
re-read the mark pass 1 left. The artefact shows it in its own data, because each
pass now records the mark it started from: **33.8 MB, 97.2 MB, 131.5 MB** - each
pass beginning where the previous one ended.

What the records publish, and why:

| record | published before | published now |
| --- | --- | --- |
| `cost.memory` | 95.7 MB | 97.2 MB, one pass, n=1 |
| `cost.memory.peak` | 95.7 MB | 97.2 MB, one pass, n=1 |
| the single image read | 43.7 MB (`memory.range.low`) | 64.8 MB, named `process_peak_after_image_read_mb` |

The published figure is the FIRST pass, which is the one independent measurement of
image read then video phase, with n=1 and the reason stated rather than a median of
three readings that are not three runs. The median of all three was 131.5 MB and it
overstated the requirement by about a third. The field that claimed a single image
is renamed, because what it reads is the process's peak after an image read and not
the image read's own cost. Re-measuring each figure in its own child process would
earn a median, and it is a separate measurement with its own cut: a published number
is changed by measuring it again, never by rewriting the field that carries it.

## 6a. Two facts about coverage that a reader should not have to discover

**The host-read branch of the measurement table is exercised by a fixture and by no
real engine.** `manifest.measurement_table` declares `kind: "packaged"`, so the
gate's host-read leg - the one that rewrites a build pointer to a build no host
recognises - is exercised by the gate's own reference fixture and by nothing else.
That is a fact about the branch's coverage, not a defect in this package: a code
path whose only test is a fixture is a code path nobody has used in anger, and it
belongs in the record rather than in a reader's inference.

**`sample` is a string on some envelopes and a record on others.** The quality
envelopes carry a record - reads, reads per condition, pages, conditions, source
kind - because the sample of a quality figure is the corpus, and a sentence about a
corpus cannot be counted. The cost envelopes carry a sentence because their sample
is a timing run. Both are allowed by the contract, which does not fix the shape of
`sample`; the difference is stated here so a consumer that switches on the shape
knows it is deliberate.

## 6b. The suite, stated as a property rather than a bare count

**Whose sentence this is.** "Every check was seen to fail on its own variant" is the gate
reviewer's sentence about the GATE'S checks, each of which is run against its own planted
mutation. It is not a claim about this suite and must not be read as one: of the 193 test
functions here, 55 name the mutation that makes them fail, and the other 138 are
green-only evidence - they have not been shown to be red-first at all. A count is a
summary of a measurement, and four separate defects in this project have come from a
count read without reading what it was over, so the quantity is named here with the
command that produces it:

- **What is counted:** test FUNCTIONS under `tests/`, and separately the ones whose own
  docstring names the mutation that makes them fail. Not collected cases, which is a
  different number because parametrisation multiplies functions.
- **The numbers at this cut:** 193 test functions, of which **55 declare their planted
  variant** in the docstring. The collected run reports 202 cases, 201 passed, 1 skipped,
  and a code union of 33 of 46 declared, with no UNDECLARED.
- **The command:** the AST walk over `tests/*.py` that counts functions and docstrings
  mentioning a mutation, plus the chunked pytest run recorded in the harness log. A
  reader who runs the walk on their own copy gets their own numbers, and that is the
  point: the property survives being recomputed by someone else, the count does not.
- **What it does not cover, and what ties it to a tree:** from r69 the archive ships the
  suite, the built pages it reads and the tools it imports, so a holder can run it in
  place; the dev-only corpora (.cache/corpus9, .cache/pages, .cache/video_en.mp4) do not
  ship, so the tests that need them skip with a reason. The manifest also carries
  `tests_digest`: the value, the file set, the format and the sort, written at build time
  by `tools/build_tests_digest.py` from the tree the suite was invoked in. At this cut it
  is 25 files hashing to `cf0fa0bdca50eedda752ebe68e5b8b2f5e43a1c17bc58c80706cc3b07e7af784`,
  hashed from `tests/` in the same directory the suite ran in - the two are the same
  directory, and a record that did not say so would be a digest of unknown provenance.
  The number is a fact about the tree that digest names, not about the archive's bytes,
  and the manifest says so in the field's own note.

## 7. Frame-region purposes are codes, and what each one means

The contract allows free text only in the fields it names, so the two purposes
and the default rule are values a consumer can key on. The prose that used to sit
in the manifest is here instead.

| code | means |
| --- | --- |
| `any_text_in_frame` | reads text anywhere in the frame, at the cost of a whole frame: on a busy background it also reads noise as text, which is what a wrong cue looks like |
| `burned_in_subtitles_bottom_quarter` | reads only the bottom quarter, where burned-in subtitles sit: the three cues of a test clip come back exactly, and text outside that band is missed |
| `product_reads_on_screen_text_not_only_subtitles` (the default rule) | the default region is the full frame because the product reads on-screen text, titles, signs and burned-in subtitles; a band default misses every title and sign in the video, and the band stays available as an explicit choice for a clip that carries only subtitles, where it is faster and quieter |

## 8. `build`, and what it identifies

`build` is twelve hex characters of the sha256 over a sorted
`<sha256>  <path>` list of every shipped file, hashed again, excluding
`__pycache__`, `*.pyc`, `.git` and `manifest.json` itself so the value can be
computed before the manifest is written. No timestamps, no absolute paths, no
counters: the same tree packs to the same build, and two archives whose contents
differ always get different builds. `version` stays the product version a person
reads; `build` is what a consumer compares to know exactly what it is holding.

`live_volatile` is `["$.live_probe"]`, and the declaration is a claim the answer keeps:
every number in the manifest is baked at pack time and nothing numeric is refreshed at
runtime, while the live probe is seven measured facts about the machine that DO differ
between `live=false` and `live=true` - tesseract, models, pdfium, ffmpeg and the
readiness flag built from them - and all seven sit under that one subtree. This
paragraph said "empty", which was false in the direction that matters: it told a reader
the two answers are identical when seven fields differ.

## 9. Contract 1.4, and the four things it changed here

- `contract_version` is `"1.4"` in the manifest and in every run result. The 1.3.6
  gate refuses a 1.4 package on membership (c02) by design: it judges contract 1.3
  and does not describe this one. That failure is not a defect, and it is the only
  check that fails on this package under 1.3.6.
- `name` is `ocr`: lowercase, an identifier, never rendered by the app. The words a
  person reads belong to the app, keyed by this value.
- `live_volatile` is `["$.live_probe"]`: the numbers do not change between a live and a
  non-live answer, but the probe does, and naming the subtree is how the declaration
  stays true instead of claiming an emptiness the answer contradicts. The capability
  answer carries no timestamp
  either: it used to carry `generated_at`, and two calls a second apart returned two
  different answers, which is exactly what a comparison-based live check cannot
  have. When the catalogue was probed is recorded in `measurements.json` as
  `catalogue.fetched_at`, which is a record, not an answer.
- `build` is `<version>+<12 hex>` over the shipped files, written in the manifest of
  each pack and not repeated here, because a hash copied into prose goes stale on the
  next cut - this section carried one for a single round before it was wrong:
  recomputable from the archive, and it changes whenever a shipped file does.
  `version` is the label a person reads; `build` is the identity a consumer compares.

The free-text list is closed. The manifest carries 79 strings of three or more
words, and every one of them is in a field on that list (`verification_rule`,
`cost_rule`, `expiry_rule`, `does_not_establish`, `note`, `reason`, `sample`,
`derived_from`, `detail`, `basis`). Everything else is a code or a value: the error
and warning meanings are `note`, the language limits and model sources are `note`
with a `url`, the model-resolution order is four codes, the dependency reasons are
codes, and the frame-region purposes are codes with their sentences in section 7.

## 10. Windows facts that are recorded rather than fixed

Five differences the Windows runner and the reviewer established. None is fixed here;
each is written down so the next person meets it as a known shape rather than as a
mystery.

- `os.replace` fails on Windows when another process holds the destination open, so a
  reader holding `outputs.json` blocks the next write where POSIX would succeed.
- There is no long-path prefix, so a deep state directory plus a long job id can pass
  260 characters and fail.
- A `job_id` of `CON`, `NUL` or `COM1` writes to a device instead of a file. It is
  guarded: `CON`, `PRN`, `AUX`, `NUL`, `COM1`-`COM9`, `LPT1`-`LPT9` and the superscript
  forms Windows also treats as devices (`COM¹`, `COM²`, `COM³`, `LPT¹`, `LPT²`, `LPT³`)
  are refused with `job_id_reserved` before anything is written. Measured on this tree:
  `COM1`, `CON` and `NUL` each return a failed job with `job_id_reserved`. This line
  said "it is not guarded" and was false in the unsafe direction - it understated the
  code - until r55, and the guard is what a reader should rely on rather than this
  sentence.
- The overwrite guard uses `os.path.exists`, so `OUT.JSON` and `out.json` are one file
  on Windows and two on POSIX.
- `TemporaryDirectory` without `ignore_cleanup_errors` raises on Windows cleanup when a
  killed child still holds a handle, which the cancel path can reach.

One difference that is fixed rather than recorded: a redirected stdout is not a
console. A Windows console writes UTF-8 through `WriteConsoleW`, but a pipe uses the
ANSI code page, and the CLI died with `UnicodeEncodeError` writing an Arabic payload
to a pipe while the same command on POSIX was fine. It now writes UTF-8 bytes to
`sys.stdout.buffer`, and `tests/test_cli.py` pins it under a forced cp1252.


## 11. What a cancel reaches, and what it does not

A cancel is a callable, and the engine checks it at named points: before the read,
between pages, between sampled frames, before every recogniser pass, and before every
numeral repair. While a recogniser process runs it is polled every 200 ms and the
process is killed, so the wait after asking to stop is one poll, not one page. That
poll is the difference between a 53 s read that ignored the request and a 1.6 s one
that honoured it.

Two things it does not reach, both declared rather than left to be discovered:

- **Preparation.** Crop, deskew and upscale are one library call per page and they are
  not polled. A cancel that arrives during preparation is honoured at the next check,
  which is why `cancellation.worst_case_ms` is a policy envelope of 5000 ms covering one
  page's preparation plus one poll, and not the poll alone.
- **The write path.** Outputs are written after the last page or frame is read, so a
  cancelled job returns `outputs: []`. Nothing half-written lands under a final name,
  and nothing read before the stop is delivered. DESIGN.md section 14.5 claimed
  otherwise until r37. In plain terms: a person who cancels a two-hour video read
  loses every cue it had already recovered, because the engine writes at the end and
  not as it goes. That is a real cost to the person, not a documentation tidy-up, and
  delivering the partial reading is a change to the write path that has not been made
  - a part file per job, promoted at the end, is the shape it would take, and it is
  the same shape the open question about two jobs sharing an output stem needs.

The kill raises `Cancelled` rather than `TesseractError` on purpose: a stopped read is
not a broken one, and the app branches on `status`, so a cancel that surfaced as
`tesseract_failed` would be a lie about what happened.


## 12. The form layer, and why its failure is a declared gap

`pdf.py` catches every exception from `init_forms()` because a document with no form
is the ordinary case. The case that is not ordinary is a page that carries widgets and
a pdfium that will not initialise the form layer: those pages read as having no form
values, and the caller is told nothing. AUDIT section 15 records it.

It stays declared rather than fixed because a distinct outcome needs a fixture that
fails the way real forms fail, and there is none here to build honestly: a synthetic
AcroForm that initialises cleanly would give a green test over a path it never took.
The exposure is limited to form values - the text reading does not pass through the
form layer - and this engine makes no claim to extract them today.


## 13. r53: one machine fact, one code, decided where it happens

A tesseract binary that is present and broken was reported by whichever code path
failed first, and the path depends on the caller's job rather than on the fault:

    options {}              -> tesseract_failed    "tesseract failed (1): ..."
    options {"lang": "eng"} -> tesseract_missing   "tesseract could not list its
                                                    languages at .../tessdata (1): ..."
    options {"lang": "ara"} -> tesseract_missing   same message

A declared language sends the read through `require_lang`, which asks the binary for
its language list; that message matched no clause in `tesseract_error_code`, so it fell
to `tesseract_missing`, whose note says no binary was found. With auto the failure
happens in the recogniser and falls to `tesseract_failed`. So the same half-copied
install was told "install tesseract" for a job that named a language and "the binary
failed" for one that did not. A second route reaches the same split: a binary that
answers `--version` and `--list-langs` and fails only the OCR call also returns
`tesseract_failed`, because the failure lands in the recogniser.

What changed: `TesseractError` carries a `code`, set at the raise site where the machine
fact is known - `tesseract_failed` where the binary ran and failed, `tesseract_missing`
at the not-found raises - and `tesseract_error_code` returns that code first, keeping
the text mapping only for exceptions that carry nothing. The question of which chooser
saw the exception stops mattering, which is the only durable answer to a split that
turned out to be two different jobs.

Tests, in `tests/test_machine_faults.py`, and the digest they were red on: dev
025b5b52d1450fc1c34265b87802dd381248021c0cf90180b63ee47c15a657de. The declared-language
case is red there (`tesseract_missing` where `tesseract_failed` is owed); the no-language
case passes there, which is what makes the pair a finding rather than a fix.

Two smaller things recorded rather than changed:
- An oversized file that sniffs as nothing returns `unsupported_input`, not
  `input_too_large`, because the format sniff runs before the size check. That ordering
  is deliberate: a file that is not an input at all is better named as that than as too
  large. `input_too_large` is reached by an oversized file whose first bytes are a real
  image header, which is how it was driven (8,001 MB).
- `tools/make_dist.py` now stages `reports/` from `.cache/reports/` before the
  provenance step. A bare dev extract carried the records only at `.cache/reports/`, so
  building from an extract stopped with "the memory measurement or the records are
  missing" and the build needed a staging step nobody had written down.

Still owed, and not in this cut: the AUDIT sentence about the contract's measured
envelope inventory. The gate reports "all 181 measured envelopes name an artefact that
resolves", and walking the engine's own document with the gate's own envelope predicate
finds 14 instances over 13 paths, so the two counts are counting different things and I
will not write a number I cannot reproduce. It stays a named gap until the definition
is pinned, not a sentence guessed into the audit.


## 14. r54: a measurement nobody made, and two checks that stay red

THE HEADLINE IS A FALSE SENTENCE REMOVED FROM THREE SHIPPED DOCUMENTS. r53 said, in
const.py, in the refusal message in tesseract.py and in the manifest's limits note, that
tesseract 4.1.1 and 5.3.4 "were measured on this package". No 5.3.4 run exists against
this package. The only 5.3.4 run on record is an external review's, in its own sandbox,
against fe0bd62a - a build that is superseded - reported at 08:24 on 26 Dec; at 09:34 the
same day the claim was written into const.py, reasoning from that report rather than from
a run. A number read off one artefact and reported as a result about another, and then
propagated. The rule sentence now reads, in full:

    tesseract 4.1.1 was measured on this package. 5.x is accepted but not measured here:
    the only 5.x run on record was an external review's, against an earlier build, and no
    artefact in this package comes from it. A 3.x or a 6.x binary is refused by name
    rather than trusted

TESSERACT_ACCEPTED_UNMEASURED is a new constant whose only job is to keep the acceptance
separate from the measurement. It is deliberately not merged into TESSERACT_TESTED: the
two are different claims, and a single tuple holding both is how "accepted" became
"measured" in the first place. Do not tidy them back together.

The way the sentence comes back: a run of the read matrix on a machine with tesseract
5.3.4, with its report shipped. The Windows CI runner is where 5.3.4 is known to live.
Until then 5.x is accepted and unmeasured, and the documents say exactly that.

TWO CHECKS STAY RED, AND THE REASON IS THE SAME FOR BOTH. Gate 1.4.10's c25 wants a host
identity on the document and a measured_on stamp on every row it publishes as current;
c26 wants the engine to withhold the cost on a table it did not measure, constructed from
the declared build_pointer. The withhold rule is wired - the table declares the build it
was measured for, and a table whose build is not this engine's is not published as a cost
- and the table now publishes its rows as a list, so a gate has rows to walk. c26 gets
past the construction and stops at the same place c25 does, with its own words: "the local
document names no rendering machine, so which foreign rows should have been withheld
cannot be decided". Both checks fail on one missing fact, and that fact cannot be honestly
supplied: the host was never recorded. The
30 measurement records carry id, recorded_at, unit, values, n, evidence,
how_to_reproduce and engine_version, and no host, no machine, no tesseract version; the
reports name tesseract 4.1.1 and the tessdata path and nothing about the machine. Any
identity written into those rows now would be a claim about a machine nobody can identify,
which is the 5.3.4 error with a different noun.

A re-measure is the fix, and this box cannot complete one: tools/make_corpus.py reports
missing fonts for chinese, japanese and korean here, so the pages corpus behind the
language rows cannot be rebuilt on this machine. That is a statement about a search, not
a decision: the next round looks for a machine that can build the corpus - the Windows
runner is the first candidate - and only if none can does the question of publishing fewer
rows come to the product owner, with the row count and the cost in front of them.

## 15. r68: the tests that could not create their condition

The first Windows run that executed this suite's later half reported one failure, and it
was about a test rather than about the engine:

    tests/test_defects.py::test_a_read_only_state_directory_is_a_machine_fault_not_an_engine_defect
    chmod 0555 on the state directory; on Windows a directory's mode does not deny
    writing, the run returned ok, and the assertion read "assert 'ok' == 'failed'".

A red that says "the platform cannot create this condition" is a skip with a reason. A red
that says "the engine returned ok" is an accusation the platform cannot support, and it is
the worse of the two because it is indistinguishable from a defect in the product.

One such test is never one, so every test in the suite was read for a POSIX-only condition
rather than trusting that run: it stopped at its twenty-minute ceiling after 177 of 202
tests, so everything later in the suite never ran at all. Four could not create what they
assert, and each now carries `skipif(os.name == "nt")` with its own reason - the mechanism
the file already used three times before this cut:

1. `test_defects.py::test_a_read_only_state_directory_is_a_machine_fault_not_an_engine_defect`
   - chmod 0555 on a directory, expecting `state_unwritable`. On Windows the mode does not
   deny writing. The mapping it drives is still reached there through the file case below.
2. `test_machine_faults.py::test_a_file_the_process_cannot_read_names_the_machine` -
   chmod 000 on an input file, expecting `input_unreadable`. On Windows that sets the
   read-only attribute and does not deny reading, so the engine reads the file and
   correctly returns a reading.
3. `test_machine_faults.py::test_a_broken_tesseract_binary_is_a_failure_not_a_missing_binary`
   - writes a `#!/bin/sh` script and runs it, expecting `tesseract_failed`. Windows refuses
   to execute it (WinError 193), so the failure under test never happens.
4. `test_machine_faults.py::test_a_broken_tesseract_with_no_language_is_the_same_code` -
   the same script, the same reason.

Four more were judged already safe, with the reason rather than the assumption:

5. `test_defects.py::test_a_state_store_that_cannot_be_written_returns_a_result` - chmod
   0444 on a FILE. Windows honours the read-only attribute on an open for append, so the
   condition exists; the Windows run is the evidence, because this test was among the 177
   that passed.
6. the symlink test - `symlink_to` sits inside try/except with
   `pytest.skip("this filesystem does not make symlinks")`, so it skips itself, with its
   own reason, wherever the filesystem refuses.
7. the three existing `skipif(os.name == "nt")` tests - already guarded for the
   `#!/bin/sh` reason and left untouched.
8. the `chmod 0o755` calls on copied real binaries - inside test 7's guarded test, so a
   second guard there would only be a second place to keep in step.

No umask, path-separator or case-sensitivity assertion exists in the suite; the one
path-shape test asserts string shapes including a Windows drive, which is platform
independent by construction.

What a holder of this archive can and cannot check: `ocr_engine/tests_digest.json` carries
a sha256 per test file, and the two paths whose hashes moved at this cut are exactly the two
files above. So the digest names which test files changed, by path and hash. It cannot show
what changed in them, because the tests are not shipped - the signature certifies the
archive, and a Windows run is what certifies a guard.

## 16. What a suite run leaves in the tree

From r69 the archive carries its own suite, so anything a run leaves behind lands in the
package a reader holds. Three artefacts appear, and only one of them is ours:

- `.cache/codes_seen.json`, the cross-session union of codes the suite saw, is written by
  `tests/conftest.py` and from r69 lives OUTSIDE the tree: the temp directory by default,
  keyed by the tree's own path so one tree's chunks share a union and two trees never do,
  with `OCR_CODES_SEEN` as an override. It is not in the state directory the engine
  declares, because several tests here deliberately make that directory unwritable - a
  suite that depended on it would fail on the condition it exists to test - and because a
  test artefact in the app's state store is the app reading a number a test produced.
- `__pycache__` and `.pytest_cache` are pytest's own and are not ours to move. A package
  whose suite has been run in place will carry them, and that is expected rather than a
  package defect. The gate reads a fresh extraction, where none of the three exists, so a
  finding about any of them is a statement about the tree the check was handed.

## 17. Two halves of one problem: the record, and the vocabulary for a missing capability

r69 stops the engine writing its own inability into the fields that describe the record. When
this process cannot identify its tesseract, `measurement_table` is left exactly as the package
carries it - path, kind, pointer, note - and the fact goes into the answer's own identity,
`capabilities.build_identity`, which carries the installation this run can name or a token
saying why it cannot. A consumer comparing its own machine against the record therefore reads
a record that still describes itself.

That is one half. The other half is the gate's: until the ENVIRONMENT vocabulary lands (a
1.4.19 item), a run on a machine with no tesseract still reports the absent capability as a
package defect, and the four findings that come back are indistinguishable from "the package
is broken". The two halves are different ends of the same confusion - who is speaking, the
record or the process - and fixing one does not fix the other. This engine now says which it
is; the instrument that reads it does not yet have a word for it.

Which end a reader is looking at, while that is true: a red that names a capability the
machine lacks - no tesseract, no model file, no ffmpeg - is the machine end, and the package
is not being accused of anything. A red that names a field, a value or a digest is the record
end, and that one is about the bytes. Until ENVIRONMENT lands both appear in the same colour
and the verdict line does not distinguish them, so the finding's own words are the only thing
that says which end it came from - which is why every finding here names what it could not
reach rather than only that it failed.

## 18. Fields that measure the run rather than the bytes

A suite report sits beside the archive it describes, and a reader takes its numbers as facts
about those bytes. Two fields in it are not: they are facts about how the run was made.

In `SUITE-ON-ARCHIVE.json` as this cut writes it, those two are `chunks` and `command`. `chunks`
records how the collected ids were divided between processes and what each division returned;
`command` records the invocation. Run the same bytes in one process instead of three and both
change while the archive does not. They are kept because a count with no account of how it was
taken is not checkable, and they are named here so that no reader mistakes them for properties
of the archive.

A third field used to belong on that list and no longer does: `extracted_files`. It was counted
after the run, so it counted the run's leavings - `__pycache__`, `.pytest_cache`, the frames a
video test writes - and the previous signed report read 346 against an archive of 323 member
entries. Those three numbers are not three opinions about one thing:

    323  member entries in the archive (81 of them are duplicate corpus/ paths)
    242  distinct files an extraction produces
    346  files present in an extraction AFTER the suite ran in it

So 346 was a true count of the wrong object: it described a directory the suite had just written
into, and it shipped in a report whose subject was the archive. It is counted before the first
chunk now, and it reads 242, which is the number the bytes support. The previous cut was not
re-cut for it - the bytes were signed and the field is not used by a PROOF claim - and the r69
report's own field names are not documented here because that report existed only under `/tmp`
and died with a rebuild. This section names the fields as they appear in the current artefact
rather than reconstructing names from memory of the last one.

The general rule the episode leaves: before a number goes into a report that ships beside bytes,
ask what object it counted. A count taken after the thing ran is a count of the run.

## 19. A state path that does not exist is a directory, and the error says permission

`StateStore.__init__` decides what a `state_path` is by looking at what is already there: an
existing file means "use its directory", anything else means "this is the directory". The
comment in `state.py` records why - a path that did not exist used to be treated as a file, and
the store wrote into its parent. That rule is deliberate and it is not going to change here.

What it costs anyone who has not read it: `state_path="<tmp>/state/state.json"` does not create
a file called `state.json`. It creates a DIRECTORY called `state.json`, holding `ocr/` and
inside that `jobs.jsonl`, `costs.json` and `ocr.settings.json`. A test that then does
`open("<tmp>/state/state.json", "rb")` is opening a directory.

The two platforms word that differently, and the wording is the trap:

    POSIX    IsADirectoryError: [Errno 21] Is a directory
    Windows  PermissionError: [Errno 13] Permission denied

On Windows the message says permission and means directory. That sentence was read as an engine
that had not released a handle, or had left an ACL denying the read, and a Windows contract
question was written against that reading: `w07` opened the state path and asserted a concurrent
write still completed. It never reached its premise - the open itself is refused - and the red
was attributed to the engine for an afternoon. The engine had released everything it opened.

An hour went into that, and an accusation against the engine that the engine had not earned.

The rule for anyone writing a test here: open a file the engine actually writes, not the path
it was handed. `ocr/costs.json` and `ocr/jobs.jsonl` exist; `state.json` does not, and never
did. A question about a concurrent write opens `costs.json` and runs a second job while the
handle is held - which is a harder question than the one that was being asked, and the one the
name of the row was already claiming.

The error such a test gets is a property of the filesystem, not of the engine. This is the same
class as the file that recorded its own container's digest: the object being measured was not
the object named. It is written down because the error message will go on
saying permission on a platform where the directory is the answer.

## 20. Anything whose only copy is in /tmp is not part of the record

Two artefacts were lost the same way in one day: the conformance gate archive that had been
unpacked under `/tmp`, and the suite report for the previous signed cut. Both were then reasoned
about from memory, and one of those recollections was wrong in a way that would have gone into a
signed artefact if nobody had checked.

`/tmp` is scratch space and it is emptied without warning. A record that matters lives somewhere
a rebuild does not touch - a repository, a release, or an attachment that has been delivered -
or it is not a record, it is a note to self. The rule applies to reports as much as to archives:
a report is worth what a surviving copy of it is worth.

## 21. A mutation that is not confirmed applied is a green that means nothing

Four defects in one day, one habit:

  the file that recorded the digest of the container it shipped inside
  extracted_files counting the run instead of the bytes
  a state path that is a directory while the error says permission
  a planted mutation whose edit silently matched nothing, so the "red" run was green

Each time the thing that was checked was not the thing that was meant to be checked, and
each time the check returned a confident answer. The last one is the cheapest to prevent and
the most expensive to trust: a test that seeds a fault has to confirm the fault is there
before it reads the result, or it is measuring the unmodified tree and calling it evidence.
A script that exits zero is not evidence that anything changed.

So: when a check is driven by planting a fault, assert the plant landed - the string, the
file, the digest, the flag - before running the check. When a report carries a number, name
the object it counted. When a test opens a path, say what the engine puts there. The three
sentences are one sentence: confirm the subject before believing the answer.

## 22. A condition that is built by denying access can hang the stat that checks it

The Windows question about a scratch directory that cannot be made was driven by putting a
deny-write ACE on a folder with `icacls` and then asking `work_directory()` to make a
directory inside it. On the release runner it produced no output at all for 180 seconds and
the step was killed. The stack says where it sat:

    genericpath.isdir  <-  tempfile.mkdtemp:391  <-  workdir.py:21

That is `mkdtemp` checking that the directory it was handed exists, and against a folder
carrying a deny-write ACE the stat does not return. Nothing in the engine can catch that,
because the call never comes back; it is not a defect in the engine and not a slow tool.

Two things follow. The first is about tests: a condition built by denying access can hang the
call that checks it, so a hang is not evidence that the thing under test hung. The second is
about what to do instead: drive the same path with a parent that is a regular file, where
`isdir` answers False at once and the `FileNotFoundError` reaches the engine's handler. The
assertion does not change - a scratch directory that cannot be made is a named
`StateUnwritableError`, not a crash and not a hang - only the setup does. Re-driving a
question is not softening it; the evidence for that distinction is the stack above.

This is the fourth shape of one habit in a day: the check did not reach its subject. There it
was a directory opened as a file, here it is a stat that never returns. Before a red is
attributed to the engine, the stack is the thing to read, not the error message.
