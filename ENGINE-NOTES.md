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
    unit is per. **A unit may also sit beside the envelope rather than inside
    it:** an engine with a state instead of a number has no envelope to put it
    in, and `formats-engine` publishes `"cost": null` with `"unit": "s"` at row
    level, which is the only shape its gate accepts (an envelope carrying a null
    value is refused, a path one level inside an envelope is read as a field
    that does not apply, and a `cost` that is a dict is read as this row
    carrying a cost). The layer reads the envelope's unit first and the row's
    only when the envelope states none.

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
- **The build identity is a digest over the declaration, and all three now read
  it rather than the tree.** A declared directory means its subtree; a file
  outside every declared path does not enter. Checked on copies with a file
  planted in both places, against this suite's own recompute over the same
  declaration (`tests/test_real_engines.py`). TTS r23 walked the package root and
  moved when any stray appeared beside it; r25 declares 83 file paths and is
  stable. formats r37 declares 17 paths, 6 of them directories (`data`, `docs`,
  `formats_engine`, `reports`, `tests`, `tools`), which expand to 40 files, and
  its identity matches that expansion in every state tried, including a `.pyc`
  planted inside a declared directory.
- **OCR's identity skipped `.pyc` by suffix** in `9590c4e0…` (build
  `1.0.0+730939f68b87`); fixed in `c58755c5…` (build `1.0.0+c847c6aeef25`), where a
  `.pyc` inside the declared `docs/` directory moves the identity to `998bdbbefeb6`
  exactly as this suite's recompute does, a plain file there gives `8d482a47f919` from
  both, a file at the root moves neither and is reported undeclared, and `__pycache__`
  inside `docs/` moves neither. The old text follows for the record: A plain file added inside its declared `docs` directory
  enters the identity and matches this suite's recompute; a `.pyc` added in the
  same place does not, so its build covers less than its declaration says it
  ships. Python only writes bytecode into `__pycache__`, so the component rule
  costs nothing; the suffix rule is a hole one file at a time. Reported to the
  fleet, not compensated for in the layer.

## Engine verification, 26 December 2026

Every row is checked on the archive's own bytes: the sha256 the sender quoted, the
manifest's `build`, this suite's recompute over the same declaration, coverage
defects, and the identity questions in `tests/test_real_engines.py`.

| engine | archive | declared build | identity shape | verdict |
| --- | --- | --- | --- | --- |
| OCR | `275b5a19…` | `1.0.0+59d314cc1c09` | 12 declared paths, 3 of them directories, 60 files | **verified and signed** |
| TTS | `925bad11…` | `0.4.0+30f7f8c4f5bc` | 86 declared file paths, no directory | **verified and signed** |
| formats | - | - | - | **no signed row that passes its own gate today**: r39 `0a2f12e1…` is superseded, r41 `a4431a47…` fails 1.4.5 on c04 and c19, r43 `3ed19afc…` is cut and with the reviewer |

Superseded today, kept so a hash is never mistaken for a current result:

| archive | build | why it is not the current row |
| --- | --- | --- |
| OCR `c58755c5…` | `1.0.0+c847c6aeef25` | signed, then superseded by `275b5a19…`, which moves the live-network guard into `docs.py` so both entry points inherit it and bounds it at 0.25 s |
| OCR `a284bd6b…` | `1.0.0+aa6c05f4414e` | **never signed**: its `docs.capabilities(live=True)` answered live with no network guard, found by its reviewer before signing, and it was recut |
| TTS `281a9bba…` | `0.4.0+e34d90f21d06` | signed, then superseded by `925bad11…` (86 declared paths, five live-volatile paths) |
| formats `6f399dbd…` | `1.3.2+703e6b42e1e9` | signed, then superseded by `0a2f12e1…`, which removes `work` from its exclusion set and makes its declared-set check and its build use one rule |
| formats `0a2f12e1…` | `1.3.2+547d1cd40f13` | signed, then superseded by r41 and r43: r41 `a4431a47…` fails its own gate on c04 and c19, and r43 `3ed19afc…` / `1.3.2+28f39a1e6902` is with the reviewer |

Two shapes, two sets of questions. A file-only declaration can only be asked what
must *not* enter, because nothing in it names a directory and so there is no subtree
for a file to be inside of. A declaration that names a directory is asked both: a
file inside the declared subtree must enter, and `__pycache__` inside it must not.

**Standing instruction for any value checked against a recompute.** The recompute is
written from the contract's rule, never from the engine's code. A recompute transcribed
from the implementation checks the implementation against itself: a defect in the rule
then appears identically on both sides and passes, which is exactly how the `.pyc`
suffix rule survived a signature. This was found the hard way in this suite - a
comparison that forgot the `<version>+` prefix flagged two correct packages, and the
defect was in the comparison.

