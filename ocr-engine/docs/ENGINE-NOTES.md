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
published records moved with the fix, and both moved **up**:

| record | published before | measured now |
| --- | --- | --- |
| `cost.memory` | 95.7 MB | 109.9 MB |
| `cost.memory.peak` | 95.7 MB | 109.9 MB |
| the single image read (`memory.range.low`) | 43.7 MB | 64.6 MB |

That direction is the unsafe one: a router reading a memory cost that is too low
starts a job the machine cannot hold, where too high only wastes a slot. The
records are now rebuilt from `reports/memory.json` on every quality-records run
rather than left at whatever they said the first time, which is why they had
drifted.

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

`live_volatile` is empty for this engine, and empty is a claim: every number in
the manifest is baked at pack time, nothing is refreshed at runtime, and a
consumer that sees the same `build` can be sure it is looking at the same
manifest.

## 9. Contract 1.4, and the four things it changed here

- `contract_version` is `"1.4"` in the manifest and in every run result. The 1.3.6
  gate refuses a 1.4 package on membership (c02) by design: it judges contract 1.3
  and does not describe this one. That failure is not a defect, and it is the only
  check that fails on this package under 1.3.6.
- `name` is `ocr`: lowercase, an identifier, never rendered by the app. The words a
  person reads belong to the app, keyed by this value.
- `live_volatile` is `[]`, and empty is a claim: nothing in the manifest changes
  between a live and a non-live answer, because every number is baked at pack time
  and no field is refreshed at runtime. The capability answer carries no timestamp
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
- A `job_id` of `CON`, `NUL` or `COM1` writes to a device instead of a file; it is not
  guarded.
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


## 13. A state path that does not exist is a directory, and a test that assumes a file there tests the wrong object

`StateStore.__init__` treats a path that does not exist as a directory, deliberately: the comment
in `state.py` records that treating it as a file made the store write into the parent. So
`create_engine(state_path=<tmp>/state/state.json)` produces a FOLDER at
`<tmp>/state/state.json`, and the files the engine actually writes are one level down in
`<tmp>/state/state.json/ocr/` - `jobs.jsonl`, `costs.json`, `ocr.settings.json`.

On 2026-12-28 a Windows question opened `<tmp>/state/state.json` for reading and took
`PermissionError: [Errno 13]` on Windows (`IsADirectoryError` on POSIX), and that was reported as
the engine leaving a state file it would not let anyone read. It was not: the test opened a
directory. An hour went into that, and an accusation against the engine that the engine had not
earned.

The trap for anyone writing a state test: name the file the engine writes, not the path it was
handed. A test that opens the argument to `state_path` is asserting on a directory, and the error
it gets is a property of the filesystem, not of the engine.
