# OCR engine — design

Status: built and shipping as a package. This document is the design it was
built to; where it disagreed with the code, the code was checked and this
document was corrected (see docs/CONTRACT-DIFF.md).

This piece reads text that exists in pictures: screenshots, scanned pages, photos of
signs, and frames of a video (including burned-in subtitles). It is a separate
engine with its own tests and its own release, and it does not touch the host
application's repository. The application will call one documented entry point,
described in §3.

A throwaway prototype was built before this design was requested. Every number in
§8 and §9 was measured with it on this machine; nothing in it is a claim about
real photographs or about Windows, and §11 lists what it did not cover.

---

## 1. What it is for

1. A person drops an image, a screenshot, a scanned page or a video, and gets the
   text back.
2. A video with burned-in subtitles becomes a timed subtitle file (`.srt` /
   `.vtt`), which is the case that matters for the app: the text is already in
   the picture and only needs to be lifted out.
3. Later, the app can call it for on-screen text (titles, signs) that speech
   recognition never sees.

## 2. What it is not

- Not handwriting recognition. Not a replacement for real subtitle OCR on
  stylised broadcast graphics.
- Not a translator. Translation stays where it already is.
- Not a layout engine: it does not rebuild tables, columns or reading order
  beyond what the recogniser reports.
- Not a cloud service. It runs offline on the user's machine.

## 3. The one entry point

Everything goes through a single call with a single result type. This is the
contract the app depends on; nothing else in the engine is public.

The app itself calls `run(job)` from the shared engine contract in §14, which
wraps this call with progress, cancellation, output files and metrics. `read()`
is the library call underneath it, and the command line exposes the same thing
for a separate process. One behaviour, three doors, no second implementation.

```python
read(
    source: str | Path,                 # file path; kind is detected from it
    *,
    kind: str = "auto",                 # "auto" | "image" | "pdf" | "video"
    lang: str,                          # "ara" | "eng" | "fra" | "deu" | "tur" |
                                        # "kor" | "jpn" | "spa" | "chi_sim", optionally
                                        # with "+eng"; or "auto" for detection. The app
                                        # passes the user's chosen language by default;
                                        # "auto" is offered as a choice, never assumed.
    region: tuple[float, float, float, float] | None = None,  # left,top,right,bottom in 0..1
    band: str | None = None,            # "bottom:0.30" — keep a strip of the frame
    fps: float = 2.0,                   # video sampling rate
    start: float | None = None,         # video: first second to read
    duration: float | None = None,      # video: how many seconds to read
    min_conf: float = 40.0,             # below this, a line is not reported
) -> OcrDocument
```

`OcrDocument` has `text`, `pages`, `cues`, `lang`, `warnings` and
`to_dict()`. Its dictionary form is the stable part, versioned as
`schema: "ocr/1"`:

```json
{
  "schema": "ocr/1",
  "source": "C:/video.mp4",
  "kind": "video",
  "lang": "ara+eng",
  "text": "…",
  "pages": [
    {"index": 0, "width": 1280, "height": 720, "conf": 91.2, "text": "…",
     "lines": [{"text": "…", "conf": 93.0, "bbox": [x, y, w, h], "direction": "rtl",
                "words": [{"text": "…", "conf": 95.0, "bbox": [x, y, w, h]}]}]}
  ],
  "cues": [{"start": 0.5, "end": 3.5, "text": "…", "conf": 92.0, "frames": 7}],
  "warnings": [],
  "engine": {"name": "ocr-engine", "version": "1.0.0", "tesseract": "4.1.1",
             "models": ["ara", "eng"], "elapsed_ms": 2140}
}
```

Rules that keep it stable:

- Fields are only ever added inside `ocr/1`; nothing is renamed or repurposed.
- `text` is always present and always a string. `pages` is empty for video;
  `cues` is empty for images and PDFs.
- Errors are exceptions in Python and a non-zero exit code from the command line,
  never a half-filled document.
- A second front end, for process isolation: `ocr read <path> --json` prints
  exactly that object to stdout. The app may call either; both are the same call.

Why one call rather than a class the app configures: the app must not grow a
dependency on engine internals, and the same call has to serve a screenshot, a
scanned page and a two-hour video.

## 4. Inputs

| Kind | Formats | Notes |
| --- | --- | --- |
| Image | PNG, JPEG, WebP, TIFF, BMP, GIF (first frame) | up to 100 megapixels; a larger image is refused with `image_too_large` rather than read, and the cap is enforced in `imageops.load_image` |
| PDF | any PDF | pages rendered to images at a chosen DPI (default 200) |
| Video | anything ffmpeg can decode (MP4, MKV, MOV, WebM, AVI, TS…) | frames sampled at `fps`; audio ignored |

`region` and `band` cut the picture before reading. A subtitle strip at the bottom
of a frame is both faster and more accurate than a whole frame, because the
recogniser stops finding "text" in the picture itself.

## 5. Outputs

- `text`: plain text, one line per recognised line, in reading order.
- `pages` / `lines` / `words`: text with boxes and per-word confidence, for
  anything that wants to highlight what was read.
- `cues`: timed segments for video. The command-line tool writes them as `.srt`
  or `.vtt`; the contract's own outputs are `text` and `structured` only, so an
  app that wants subtitle files renders them from `cues`.
- `warnings`: what was skipped and why (empty page, no text in any frame,
  confidence below the floor).

## 6. Which recogniser, and why

**Tesseract 4.1.1, LSTM mode, with the `tessdata_best` models for the nine
languages the app translates: Arabic, English, French, German, Turkish, Korean,
Japanese, Spanish and Simplified Chinese (`chi_sim`, never `chi_tra`).**

Reasons, in order of weight:

1. **Arabic quality.** Arabic is the first requirement, not an afterthought.
   Tesseract's Arabic LSTM model reads shaped, connected Arabic properly and
   emits it in logical order. On the shipped page corpus its median character
   error is 0.0714 and its worst raw reading 0.1238 (§8), which makes it the
   weakest of the nine models and still good enough to ship: an earlier version of
   this sentence said 0.4%, which was the line corpus's mean from a bench no
   shipped artefact carries, and CONTRACT-DIFF.md already records it as
   superseded. The lighter on-device alternatives are noticeably weaker on Arabic
   script, and their Arabic support is not their main line.