**The exclusion set is not one rule across the fleet.** Each engine's set matches its
own packer, and the packers differ:

| engine | build excludes | packer removes |
| --- | --- | --- |
| OCR | `__pycache__`, any `*.pyc` by suffix, any file named `manifest.json` (measured on `c58755c5…`; `275b5a19…` was not re-examined for this) | no packer ships in the package |
| TTS | nothing: the declaration is 86 files, so nothing else can enter | `__pycache__`, `*.pyc`, `.pytest_cache`, `out/` |
| formats | `__pycache__`, `.git`, `work` by component | the same three, before packing |

Because the packers delete those names, no shipped archive contains them and the three
agree on archives - which is why every earlier check agreed. They disagree only on a
working tree, where a checker recomputes: OCR counts a `.git` file that the contract
says to exclude and drops a `manifest.json` in a subdirectory that the contract says to
count, and formats drops a `work` directory that the contract does not name at all.
CONTRACT 1.4 section 4 says to exclude `__pycache__`, `*.pyc` and `.git`, and the
manifest itself; `*.pyc` by suffix is the wording that produced the OCR defect, and it
should read as the directory component.

A declared path that is a symlink to a directory is followed by the engine and by this
suite's recompute alike: the target's contents are hashed under the declared path. Both
agree, so a link cannot make the two numbers differ - but a link pointing outside the
package makes the identity cover files that are not in the archive, which is worth
knowing before trusting a tree-checked value.

**The exclusion set is a contract constant, decided.** A per-package exclusion set
would let a package hide a file from its own identity, and two packages whose
identities are computed over different sets are not comparable. The constant is: skip
a path with a component named `__pycache__` or `.git`, skip the manifest at the package
root only, and skip nothing by suffix. A compiled file anywhere else is a shipped file,
is measured, and shipping one is a finding. A packer's job is to make the tree match
the declaration; it does not get to define what the identity means.

The engine contract's section 4 still says "excluding `__pycache__`, `*.pyc` and
`.git`", which read literally is the wording that produced the OCR defect. It is
corrected in the next revision rather than now, because all three engines are mid-cycle
and a reissue would mean three re-verifications for a wording fix. Until then the gate
is what stops a literal reading, and a package that reads the old sentence literally is
a finding to report rather than something to work around here.

Both placements, measured, because the two have opposite correct answers and a check
that tests one proves nothing about the other:

| placement | identity | reported undeclared |
| --- | --- | --- |
| a file inside any of the six declared directories (`data`, `docs`, `formats_engine`, `reports`, `tests`, `tools`) | moves, all six | no: the directory declares it |
| a file at the package root | does not move | yes |
| `work/x.txt` at the package root | does not move | yes |
| `work/x.txt` inside a declared directory | moves | no |
| `__pycache__/` inside a declared directory | does not move | no: the constant skips it |

The six-directory row is measured on r39 and reproduces the reviewer's result
independently: `data` 14e81c234809, `docs` 9a35dbea96a5, `formats_engine` 9f2b7c7ce973,
`reports` 2d49fed596ce, `tests` ea273093e56b, `tools` ad4d51c0a681, each equal to this
suite's recompute and none reported undeclared. `work` moved from "dropped by the
build" in r37 to "content when it sits inside a declared directory, and reported when it
sits at the root" in r39.

The one observable change from r37 to r39, named rather than inferred: a file placed in
`data/work/` left r37's identity at `703e6b42e1e9` and moves r39's to `3892048db9f8`,
where this suite's recompute agrees. Everything else is unchanged: a `.pyc` inside a
declared directory moved both before and after, a file outside every declared path moved
neither, and `__pycache__` inside a declared directory moved neither. Because the
declaration is identical across the two cuts, the build's move from `703e6b42e1e9` to
`547d1cd40f13` is attributable to the exclusion set and to nothing else.

formats r39 closes the `work` divergence: its `TREE_SKIP_DIRS`
is `__pycache__` and `.git` and nothing else, and its declared-set check and its build
now use one rule with no suffix anywhere. The build value moved from `703e6b42e1e9` to
`547d1cd40f13` over an unchanged declaration, which is what a changed exclusion set must
do: a number that did not move there would be the finding, not the other way round.

A declared path that resolves outside the package root is refused at load as an
untrustworthy declaration: lexically by a `.` or `..` component or an absolute entry,
and on the filesystem by resolving both ends, because a declared directory that is a
link pointing out of the package makes the identity cover files that are not in the
archive and no comparison between two implementations can see it.

