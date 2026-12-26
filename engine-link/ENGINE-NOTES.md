# What the three engine packages do differently, and what the layer does about it

Nothing here was patched around silently and nothing in the engine packages was
modified. Each item is either absorbed by one documented normalisation or
reported as a defect the engine should fix. The ones marked **engine-side**
should go back to whoever owns that package.

## Absorbed by the layer (the contract allows the shape, the engines differ)

1. **`inputs` has two shapes.** TTS reads a mapping keyed by kind
   (`{"subtitles": path}`); formats reads a list of `{"kind", "path"}`; OCR
   reads either. Both `CONTRACT.md` files state their own shape and they
   contradict each other. The layer passes one object (`jobs.EngineInputs`) that
   is a mapping keyed by kind and iterates as the contract's list of pairs, plus
   a `path` key when there is a single input. Tests assert all three readings.
   **Engine-side (contract):** settle the field in the contract text so a fourth
   engine does not have to guess.

2. **A wrong `inputs` shape raises instead of failing.** TTS raises
   `AttributeError: 'list' object has no attribute 'get'`; formats raises
   `AttributeError: 'str' object has no attribute 'get'`. The contract says a
   failed job is a normal outcome, not an exception. The layer catches the
   exception and reports `run_raised`, but **engine-side** both `run` calls
   should return `failed` with a `bad_job` code.

3. **`manifest.json` is optional in practice.** OCR 1.0.0 ships no
   `manifest.json`; its manifest is generated in code and exposed only through
   `create_engine(...).manifest()`. The layer discovers the entry from the
   contract surface (`create_engine`, `engine`, or a class with `load`) and
   records that it had to. **Engine-side (contract):** say whether the file is
   required; a loader that reads only the file would not see OCR at all.

4. **`entry.factory` is three things:** a function (`engine`), a factory
   (`create_engine`), and a dotted classmethod (`Engine.load`). The layer walks
   the dotted path.

5. **The state parameter has two names.** `state_dir` (formats) and
   `state_path` (tts, ocr), and TTS's `engine(**kwargs)` forwards them so the
   name is only discovered at call time. The layer tries the names the contract
   allows and lets the engine's own `TypeError` move it on.

6. **`not_applicable` is a mapping in TTS and a list of `{field, reason}` in the
   other two.** Normalised to a list of pairs.

7. **`costs_not_measured` is a list in TTS and formats and a mapping in OCR.**
   Normalised to a list of named members.

8. **`state.files` is a list in TTS and a mapping in the other two.**
   Normalised to a list of paths.

9. **`operations` in the capability answer carries different keys:** `{id,
   languages}` (tts), `{id, available}` (formats), `{id, available, reason}`
   (ocr). Normalised to `OperationState(id, available, reason)`; a missing
   `available` means available, which is what all three do.

10. **Cost units are four different things:** seconds per conversion
    (`s`), milliseconds per audio second (`ms per audio second`), per image
    (`ms_per_image`), per ten-second clip (`ms per 10 s clip`), per page
    (`ms per page`). The layer parses each into milliseconds per stated unit and
    turns it into a job estimate only when the request states the quantity the
    unit is per.

11. **`formats-engine` appends its own id to the state directory it is given**
    (`state_dir/formats-engine/...`), while TTS writes one file inside the
    directory it is given and OCR writes a subdirectory named by its key. All
    three end up under the directory the app supplied, which is the rule that
    matters, but the layout is three different layouts.

12. **OCR's capability answer reports `state.store` as the *parent* of its own
    directory** (it takes the dirname of the path it is given). Its `files` are
    correct. The layer shows the directory it gave and checks the engine's own
    files are under the app's root, rather than trusting `store`.

## Reported, not absorbed (engine-side)

13. **`formats-engine` has no current cost for anything.** All 158 cost rows in
    its capability answer carry `samples: 1`, and its own cost rule needs three
    ok runs, so every row is `cost_state: unknown` with `reason:
    undersampled`. The audit runs each row once. Either the audit should run a
    row `min_samples` times, or the answer should say that these are single
    observations. Until then the layer routes to it on capability and shows the
    cost as unknown — which is correct behaviour, from an engine that cannot
    currently answer the cost question.

