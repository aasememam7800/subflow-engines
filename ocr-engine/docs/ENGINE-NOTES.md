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