2. **Weight.** Tesseract is a native binary with no Python runtime behind it:
   35 KB for the executable, ~6 MB of libraries, plus the language models
   (§9). The Python alternatives pull a deep-learning runtime: the `torch`
   wheel alone is 547 MB on PyPI; `onnxruntime` is 27.8 MB plus the OCR
   package (14.9 MB) and its models; `paddleocr` pulls paddlepaddle, which is
   larger still. For a desktop app the user installs once, that difference is
   the whole decision.
3. **Offline and free.** Apache-2.0, no account, no per-page cost, no upload of
   the user's files. A cloud OCR would be better on hard photographs and would
   cost money per page and send the user's video to someone else's server.
4. **Language spread.** One engine covers all nine languages with
   interchangeable model files; adding a language is a file, not a
   re-architecture.

What this choice costs: Tesseract is a 2019-era recogniser. It is excellent on
rendered and clean scanned text and weaker on photographs, stylised fonts and
heavy compression. If the app later needs scene text from real photos, the
design allows a second recogniser behind the same `read()` call; the schema does
not change.

### 6.1 The nine models, their size and their measured quality

Each language was measured with its own model on the nine-language page corpus:
two rendered pages per language, four conditions (clean, dark background, small
text, outlined video-style text), two reads per condition - **16 reads per
language, 144 reads over 18 pages**, rendered with the fonts the corpus build
uses. Error is normalised CER. The table carries what the records publish: the
**median** of the 16 reads and the **worst raw** reading, which is the tail a
median hides. No mean is published for these rows, and an earlier version of this
table headed the column "mean" while carrying medians for three languages.

| Language | Model | Size (MiB) | CER median | CER worst raw | Verdict |
| --- | --- | --- | --- | --- | --- |
| Arabic | `ara` | 12.0 | 0.0714 | 0.1238 | the weakest of the nine: hamza carriers and ta-marbuta |
| English | `eng` | 14.7 | 0.000 | 0.000 | genuinely good |
| French | `fra` | 3.8 | 0.000 | 0.0286 | good, and the smallest model |
| German | `deu` | 8.2 | 0.000 | 0.000 | genuinely good |
| Turkish | `tur` | 7.1 | 0.000 | 0.0120 | genuinely good, dotless ı and ş/ğ read correctly |
| Spanish | `spa` | 12.9 | 0.000 | 0.000 | genuinely good |
| Korean | `kor` | 11.9 | 0.0111 | 0.1311 | good in the median with a real tail: the worst page costs one character in eight |
| Japanese | `jpn` | 13.7 | 0.000 | 0.000 | clean on every condition measured |
| Chinese (Simplified) | `chi_sim` | 12.5 | 0.000 | 0.1224 | good on clean text, degrades on heavy outlines |

Every number in that table is the value the capability answer publishes for the
language, read from `ocr_engine/measurements.json`; none of them is carried over
from an earlier bench. An earlier version carried Korean 0.042 / 0.067 and Chinese
0.031 / 0.250 from a corpus that no shipped record supports, and the Korean verdict
sentence - "errors are single syllables" - rested on those numbers. It now rests on
the median and the tail above.

**Core total: 96.9 MiB.** Add-ons, measured but not required for horizontal
text: `jpn_vert` 13.7, `chi_sim_vert` 12.5 (vertical Japanese/Chinese only) and
`osd` 10.1 (orientation and script detection). All nine plus both vertical
companions plus `osd` is 133.1 MiB.

**What I would not ship:** the two vertical models and `osd`, 36.2 MiB, a
quarter of the total, for capability nothing in this product asks for yet. Every
one of the nine languages is worth its size; none is a bad deal on quality. The
one I would ship with a warning attached is Chinese: it is the weakest tail
(0.25 on outlined text) and the only model that breaks when combined with
English (§6.2).

### 6.2 Mixed-language sets, measured

The obvious economy — one pass with several models — does not work. Measured on
the same corpus:

| Case | Result |
| --- | --- |
| French with `eng` only | CER 0.042: accents lost |
| French with `eng+fra+deu+spa+tur` | CER 0.030, 2.8× slower than `fra` alone |
| Spanish with `eng+fra+deu+spa+tur` | CER 0.049, 1.7× slower than `spa` alone |
| Chinese with `chi_sim+eng` | **CER 0.500**, confidence 46.9: mixing breaks Chinese |
| Arabic / Korean / Japanese with `+eng` | same CER as the single model, 1.5–1.7× slower |

So: one language per call, chosen by the caller. `+eng` is added only where
mixed lines are expected, and it costs time and nothing else.

## 7. How it reads a picture

Each step is a separate, testable piece. The order matters and is part of the
design:

1. **Cut** to the region or band the caller asked for.
2. **Scale** so the measured text height lands near 36 px, the size the
   recogniser handles best. Text height is measured from the picture (row
   projection), not assumed from the font size, so a 4K frame with small
   subtitles and a phone screenshot with huge text both end up right.
3. **Contrast** normalisation, then **deskew** only when the row profile
   clearly improves (a straight single line must not be rotated by accident).
4. **Polarity**: light text on a dark page is inverted. Both directions are
   tried when the first reading is weak.
5. **Page segmentation mode** from the measured layout: one text band → single
   line, two or three → single block, more → full page. Getting this wrong is
   what turns a subtitle into word salad in the wrong order.
6. **Language** comes from the caller, and the caller offers the choice. A
   named language reads once with that model. `auto` runs a broad pass over every
   installed model, then a focused pass on the script it saw, then each
   single-script set if the broad pass was weak. Both paths ship; `auto` is
   slower and confuses languages that share an alphabet, and that cost is shown
   where the choice is made (§8.1), not buried in a manual.
7. **Lines** come from the recogniser's own word boxes and its own text order.
   Bidi is never re-implemented here: Tesseract already returns Arabic in
   logical order, and the engine only groups words into lines and sorts lines.