## What this cut does not claim

- **Windows is unrun on all three engines.** It is being run separately in the engines
  repository. Nothing here says the layer or the engines work there.
- **The engines' mutation tables are scoped rather than proved.** Each entry is scoped by
  a `-k` selector and the harness refuses a selector that selects no tests, so a red comes
  from the tests the entry names; the table reports red or green per entry, not which test
  failed or why, and the causal attribution of every entry was not audited. The honest
  reading is "each named selector went red and the control stayed green".
- **The four skipped tests are the same four as the previous signed cut**: two Korean and
  one Japanese model, and one tesseract `psm-3` precondition. Nothing quietly stopped
  testing.
- **The three engines are verified on the bytes they were signed at**, listed in the table
  above. A different archive is a different row.

## Product facts for the app side, as of 26 December 2026

- **TTS needs a network connection**: its default provider is an online service. OCR and
  formats run offline. A machine without internet can read and burn, but cannot synthesise
  speech through TTS.
- **The app's Qt build calls itself experimental.** `subflow_qt.spec`'s header says
  "EXPERIMENTAL - not tested on Windows yet", so the integration target is itself mid-rebuild
  and the layer sitting as an artefact until the owner returns is the right place for it.
- **The app carries its own Python 3.11 (64-bit)**: PyInstaller `onedir` from
  `subflow_qt.spec`, then Inno Setup. It calls `multiprocessing.freeze_support()` as the
  first statement of `main()` in `subflow_qt_main.py`, which is what this layer's spawned
  worker needs in a frozen build. No system Python is required on the machine.
- **The engines' dependencies are not collected by PyInstaller**, because engines are
  imported at run time from their own directories: `Pillow`, `pypdfium2`, `numpy==2.2.6`,
  `edge-tts==7.4.2` and the `tesseract` binary have to be added by the app. `ffmpeg` and
  `ffprobe` are already there.
- **Each engine finds its own external binaries, and none of them looks in the app's
  folder.** OCR: argument, `OCR_TESSERACT`, a copy beside the package (root, `bin/`,
  `vendor/`), `PATH`, then `Program Files\Tesseract-OCR`. formats: argument,
  `FORMATS_FFMPEG`/`FORMATS_FFPROBE`, `PATH`. TTS: `TTS_FFMPEG`/`TTS_FFPROBE`, `PATH`. The
  app ships ffmpeg and ffprobe in `build\tools`, so integration means putting that folder on
  the child's `PATH` or setting those four variables; there is no bundled-path fallback in
  formats or TTS, by their own design.
- **TTS's `_tool` docstring contradicts its code.** It says "PATH first, then the named
  override" and the code checks the override first, then `PATH`. The behaviour is the
  sensible one; the sentence is wrong. Engine-side, reported rather than worked around.