14. **OCR's `frame_region.values[].purpose` is prose written for a person**
    ("reads only the bottom quarter, where burned-in subtitles sit: much
    cheaper, and text outside that band is missed"). The contract says no engine
    carries UI text. The layer prefers its own sentence for a known region and
    falls back to the engine's words, marked as the engine's, for one it does
    not know. The engine should publish a code and the app should own the
    sentence.

15. **`formats-engine`'s capability answer says `live: true`/`false` but its
    `capabilities()` takes no `live` argument** (it takes `store`), so "live"
    means "the audit's build matches the local ffmpeg" rather than "ask now".
    TTS's `live=True` calls the voice service. The same word means two things.

16. **TTS's `run` reports `report` as a path; formats reports it as
    `{decision: …}`; OCR reports `None` with a `not_applicable` reason.** The
    layer validates whichever it gets and treats a manifest that promises a
    `report` or `decision` kind as promising a document.

17. **The TTS clip-name collision found by the TTS review** (two runs into one
    state directory can share a clip filename and corrupt each other, returning
    success with the wrong output) is being fixed in the engine. The layer does
    not depend on the fix: every job gets a working directory of its own, and a
    run whose expected result document is missing is a failure regardless of the
    files on disk.

## One thing the layer does not check, on purpose

External binaries (`ffmpeg`, `ffprobe`, `tesseract`) are declared by the
engines and checked by the engines at run time, which returns
`binary_missing` with the install instruction. The layer does not look on
`PATH` itself: that would be a second implementation of what the engine already
does, and it would go stale the moment an engine bundles its own copy.

## The OCR models belong to the installer (a decision, not yet built)

Recorded before it becomes a surprise at packaging time.

- Tesseract and the nine `traineddata` files are about 134 MB. They do not travel
  through the engines' handover, so the engine resolves them from a sibling
  `tessdata` directory or from `OCR_TESSDATA`, and fails by name with
  `tesseract_missing` or `model_missing` when they are absent.
- The app ships the models inside its installer and points the engine at the copy
  it shipped, **preferring that copy over any system install**: a machine with an
  old system tesseract and no Arabic model must not silently read Arabic with the
  wrong thing.
- Today the layer needs no change for this: `options` is passed to the engine
  untouched, so the app can set `options["tessdata"]` to the path it installed and
  OCR's `run` already reads it. The installer's copy wins because the app names it.
- For the next pass: the engine should say **which copy it used** (path and
  version), and the layer should surface that in the record and in the app's own
  sentence, so a wrong-language read caused by the wrong tesseract is diagnosable
  rather than mysterious. Until the engine reports it, the layer cannot say it and
  must not guess.
- The installer grows by about 134 MB before the app's own weight. That is a real
  constraint on a Windows installer and belongs in the packaging plan, not in the
  layer.

## Two more, found while rebuilding the trust boundary

- **TTS writes a `.cache` directory inside its own package** (`tts_engine/.cache`,
  used for voice caching). The contract says an engine writes nothing beside its
  code; on a machine where the app is installed under Program Files that write
  fails, and it also means the package changes on disk after it was loaded. The
  fingerprint now covers it: `.cache`, `state` and `logs` came out of the
  exclusion list, so an engine that writes there is refused on its next run with
  `engine_changed`. That refusal is the forcing function, and this note is where
  the engine owner can see why it happens. In this build the cache was already
  present and unchanged across the five runner jobs, so no run was refused; the
  first engine that writes to it during a run will be.
- **`report_en.md` and `report_en.json` share the kind `report`**, so a check that
  goes by kind alone tried to parse the markdown as JSON. The layer now lets the
  format decide what a file is: `json` is parsed, a text format is decoded, and
  anything else is `engine_only`. Under contract 1.2 both files are also a
  finding: `report` is not a file kind, and a report belongs inside the run
  result.
- **No engine marks a primary output.** Every output from all three packages
  omits `primary`, so every `(kind, language)` slot it writes is a
  `slot_no_primary` finding. That is 10 of the 13 findings in `CONTRACT.md`, and
  it is the whole of OCR's six. Marking one file per slot `"primary": true` is a
  one-line change per job and is what turns the slot rule on for good.
- **`formats-engine` reports its conversion as kind `media`**, which its manifest
  declares and contract 1.2 does not allow: a file output is `audio`, `video` or
  `subtitles` by intent. Both checks run, so it passes the manifest check and
  fails the file-kind one, which is exactly why the two are kept apart.


## Found against the engines at cb1c290 (the first run on packages newer than the archives)

- **`inputs` is settled: a list of `{kind, path}`, and all three engines refuse
  anything else by name.** OCR: "inputs must be a list of {kind, path}, not
  EngineInputs". TTS: "inputs is a mapping with [...]; contract v1.1 sends a list
  of {kind, path}, and this engine reads that list only". Formats: "inputs must
  be a list of {kind, path}, not a mapping". The layer's tolerant object, which
  answered both readings while the field was unsettled, became the thing they
  reject; it is gone and `build_job` sends the plain list.
- **formats-engine's output kind moved and its manifest did not.** Its conversion
  now returns kind `video` while `produces` still declares `media`, so the
  layer's declared-kind check refuses the job with `output_kind_unknown`. The
  output is right and the manifest is stale; the engine should declare `audio`,
  `video` and `subtitles` by intent.
- **The OCR video read is racy with two workers.** On one clip it raised
  `FileNotFoundError` on a frame it had written itself
  (`ocr-video-*/window-0000000/frame_000008.png`) and on the next run it
  succeeded. The layer reports what came back either way; the race is the
  engine's.
- **The 13 conformance findings are gone.** Every slot in every job now has a
  primary and no file output uses `report` or `media` as its kind, so
  `conforming` is true for every job that completes. The report/enforce switch
  can be flipped when the two engine defects above are fixed, because a job that
  fails structurally never reaches the switch.
- **OCR ships a `manifest.json` now**, so the no-file discovery path is exercised
  only by the stub package.
- **formats-engine has current costs now** (three audit passes), so the layer
  routes on measured numbers there instead of on capability alone.