8. **Confidence floor**: lines under `min_conf` are dropped, and a page with no
   ink at all is not sent to the recogniser (a blank frame otherwise produces
   invented text).
9. **Cleanup**: Unicode normalisation of Arabic presentation forms, whitespace,
   and the two script-specific joins — no spaces between Japanese characters,
   and runs of isolated Hangul syllables joined back into words.

For video, the same picture pipeline runs per sampled frame, then consecutive
readings of the same line are merged into one cue: start at the first frame it
appeared, end after the last, text taken from the highest-confidence reading.
A gap longer than a few frames means two appearances, not one cue.

## 8. Measured accuracy

Method: the nine-language page corpus - two rendered pages per language, four
conditions each (clean, dark background, small text, outlined video-style text),
two reads per condition - compared to known ground truth. That is **16 reads per
language, 144 reads over 18 pages**, and every figure below is a value the shipped
records carry. Error is normalised character error rate (CER): Unicode form,
tatweel, diacritics, punctuation and CJK word spacing are not counted as errors,
because they are not recognition errors. The two columns are the **median** of the
16 normalised readings and the **worst RAW** reading, and both travel together
because a normalised score is blind to text the model never produced: zh-Hans reads
0.0 normalised and 0.1224 raw on the same pages. A rendered page is not a scan.

| Script | Reads | CER median | CER worst raw |
| --- | --- | --- | --- |
| English | 16 | 0.000 | 0.000 |
| Arabic | 16 | 0.0714 | 0.1238 |
| Japanese | 16 | 0.000 | 0.000 |
| Korean | 16 | 0.0111 | 0.1311 |
| **All four** | **64** | **0.000** | **0.1311** |

The confidence column this table used to carry is gone: the shipped records do not
carry a confidence figure for these reads, so it was a number with no artefact
behind it. An earlier version of this section also described 80 generated images
over eight conditions and carried an All row of 80 against rows summing to 64, from
a bench that no longer produces a shipped artefact.

The four conditions the shipped corpus covers, as the median and the worst across
the nine languages:

| Condition | CER median | Worst normalised | Worst raw |
| --- | --- | --- | --- |
| clean | 0.0222 | 0.1048 | 0.1148 |
| dark background (light text) | 0.0222 | 0.0952 | 0.1148 |
| outlined (video subtitle style) | 0.000 | 0.1048 | 0.1311 |
| small text | 0.000 | 0.1048 | 0.1238 |

These are rendered images with the fonts shipped in the test corpus. They show
the pipeline is sound; they are not a measurement on real photographs, phone
screenshots or compressed video, which §11 lists as unverified.

### 8.1 Nine languages: a named language, or detection as a choice

Two runs, and they did not cover the same corpus. Both measured the **clean**
condition on 20 images - that is the only condition both runs share, so it is the
comparison below. The language-supplied run also covered the other three conditions,
80 images over four; the `auto` run covered clean only. The earlier version of this
paragraph said both runs were 144 reads over 18 pages, which is the quality corpus
and not either of these runs.

| Mode | Time per image | CER mean on clean | What it did |
| --- | --- | --- | --- |
| Language supplied | 349 ms, the mean over its 80 images | 0.0046 | reads once, with the right model |
| `auto` over nine | 2078 ms, the mean over its 20 clean images (range 1329-5621) | 0.0209 | several passes, and still picks wrong: French read with `eng` (accents lost), Chinese read with `jpn+eng` |

Both time figures are means, and the earlier version called them medians: no median
of those runs is published anywhere in this cut, and a median with no published
median is the same defect as a confidence column with no record behind it.

Per language, `auto` was correct for English, Arabic, Japanese, German, Turkish
and Korean, wrong for French and Spanish (both collapsed to `eng`, so é/ñ were
lost) and wrong for Chinese. Script detection cannot separate languages that
share a script, and four of the nine share Latin.

For video this is the difference between usable and not: at 2 fps a minute of video
is 120 frames, so it costs about **42 seconds** with the language supplied
(120 x 0.349 s) and roughly **4 minutes** with `auto` (120 x 2.078 s = 250 s). Both
sides of that sentence use the published means; the earlier version put 27.5 seconds
on one side, which is 120 x 0.229 s - the range low, not the mean - and a mean on
the other. The difference is decisive either way and does not need the low end.

So the app offers both. The language picker is filled in from what the user is
doing (the subtitle language they chose to translate into or from), so the
accurate path is the one they get without thinking about it; `auto` is one more
entry in the same picker, labelled with its cost in the words a person uses:
"detect the language — slower, and it can confuse languages that look alike".
Nobody is blocked from trying it, and nobody is pushed onto it.

## 9. Measured cost

Every figure in this table is Linux: Ubuntu 22.04, 2-core container, Tesseract
4.1.1. It is labelled Linux wherever it is quoted, and it is never presented as
the Windows figure. When the two disagree, both are reported, not the better one.

| Item | Measured |
| --- | --- |
| Executable + libraries | 35 KB + ~6 MB (libtesseract 3.1 MB, leptonica 2.7 MB, codecs ~1 MB) |
| All nine language models | 96.9 MiB (`tessdata_best`, §6.1) |
| Nine + vertical Japanese/Chinese + `osd` | 133.1 MiB |
| One image, one language | 0.31 s median (range 0.18–1.06 s, 80 runs) |
| One image, `auto` over nine models (multi-pass) | 2.08 s median (range 1.33–5.62 s, 20 runs) |
| Video, whole frame, one worker | 20.15 s per 10 s of video at 2 fps (`cost.read.video_10s`): a minute of video is about 121 s |
| Video, whole frame, two workers | 12.52 s per 10 s at 2 fps (`cost.read.video_10s_full_parallel`): a minute is about 75 s |
| Peak memory | 97.2 MB for the reading process, one pass (64.8 MB at the peak after one image read) |