- **OCR refuses a live refresh by name when there is no network.** `capabilities(live=True)`
  raises with a message beginning `live_probe_local_only:`, because contract 1.4's live rule
  requires `live=True` to either answer `live=false` or refuse with a named code, and OCR's
  probe is entirely local so it cannot observe a block any other way. Its `live_volatile` is
  `["$.live_probe"]` and seventeen values under it differ between the snapshot and a live
  answer (ffmpeg, pdfium, ready, tesseract's version and twelve model names). The layer
  treats the refusal as a refusal: the snapshot comes back with `live` false and
  `live_refusal` set, and a genuine live failure still reads as a failure.
- **a284bd6b carries the four identity answers and one hole.** Measured on its own bytes:
  build `1.0.0+aa6c05f4414e`, 12 declared paths, 60 covered files, no defects, and the four
  placements as the constant says (root strays move nothing and are reported; a file inside
  `docs/` gives `d4ef3838954b` from both; a `.pyc` there gives `976776fa3bee` from both;
  `__pycache__` moves nothing). The hole: `ocr_engine.docs.capabilities(state, live=True)`
  answers `live: true` with no network guard, while `engine.capabilities` calls
  `_require_network()` and refuses with `live_probe_local_only`. The contract surface is the
  engine object, which is what this layer calls, so the layer is not exposed; the module
  function is the package's own API and is being recut.
- **Decision: the layer does not cache a refusal.** A machine that regains the network
  should recover without a restart, and a cache would turn a transient outage into a stuck
  state. The price is a delay per ask, and the fix for that belongs at the source - the
  engine's guard - rather than in a cache here that hides it.
- **A refusal is not proof that the network is blocked.** A guard that probes one address
  cannot tell "the network is down" from "this network blocks the address I probe":
  corporate firewalls, captive portals and DNS filtering all look the same from inside. A
  false refusal is therefore possible, and what makes it harmless is this layer's fallback -
  the snapshot comes back and says so - not the guard being right. The builder has been
  asked to probe no fixed host and to bound the attempt to a few hundred milliseconds.
- **A refused live refresh can cost a couple of seconds.** OCR's guard opens a connection to
  `1.1.1.1:53` with a two-second timeout, so on a machine with no network each `live=True`
  ask waits for it before refusing. The layer does not cache a refusal, because a machine
  that regains the network should recover; the app should ask for live only when it wants
  fresh numbers, and `EngineLink(live=False)` is the default for exactly that reason.
- **OCR `275b5a19…` moves the live guard to `ocr_engine/docs.py` and bounds it.** Both entry
  points now inherit it: with the network simulated blocked, `docs.capabilities(state,
  live=True)` raises `OcrEngineError` with `live_probe_local_only:`, verified here rather
  than read. The attempt is `socket.create_connection(("1.1.1.1", 53), timeout=0.25)`, so the
  two-second cost is gone. The host is still fixed, so the false-refusal residual stands: a
  firewall that drops `1.1.1.1:53` makes the engine refuse live on a working network, and the
  layer's fallback is what makes that harmless.
- **Owed by OCR at its next cut** (signed at `275b5a19…`, so a text change waits for a cut
  that is owed anyway): the refusal sentence currently says "with the network blocked it
  cannot answer as live", which is a claim about the machine the guard cannot make - a
  firewall that drops the address it tries looks identical from inside. The replacement,
  agreed: "the network could not be reached from here; a firewall that drops the address
  this probe tries looks the same as no network". No branch, no new call, same length. The
  same cut carries the reserved-name check that currently sits below `os.makedirs`, so a
  refused job creates the outputs directory and then refuses.
- **TTS declares five live-volatile paths**: `$.languages`, `$.languages_note`,
  `$.voice_catalogue`, `$.costs_not_measured`, `$.not_applicable`. `languages` keeps the same
  nine rows in both modes, so a renderer does not have to branch on the mode. TTS has no live
  refusal.

## The one place the layer could meet the import finder's cache (loader.py:430 and :454)

A boundary rather than a defect, written down so that whoever adds the path finds the note
with the code - and with both call sites in it, because a note that names one leaves the
other live.

`_import_engine` loads an engine's top module with `spec_from_file_location` and
`exec_module`, which bypasses the import finder entirely, so a package written into a
directory that was already scanned still imports. A **submodule** of a package that is
already in `sys.modules` is different: it goes through `importlib.import_module`, and the
finder caches each path entry's directory listing, re-reading it only when the directory's
mtime moves. `loader.py` reaches that twice - `:430`, the early return when the package is
already imported from this directory, and `:454`, the alias path.

**Measured, and it is filesystem-dependent rather than erratic.** The review ran the
three-case sequence twenty times on each filesystem: 20 failures in 20 on `/tmp` (ext4), 0 in
20 on its `fuse.rclone` mount, same code and same sequence; at every failure the finder's
cached mtime equalled the current one with `late.py` present in the listing, so the stale
state was printed rather than inferred. On this machine the same sequence imported the late
submodule every time, 0 in 20, which is what a filesystem does when the directory mtime moves
on every create.

**The remedy is one helper both call sites use, not one line.** On the extracted 1.3.39
archive, twenty iterations each on `/tmp`: unpatched, 20 in 20 and 19 in 20 failures;
`invalidate_caches()` above `:454` only, 1 in 20 in each of three runs and always the first
iteration, which is the one that takes the `:430` early return; above both, 0 in 20 in each of
three runs. Loading the submodule by spec instead should work for the same reason the top
module does, and that one was **not** measured, so it is named here as an unmeasured
alternative rather than offered as an equal.

It cannot fire today. Reaching it needs a file written into an engine package after that
package's first import, and the layer's own fingerprint already reports that as a finding
before any second import could happen - `engine_changed`. If a future cut loads a submodule
that the engine writes at run time, the fix is the helper above both call sites, and the test
is the three cases in this note run on a filesystem whose directory mtime ticks.

**What none of this explains.** The suite's rate: the same two `make_engine` calls in a plain
process failed 0 times in 20, the affected test alone failed 0 times in 40 with the line
removed, and the same test inside its file fails about 1 in 10. Nothing in the session calls
`invalidate_caches` - measured, zero calls. The mechanism is measured at this boundary; the
suite's rate is not explained by it, and this note does not pretend otherwise.