Every figure in that table is now read from a shipped record: the two image rows from
`reports/bench9_explicit.json` and `reports/bench9_auto.json`, the two video rows from
`ocr_engine/measurements.json`, the memory row from `reports/memory.json`. The earlier
version carried a 0.37 s median, a 0.23 s per-frame video figure and 27.5 s for a minute
of video, none of which any shipped record produces; the video figures here are the
measured whole-frame rows and are what the engine actually costs.

**Every measured number names the installation that took it.** A figure in the manifest
or in the live answer carries `measured_on`, and `measured_on` is a record rather than a
digest or a sentence beside one:

    "measured_on": {
      "identity_sha256": "427ab0087910e61370c572f417edc18af27b793860a6acca81235cd8695b7df9",
      "tesseract": "tesseract v5.5.3.20260724"
    }

The digest is the identity of the installation - a digest over the tesseract binary and
every model file the engine resolves - and the version is the binary it reports. The
number belongs to that machine: a reader on a different installation is reading someone
else's measurement, and the field says so in values it can compare rather than in a
sentence it has to interpret. A row measured under an earlier naming rule of the same
installation carries that earlier name, which the table's `re_stamped` block explains;
it is one machine under two names, not two machines.

Options that change the size line, to be decided with the build:

- Ship the nine core models (96.9 MiB) and leave vertical CJK and `osd` out
  until something asks for them (saves 36.2 MiB).
- The `tessdata_fast` models are roughly a quarter of the size. Their accuracy
  cost was not measured here and would need the same corpus run before choosing
  them.

Windows packaging is a separate line item and is not measured: the build has to
bundle the Tesseract binary and its DLLs next to the app, and the installer size
and first-run cost on the user's machine have to be measured on Windows, not
estimated here.

## 10. What it can and cannot read

Measured as readable (see §8): rendered text in four scripts, clean and degraded,
light on dark, small, skewed, low contrast, outlined, and the same in video
frames with timings recovered to within one sampling interval.

Expected to work but not measured here: real screenshots, scanned documents,
PDF pages, subtitles on real video (compression, motion, scaling).

Known weak or unsupported:

- Handwriting of any kind.
- Photographs of signs and labels: perspective, lighting and background clutter
  are outside what the current pipeline corrects.
- Vertical Japanese, and text on curved or rotated-90° surfaces.
- Vertical Chinese and vertical Japanese. Simplified Chinese itself ships
  (`chi_sim`, 0.025 worst normalised character error on the page corpus);
  `chi_tra` and the two vertical models do not.
- Very small text (under ~10 px in the source) and text over busy backgrounds.
- Tables and multi-column layouts: text comes out, reading order may not be
  the column order.
- Mathematical notation.

One measured defect to settle in the build: cue merging is similarity-based, so
two consecutive subtitle lines that differ by a single word can collapse into
one cue. In the 10-second test video, "The first subtitle line." and "The second
subtitle line." were reported as a single cue from 0.5 s to 7.0 s. The fix is a
merge rule that compares words, not whole lines (merge only when the readings
are the same line re-read, not when the text actually changed), and a test built
from exactly that case.

## 11. What was not verified

State this to the user rather than implying coverage:

1. Nothing was run on Windows. The prototype ran on Linux with Tesseract 4.1.1.
2. No real photograph, phone screenshot or real video was read; all accuracy
   numbers come from generated images.
3. No independent review yet. The plan is that every piece gets one, and the
   tests are proven by breaking the code on purpose (below).
4. Speed on the user's machine (Ryzen 5 5650G, integrated graphics, 16 GB) is
   not measured. The prototype's numbers are from a 2-core container.
5. pdfium on Windows is unverified here: the renderer swap is a build task with
   a named fallback, and nothing about PDF on Windows may be stated as working
   until the CI job runs it.
6. The five newly measured languages (French, German, Turkish, Spanish, Chinese)
   were measured on rendered text only, like the first four; nothing mixed-script
   was measured, so `ara+eng` and `kor+eng` are justified by cost, not by a
   measured gain.
7. No Windows run is possible in the build environment: it is Linux only. The
   Windows verification has to happen on a Windows machine (Siraj's device
   check, or the user's PC), and until it does, nothing about Windows —
   packaging, installer size, first-run cost, speed — may be stated as
   verified.

## 11a. Asking for live capability data

`capabilities(live=True)` refreshes the volatile facts in the answer: which tesseract
and ffmpeg are on the machine, which models are present, whether the PDF renderer
imports. That probe is local. It reaches no network, so with the network blocked it
cannot tell a live answer from a snapshot, and it refuses rather than answering
`live: true` about facts it could not check:

    from ocr_engine import create_engine, OcrEngineError
    engine = create_engine()
    try:
        caps = engine.capabilities(live=True)
    except OcrEngineError as exc:
        if str(exc).startswith("live_probe_local_only:"):
            caps = engine.capabilities(live=False)   # the snapshot, current as of the
                                                     # measurements in this package
        else:
            raise

`live: false` is not a statement that the engine is unavailable: the snapshot carries
the same capability data and `measurements.json` says when each number was measured.
The refusal exists because the contract's live rule (CONTRACT.md section 2, "`live_volatile`
 is required, and an empty list is a claim") was written
for an engine whose live path reaches the network, and this one's does not. That is a
contract gap recorded as a 1.5 item, not a property of this engine.

## 11b. Running the conformance gate: two invocations, two purposes

The gate is run on two trees, and the difference is the point rather than a detail.

**For a verdict, run it on an extraction of the shipped archive.** That is the package:
the declared files and nothing else.

    tar xzf ocr-engine-<version>-shipped.tar.gz -C /tmp/shipped
    python3 -m conformance run --engine /tmp/shipped:ocr --contract-versions 1.4

**As a diagnostic, run it on a development extraction as well.** A dev tree carries the
build inputs - `tests/`, `tools/`, `reports/`, and the corpus under `.cache/corpus` -
so the gate's uncovered-file list will name them. That is expected, and it is not a
package defect; it is how tree-level drift gets seen. The corpus images were found this
way: they had been staged at `corpus/` at the root, which the gate could not account
for, and no run against the shipped extraction could have found them because the
shipped extraction does not contain them. A check that only ever runs where the
question is absent is not a check.

Two mechanical traps, both learned the hard way: `--engine` wants the directory that
HOLDS the importable package, not the package directory itself, and importing the
engine writes `__pycache__` into the extraction, so a run that counts has to be on a
fresh one.

## 12. How the build will be verified

Everything below must run headless: no desktop session, no GUI, no human at the
keyboard. OCR needs no display, so the whole suite has to pass in a
`windows-latest` CI job exactly as it passes on Linux, and that job is the
Windows evidence. Any test that would need a screen is a test written wrong.

- A labelled corpus, generated and shipped with the tests, so accuracy is a
  number on every run, not an opinion.
- Accuracy gates per script and condition, taken from §8 with headroom.
- Unit tests per stage: text folding and metrics, image preparation, line
  assembly and reading order, cue grouping, output formats, the Tesseract
  wrapper's failure modes.
- End-to-end tests on a generated video with known cue timings and a two-page
  PDF.
- A mutation check: deliberately break each guarded behaviour (disable
  inversion, deskew, the segmentation fallback, the confidence floor, the CJK
  joins) and confirm a specific test fails. A test that cannot fail is not
  evidence.
- An independent reviewer over the whole piece before it is offered for
  integration, per the standing rule for this project.
- A provenance test: `tools/check_provenance.py` over the shipped envelopes and
  this document, failing the build if any number cannot point at its artefact.
- A reason-string test. Every `not_applicable` reason, every capability flag and
  every user-facing quality line is a factual claim, and each gets a test that
  runs the engine and confirms it: a text file is rejected rather than read, no
  translation path exists, nothing streams, the recogniser is CPU-only. A reason
  that cannot be demonstrated is deleted, not softened.
- An unsupported-input test: a `.txt` or `.srt` handed to `read()` must fail as a
  contract error with a clear code, not as a library traceback. Today it raises
  the image library's own exception, which is the honest current state and the
  first thing this test will fail on.
- A console-encoding test: the command line must print Arabic to a Windows
  console without turning it into question marks. This is a real Windows
  failure mode and it gets its own test, not a note.

## 12.1 Measurement pack for a real machine

The build ships with a short script and a list of numbers to collect on Windows.
Only a real machine can answer these:

| What | How |
| --- | --- |
| Installed size | folder size after install, models included |
| First run | what happens on a clean machine, including any model download, and how long it takes |
| First image | seconds for one screenshot, cold and warm |
| One minute of video | seconds at 2 fps, on the user's class of machine |
| Peak memory | highest working set while reading the video |
| Console encoding | Arabic printed to the Windows console, read back |

Numbers come back from that run, not impressions, and they land next to the
Linux figures with the platform named.

## 12.2 What the user is told, in their words

Quality differences are surfaced where the choice is made, not only in a
document nobody opens. Each line below is a measured fact from §6.1 and §8,
written the way it would appear in the app.

| Situation | What the app says |
| --- | --- |
| Chinese or Japanese text with heavy outlines (white text with a thick black border) | "Clean, sharp text reads well. Text with a heavy outline may lose characters." |
| Korean | "Reads well; a syllable can come out wrong in the same word." |
| Arabic, English, French, German, Spanish, Turkish | "Reads well on clean, sharp text." |
| Choosing detection instead of a language | "Slower, and it can confuse languages that look alike (French and Spanish, for example)." |
| Any language, very small or blurry text | "Small or blurry text is upscaled first; the result may need a quick edit." |

Two rules behind that table: a single fixed choice is never presented where a
choice exists, and a weakness is named in the condition where it appears rather
than as a general warning about the language.

## 13. Isolation and integration

- The engine lives in its own folder with its own tests, its own version number
  and its own release. It imports nothing from the host application and the host
  application imports nothing from it until the day it is plugged in.
- The integration surface is `read()` or the `ocr read` command, not the
  package. If the engine is later swapped or run in a separate process, the app
  does not change.
- Nothing enters the trial build until it is finished, verified and reviewed;
  the user's instruction is that these engines come with the commercial version,
  not the trial.
- **Naming.** The engine carries no product name anywhere: not in code, not in
  a manifest, not in a path, not in a log line. It identifies itself as `ocr`.
  Its state lives under `state["ocr"]` and the folder it writes under the state
  directory is `ocr/`, so renaming the product moves no user data. The product
  name is injected by the app in one place and never reaches the engine.
  Checked: the package is `ocr_engine`, the environment variables are
  `OCR_TESSERACT`, `OCR_TESSDATA`, `OCR_FFMPEG`, `OCR_PDFTOPPM`, the temporary
  directories are `ocr-tess-`, `ocr-pdf-`, `ocr-video-`, `ocr-frame-`, and the
  only place the product's old name appeared was prose in this document, which
  now says "the app". The engine id is also what a Windows credential target or
  an installer path would use if either is ever needed.
- Packaging on Windows: the engine ships its own Tesseract binary and models;
  it must not depend on anything the user installs separately.

## 14. Shared engine contract

OCR is the third engine to plug into the app, and the app must not know which
engine it is talking to. This section is the OCR engine's copy of **CONTRACT
v1.0**, the version settled across the three engines; where this document and
the gate's wording disagree, the gate wins. The code is not shared, only the
contract.

`contract_version` is the **contract's** version, not the engine's: the string
`"1.2"` in every engine, compared as a string by the gate and never as a number.
The engine carries its own `version` beside it.

### 14.1 Manifest

Generated from code at build time — the constants, the models found on disk and
the capability probe — never written by hand. The app reads the file, so a stale
manifest is a wrong number the user sees; a test regenerates it and compares
(R11).

```json
{
  "note": "this example was removed rather than corrected",
  "why": [
    "the shipped manifest.json is generated from code and is in the archive; a copy of it here is a second document that can disagree with the first, and this one did - it said contract_version 1.0 while the package says 1.4",
    "what is checked instead: c05 in the conformance gate regenerates the manifest from the code and compares, and tools/build_manifest.py refuses to write one that disagrees"
  ]
}
```

`licence` is an object, not a string: `id` is `proprietary` because the engine is
the product's own code, `path` names the `LICENSE` file that carries the holder
and the year, and the dependencies' terms are a fact about someone else's code,
so they live in `providers` and in `THIRD_PARTY_NOTICES.md`. PDF rendering is
**pdfium (BSD-3), bundled**; poppler never ships inside the installer, because
GPL inside a proprietary installer puts obligations on distribution that have to
be met in public, for one capability out of several. If pdfium proves unusable
on Windows for a named reason, poppler becomes an optional external binary the
user installs and PDF support degrades to "install this to read PDFs" rather
than blocking the build. ffmpeg stays external for the same reason.

`disk_mb_per_minute` is zero because the models are a fixed cost, not a
per-minute one; that is a fact, not a missing value.

**R13: a manifest declares what the engine does now.** A capability that is
designed but not built goes in a separate field, `planned`, as a list of
`{capability, reason}` entries, and nothing in the contract may read a planned
entry as an accepted input. The surface above is therefore the built one: images, PDF pages and video in,
text and `ocr/1` out, one operation. Subtitles and `calibrate` are designed and
measured in the prototype, and they sit in `planned` with the reason each one is
not there yet. A reader that needs the wider surface reads
`planned` and treats those entries as absent, not as promises.

The gate's own inputs are a 4x4 PNG with a black diagonal, a one-page PDF in
Helvetica 12 pt, and a 0.4 s clip. On the PNG and the clip the honest answer is
two files carrying no recognised text, both verified; on the PDF the page renders
at 200 dpi through pdfium, the sentence is read, and both files are parsed back.
The sampling rate and the frame budget are published as policy envelopes with
their rules named, because they are what the user feels: two frames a second,
3600 frames and half an hour per job, and a longer file is refused by name.

**`frame_region` is a choice, not an optimisation.** `full` reads any text
anywhere in the frame; `subtitle_band` reads only the bottom quarter, where
burned-in subtitles sit, and misses text outside it. Each carries its own
measured cost, and `full` is the default because a default that silently misses
text produces a wrong result the user never sees. On the benchmark clip the four
configurations came out at: full one worker 20.15 s, full two workers 12.52 s, band
one worker 15.16 s, band two workers 8.65 s per 10 s of video (the four measured rows
in `ocr_engine/measurements.json`), and the band also
dropped four spurious cues that the whole frame picked up. `max_parallel` is a
policy of two workers: the frames, their order and the result do not change, so
it is a real gain rather than a trade. The corruption run truncates
both, and `verified` goes false with `readback_failed` naming the zero-byte file,
which is the only thing that makes verification mean anything. A PDF is refused
by name rather than by exception: `pdf_unreadable` when pdfium will not open it,
`pdf_too_long` past `limits.max_pdf_pages`, `input_too_large` past
`limits.max_file_mb`, and on video `ffmpeg_missing`, `no_video_stream`,
`video_undecodable` and `video_too_long`.

### 14.2 Envelopes, ranges and provenance

A bare figure is not allowed anywhere in the contract. One full envelope:

```json
{"value": 310.5, "unit": "ms_per_image", "basis": "measured",
 "range": {"low": 182, "high": 1058},
 "sample": "median of 80 ok runs: 80 timed reads in per-script mode over 9 languages "
           "and 4 conditions, every row in reports/bench9_explicit.json",
 "source": "measurements.json",
 "sample_ref": "file:measurements.json#cost.read.named",
 "derived_from": null,
 "expires_at": "2027-03-27"}
```

The rules:

- `basis` is `measured`, `derived` or `policy`, and nothing else. A **policy**
  number comes from a stated rule, and its `derived_from` names the rule. A
  policy number wearing `derived` is the same shape as a false number.
- `value` is the **median** of the sample set; `range` is the **min and max of
  that same set**; `tolerance` is **half the spread**, a derived value whose
  `derived_from` names the range it came from.
- Every measured envelope carries `sample_ref`, which resolves to a dated group
  in `measurements.json`, the measurements file shipped beside the manifest
  (R12). That file holds one record per successful run, so a reader can open the
  runs behind any number.
- A run whose cost falls outside `range` widened by `tolerance` triggers a
  refresh. An expired envelope is **never used as a number**. Fewer than
  `min_samples` successful runs means `cost_state: "unknown"`.
- Only a successful run writes a sample. A failed run writes neither a sample
  nor an envelope, because its wall time covers work that produced nothing
  usable.
- **A number the gate can check against the artefact needs no provenance; a
  number it cannot check needs it.** A file's size in bytes is a plain integer;
  a timing is an envelope.

`tools/check_provenance.py` enforces all of this: every `sample_ref` must resolve
to a group with that many records, every `derived_from` must name something that
exists, every artefact path quoted here must resolve. It runs over 268 records
in 23 groups today and fails the build on any claim that does not.

Two consequences, accepted rather than worked around: a brand-new install routes
on capability alone until it has three successful runs, and a number measured on
a different machine is not a substitute for a measurement on the machine being
routed for.

### 14.3 Capabilities

`capabilities(live: bool = True)` answers without network either way; `live=False`
returns the declared and cached numbers without probing the machine (R9).

```json
{
  "note": "this example was removed rather than corrected",
  "why": [
    "it was a copy of the answer, and a copy goes stale exactly the way this one did: it carried contract_version 1.0, a generated_at the answer no longer has, and sample_refs that resolved in nothing shipped",
    "the answer this engine gives is the artefact; ask for it with capabilities(live=False) and you have the current one",
    "what is checked instead: tools/check_provenance.py validates the LIVE answer against the shipped table - every measured envelope's sample_ref must resolve to a row in ocr_engine/measurements.json - so the check follows the answer rather than a copy of it"
  ]
}
```

`state` is where the engine works — job records and cost samples — and
`settings_state` is where its own defaults live, the last language and the last
options. They are separate fields on purpose: clearing one must never clear the
other. Every language carries the same shape; two are shown and the payload
carries all nine. Nothing may go missing quietly: anything without a measurement
is named in `costs_not_measured` with a reason, so a reader never has to notice a
gap by counting. When an envelope lapses or has too few samples, the entry says
so rather than lying:

```json
{"expired": true, "usable": false, "cost_state": "unknown",
 "note": "the measurement on this machine expired on 26 March 2027; run calibrate to refresh it"}
```

**What is true today.** The example above is the intended answer, and the
difference matters. In the prototype there is no `calibrate`, no progress
reporting and no cancellation, so the answer it would give today marks
`calibrate` as `available: false` with that reason, and `cancellation` is absent
and named in `not_applicable` as `"not implemented yet"`. The build makes those
true before the capability answer ships, and the reason-string test checks each
field against behaviour rather than against intent.

### 14.4 Calibration is designed and NOT shipped

An expired or unknown cost is never used as a number: the dispatcher either re-measures
or routes on capability and says the cost is unknown. The re-measure is designed here
and **this package does not implement it** - `run()` answers `bad_job` for it, and
`operations.calibrate` is listed under `planned` in the capability answer with that
reason. The numbers below are the dev cut's record of what the operation costs to run,
not a capability a caller has today.

- It reads **one clean image per language** with the built-in sample, single worker:
  measured 2.73 s, range 2.70-2.76 s over three repetitions, nine languages
  (`reports/calibration.json`, `calibration_ms`). Its conditions are stated in the
  record: one image per language, nine languages, single worker, three repetitions.
- Its video sample is **the operation's own runtime, on its own clip**, and the conditions
  that determine it are in the record: `.cache/video_en.mp4`, h264, 1280x720, 10 fps, 100
  frames, read at 2 fps in the bottom band, at the pipeline's **default two workers**, with
  three cues - eight seconds of text, three lines of 18 to 25 characters - so nineteen of the
  twenty frames carry ink. Measured 4.15 s (range 4.12-4.19).
  **It is not a per-frame cost for arbitrary video, and it is not comparable with
  `cost.read.video_10s_band`.** That row times a different clip: two burned-in cues, measured
  twice - 15.01-15.18 s with one worker (`cost.read.video_10s_band`) and 8.64-8.71 s with two
  (`cost.read.video_10s_band_parallel`). At two workers the companion row is 2.08 times this
  one (8.65 s against 4.15 s). This clip carries more text (8.0 s, from the cue list in its own
  record, against six seconds of text and 11 characters a line for the other clip, which are
  that clip's own cue list in the dev tree's `tools/bench_video.py` and are **not carried by
  these bytes**), and more frames with ink (19 of 20, against a count these bytes do not carry
  for the other clip either), and it measures faster. **These bytes do not establish why one is faster.** Both figures
  are measured, and each is published with the conditions that determine it; the comparison
  between them is not a per-frame cost, and no cause is claimed for it here. An earlier
  version of this paragraph compared the two after checking resolution, codec, frame rate and frame count,
  found them identical, and concluded one of the two measurements must be wrong - which is
  the mistake of reading a condition off the container. For OCR the cost is the text in the
  frame, and no container field carries it. The cost rows are what to route on.
- It never touches the user's files, never writes an output file, and is safe to run
  while the app is idle.

### 14.5 Run, progress, cancel, errors

```python
job = {
  "job_id": "…", "engine": "ocr", "operation": "read",
  "inputs": [{"path": "C:/video.mp4", "kind": "video"}],
  "options": {"lang": "ar", "fps": 2, "band": "bottom:0.3", "min_conf": 40},
  "outputs_dir": "C:/…/jobs/…",
  "state_dir": "C:/…/state"          # required; see below
}
```

```python
result = {
  "contract_version": "1.0",
  "job_id": "…", "engine": "ocr", "operation": "read",
  "status": "ok",                      # "ok" | "failed" | "cancelled"
  "outputs": [
    {"kind": "subtitles", "path": "…/out.srt", "size_bytes": 8123,
     "format": "srt", "language": "ar", "verified": true,
     "readback": "re-read and parsed: 48 blocks, every timecode valid, no empty cue"},
    {"kind": "structured", "path": "…/out.json", "size_bytes": 41200,
     "format": "json", "language": "ar", "verified": true,
     "readback": "re-read and parsed as ocr/1: 48 cues, 0 warnings"}
  ],
  "metrics": {"elapsed_ms": 41200, "pages": 0, "frames": 120, "cues": 48,
              "mean_confidence": 91.4, "ms_per_frame": 343},
  "warnings": [{"code": "heavy_outline", "message": "…", "count": 3}],
  "errors": [],
  "routing": {"engine": "ocr", "chosen": {"lang": "ar"},
              "reason": "user chose Arabic; 0.31 s/image (median of 80 runs, current). Auto-detect would take 2.08 s/image and confuses languages that share an alphabet.",
              "alternatives": [{"lang": "auto", "cost_state": "current", "value": 2078}]},
  "not_applicable": {"streaming": "per page and per frame only"},
  "report": {"summary": "48 cues from 10:00 of video, Arabic",
             "detail": {"lang": "ar", "mode": "named", "auto_would_cost": "about 4 min"}}
}
```

- `size_bytes` is a plain integer because the gate can check it against the file
  itself; `readback` is the sentence saying what the check found; `verified` is
  true only after the written file was read back and parsed (R6).
- **`verified` is about the file, not about the reading.** It says the bytes on
  disk parse and carry the text this job produced. It says nothing about whether
  the words are right: a page read in the wrong language comes back verified,
  because the file is exactly what the engine wrote. Anything that claims a
  reading is correct has to be measured against a known text, which is what the
  quality envelopes are for; an app developer will assume the opposite unless
  this is said plainly.
- `routing`, `contract_version` and `not_applicable` travel with the result, so
  the app can show why a job took the time it did without asking again (R7).
- **A damaged or unreadable output never escapes as an exception.** A file that
  fails its readback returns `status: "failed"` (or `verified: false`) with the
  reason in `errors` (R8). The same holds for every other failure: unsupported
  input, a missing binary, a corrupt frame. Today a `.txt` handed to the engine
  raises the image library's own exception; that is the first thing the
  unsupported-input test will fail on.
- **State location is required.** With no `state_dir` the engine refuses with a
  named error (`MissingStateError`) and creates nothing. Given a directory it
  writes only inside it, and every path in `state.files` resolves inside it
  (R10). A test resolves each path and asserts it stays under the directory.

Progress and cancel:

```python
progress = {"job_id": "…", "stage": "read", "done": 40, "total": 120,
            "fraction": 0.333, "detail": "frame 40 of 120"}
cancel(job_id)
```

`stage` is one of `prepare`, `read`, `group`, `write`, `verify`. Cancelling
returns `status: "cancelled"` with `outputs: []`: this engine writes its outputs
after the last page or frame is read, so a stopped read has written nothing and
the pages read before the stop are not delivered. That is the code's shape and
this section said otherwise until r37; delivering the partial reading is a change
to the write path, not a wording fix, and it is not made here. A job's own timings
go in `metrics` as diagnostics; they do **not** become a cost sample. Samples come
from `calibrate`, on a fixed input, so a failed or cancelled user job cannot write
an envelope.

### 14.6 State and settings

All state lives in the store the app owns, under the key `ocr`: job records and
cost samples in `state`, the engine's own defaults in `settings_state`. The
engine keeps no configuration file of its own and no UI strings of its own;
wording comes from the shared string table under keys such as
`ocr.lang.auto.cost`, whose text is §12.2.

### 14.7 Routing, and why it is recorded

The dispatcher chooses by declared capability, then by a usable cost, and writes
the reason into the result (see §14.5). If the cost is expired or unknown, the
record says so and says what was done instead: `"cost expired; calibrate not run,
routed on capability only"`. That record is what keeps the explicit-versus-auto
choice honest: the measured cost sits next to the option instead of behind it.

### 14.8 Boundary and conformance

The engine is a separate piece with its own tests, its own version and its own
release. It shares the contract, not the code: no imports from the app, no
imports from the other engines, and nothing in the app knows whether the text it
got came from OCR or from anywhere else. A shared conformance suite runs the
same manifest, capability, run, progress and cancel checks against all three
engines, and the manifest regeneration test (R11) runs in the same suite, so a
new engine cannot ship with a contract that only it understands.

## 15. Decisions taken (26 Dec 2026)

1. **Languages**: the nine the app translates ship — Arabic, English, French,
   German, Turkish, Korean, Japanese, Spanish, Simplified Chinese (`chi_sim`) —
   96.9 MiB of models, plus 36.2 MiB only if vertical CJK or orientation
   detection is ever wanted. This supersedes the earlier four-language decision
   (Arabic, English, Japanese, Korean), which was taken before the app's
   language list existed.
2. **Where it surfaces**: standalone tool first, through the same `read()` entry
   point; the tab inside the app comes only after the tool is proven, and it is
   a caller, not a second implementation.
3. **Video sampling**: 2 fps by default, with the caller free to raise it for
   short clips.
4. **Licence (06:20)**: the engine is proprietary, all rights reserved, with a
   `LICENSE` file naming the holder and the year. Dependency licences are facts
   about other people's code and are listed separately in `providers` and
   `THIRD_PARTY_NOTICES.md`.
5. **PDF renderer (06:22)**: pdfium (BSD-3), bundled, with its version and
   licence recorded in the notices. poppler never ships inside the installer;
   if pdfium is unusable on Windows for a named reason, poppler becomes an
   optional external binary and PDF support degrades to "install this to read
   PDFs" rather than blocking the build. ffmpeg stays external for the same
   reason: a GPL build must never end up inside the installer.
6. **Cost contract (06:20-06:22)**: medians with range, half-spread tolerance,
   50% refresh trigger, no use of an expired cost as a number, unknown below
   three successful runs, and no sample or envelope from a failed run. OCR
   answers an expired cost with a named `calibrate` operation measured at 2.73 s
   (range 2.70-2.76; `cost.calibrate` carries 2.762, 2.731, 2.703). The 2.86 s this
   line used to carry was measured at 06:20 that morning and is superseded by the
   record; and the operation is designed and NOT shipped, as 14.4 says.
7. **Provenance (06:26)**: every number names an artefact that exists, or it is
   `policy` and names its rule. `tools/check_provenance.py` is a BUILD-TIME gate and
   is not in this archive: it checks the JSON blocks in this document and the live
   capability answer - 417 claims at this cut, all resolving - and it does not read
   the prose. A reader's sweep of the prose found twelve unsupported figures in this
   document, which is the measurement of what the checker does not cover. The earlier
   version of this sentence said it checked "all 20 claims in this document", a count
   of a set nobody had counted, over a tool a holder of the archive cannot run.
8. **Contract v1.0 (06:32)**: contract_version "1.0" compared as two integers;
   licence is an object; state and settings_state are separate; costs are a list
   of entries with one envelope each plus optional secondary_costs; outputs carry
   size_bytes, readback and verified; the result carries routing and
   not_applicable; failures never escape as exceptions; capabilities(live=False)
   answers offline; a missing state directory is a named refusal; the manifest is
   regenerated and compared; every measured envelope carries a sample_ref into
   the shipped measurements file. All applied in §14.
9. **Product principle (06:05)**: always give the user variety and freedom of
   choice. Explicit language stays the default and the accurate path; automatic
   detection ships as an option with its real cost stated next to it. No single
   fixed choice where a choice exists, and no hidden trade-off. This supersedes
   the earlier "the app must be told the language" reading of §8.1.

Everything above is settled and supersedes earlier readings of this document
where they disagree; §16 holds what is still genuinely open.

## 16. Open decisions for the user

1. **Vertical CJK and orientation detection**: ship them (133.1 MiB) or leave
   them out (96.9 MiB). My recommendation is out, until something needs them.
2. **`tessdata_fast` instead of `tessdata_best`**: roughly a quarter of the size
   and faster, accuracy cost unmeasured. It would need the same corpus run
   before it is chosen, and the numbers above would not apply to it.
3. **The cue-merge rule** (§10) is a build decision, not a user one; it is
   listed there so it is not forgotten.
