# engine-link — handover

The app side of the shared engine contract: the Python layer the Windows app calls to use
the three engines (OCR, TTS, formats) through the contract only. It loads an engine from a
directory, asks what it can do and what that costs, chooses an engine and options with a
stated reason, runs one job, and treats the result document the engine returned as the
only truth. It never imports an engine's internals and carries no product name of its own:
the app injects that.

Verify this archive before trusting it:

    sha256sum -c INVENTORY.sha256      # every shipped file, from inside the archive
    python -m pytest -q                # 281 tests; what it prints depends on the machine

281 is the count that does not move. On a box with no engine packages and no PIL it prints
267 passed and 14 skipped; with PIL installed, the same bytes give 268 and 13. The 14 skips
are 12 real-engine tests (no packages configured), 1 Windows-only test of a descriptor's
text mode, and 1 that `pytest.importorskip("PIL")` removes. The categories are named because
a skip is an absence a count cannot show: a library missing for a reason that mattered would
make the suite quieter, and nothing in a line of numbers would say so.

## The three engines, verified on the bytes that were signed

| engine | archive sha256 (first 8) | build | declared shape | verified | that build's status today |
| --- | --- | --- | --- | --- | --- |
| OCR | `275b5a19` | `1.0.0+59d314cc1c09` | 12 declared paths, 3 directories, 61 files in the archive | yes | superseded; the newest OCR cut, r37 `1.0.0+92bad1e6c018`, has no mutation row |
| TTS | `925bad11` | `0.4.0+30f7f8c4f5bc` | 86 declared file paths, no directory, 87 files in the archive | yes | superseded; the newest signed TTS cut, r34 `0.4.0+c14acfd5e2e9`, is refused (gate `c19_live_volatile`), and r36 is not signed |
| formats | `0a2f12e1` | `1.3.2+547d1cd40f13` | 17 declared paths, 6 directories, 40 files | yes | superseded; the newest signed formats cut, r46 `1.3.2+8293e07ada59`, is signed but cannot ship (its `contract.capabilities` never compares the build identity, so on any other build it publishes 129 rows measured on another machine as current) |

**A row names what was run, the status column names what could ship, and they are different
questions.** The last column is the point of the table, so read it before the other five: **a
row here says what this layer was verified against, not what can ship.** None of the three builds above is a
build to ship today, and neither is the newest cut of any of the three. The statuses are:
*signed* (the bytes were signed and nothing since has displaced them), *signed but
unshippable* (signed, and a defect in those bytes means they must not be used), *refused* (a
cut that failed its own gate), *no mutation row* (the suite went green but nothing proved the
tests can fail, so the green is consistency about those bytes and not a signature), and
*superseded* (a later cut exists). **A green gate over a refused cut is a consistency result
about those bytes and nothing more** - the same rule the engines repository states in its
packages README, and the two must not disagree about what a version in a table means.

Each row was checked on the archive's own bytes: the quoted sha256, the manifest's
`build`, this suite's independent recompute over the same declaration, the coverage
checks, and four identity questions (a file at the package root must not move the identity
and must be reported; a file inside a declared directory must move it and must not be
reported; a `.pyc` inside a declared directory is a file like any other; `__pycache__`
inside one moves nothing). A different archive is a different row.

## The app side: what to pin, and what the app may read

**Pin this archive, at this version.** `engine-link` 1.3.50, at the commit `PROVENANCE.json` names. The
archive's own sha256 is reported with the hand-off rather than written here, because an
archive cannot carry its own hash; `PROVENANCE.json` inside names the version, the commit and
whether the tree was clean, and `INVENTORY.sha256` covers every shipped file.

**The contract version the app declares it reads is 1.4.** This layer implements 1.4 and reads
engines that declare 1.4 or 1.3. The two constants that say so are exported and named in
`CONTRACT.md` (`IMPLEMENTED_CONTRACT_VERSION`, `SUPPORTED_CONTRACT_VERSIONS`); a reader does
not have to take the version from a document that could lag the code.

**What the app may read, checked against the contract rather than against the code.** This
table is the output of asking `CONTRACT.md` for each name in `engine_link.__all__`:

| exported name | named in `CONTRACT.md` |
| --- | --- |
| `Brand` | **no** |
| `DEFAULT_SENTENCES` | **no** |
| `EngineLink` | yes (3) |
| `EngineHandle` | yes (2) |
| `EngineLinkError` | yes (1) |
| `IMPLEMENTED_CONTRACT_VERSION` | yes (2) |
| `SUPPORTED_CONTRACT_VERSIONS` | yes (1) |
| `Request` | yes (2) |
| `RouteRefused` | **no** |
| `Plan` | **no** |
| `RunOutcome` | yes (8) |
| `Capability` | **no** |
| `Cost` | **no** |
| `Quantity` | **no** |
| `Decision` | **no** |
| `Alternative` | **no** |

Nine of the sixteen names are not in the contract: `Brand`, `DEFAULT_SENTENCES`,
`RouteRefused`, `Plan`, `Capability`, `Cost`, `Quantity`, `Decision`, `Alternative`. They are
the layer's own types and words, and the contract promises behaviour rather than these names.
So the app has two honest routes: read only what the contract names, or read these knowing
they are the layer's implementation and that the contract does not promise them. The second is
what displaying a plan's cost needs today, and it is the reason the next revision of
`CONTRACT.md` should name `Plan`, `Cost` and `Brand` rather than leaving the app to reach into
types the contract is silent about.

**Two edges worth knowing before the app is built against this.**

- **The mutation table cannot cover the harness fix.** Removing `invalidate_caches()` from
  `tests/conftest.py` leaves the suite green about nine runs in ten, so an entry for it would
  be a green that cannot fail. Its evidence is the without/with arms and the 28-in-10 probe,
  not the table. An app-side mutation entry claiming to cover that line would be claiming
  something the table cannot do.
- **The `loader.py:430`/`:454` boundary claim is not mutation-proven.** It rests on a
  twenty-iteration probe run outside this archive, on a filesystem whose directory mtime
  ticks. That is evidence, and it is not table-covered.

## What a caller does, in three steps

```python
from engine_link import Brand, EngineLink, Request

link = EngineLink(engine_dirs=[ocr_dir, tts_dir, formats_dir],
                  state_root=app_state_dir,      # a writable directory the app owns
                  brand=Brand("YourApp"))        # the app's own name, injected here
link.discover()                                  # 1. load every package, report failures

plan = link.route(Request("read", {"image": page}, {"lang": "en"}))
#   ... or ask first: link.capability("ocr") and link.choices("read", inputs)
outcome = link.run(plan)                         # 2. run once, with progress= and cancel=

print(link.plan_sentence(plan))                  # 3. the sentence a person reads
print(link.outcome_sentence(outcome))
```

`link.run` takes `progress=` (one normalized event per engine event), `cancel=` (a
`threading.Event` or any callable) and `timeout=` in seconds. Every sentence a person
reads comes from `brand.py`, so the app's name and wording stay the app's.

**Offline machines.** A live refresh is something the app asks for: `EngineLink(live=...)`
defaults to false, so nothing pays for a probe unless it is requested. When it is requested
and there is no network, an engine may refuse by name instead of answering - OCR does, with
`live_probe_local_only`, because its probe is entirely local and cannot observe a blocked
network any other way. **Nothing needs catching**: the layer returns the snapshot with
`live` false and `live_refusal` set to the engine's own code, and every other call works
normally. That is the engine being available with a snapshot taken at the last measurement,
not the engine being down, and the app should not present it as an error. A refusal is kept
distinct from a genuine live failure, which is reported as a failure.

## What the integration needs from the app, which is not in this tar

- **A Python 3.10 or newer runtime.** This package is standard library only: no third-party
  packages, no build step, no native extension. It is packed and tested on 3.10 and that is
  the floor it is claimed for. The app needs nothing extra here: it runs Python 3.11
  (64-bit) and carries its own interpreter - PyInstaller `onedir` from `subflow_qt.spec`,
  then Inno Setup - and its `requirements.txt` states 3.11 as what the app and the build
  target, with every CI job pinned to 3.11 x64. No system Python is needed on the machine.

  One thing the frozen app already gets right: this layer runs each job in a spawned child
  process, and in a frozen build that child is the app's own exe. `subflow_qt_main.py`
  calls `multiprocessing.freeze_support()` as the first statement of `main()`, which is
  exactly what that needs, so nothing has to change for it.

  What the bundle does **not** get for free is the engines' own dependencies, because an
  engine is imported at run time from its directory and PyInstaller only collects what is
  imported at build time. The whole app-side list, exact:

  | what | where it goes | why |
  | --- | --- | --- |
  | `Pillow>=10,<13` | `requirements.txt` and the spec's collection | OCR imports it |
  | `pypdfium2>=4.28,<6` | same | OCR reads PDFs with it |
  | `numpy==2.2.6` | same | TTS pins it; OCR accepts `>=2.0,<3`; `ctranslate2` requires numpy with no upper bound, so this one line satisfies all three |
  | `edge-tts==7.4.2` | same | TTS's provider; brings `aiohttp`, `certifi`, `tabulate`, `typing-extensions` |
  | `tesseract.exe` | beside the OCR package (its root, `bin/`, or `vendor/`), or set `OCR_TESSERACT` to its path | OCR's external binary; its `tessdata` ships inside the package, so `OCR_TESSDATA` is optional |
  | the three engine directories | wherever the app keeps components, passed as `engine_dirs` | the engines are not in this tar |
  | a writable state directory | passed as `state_root` | one subdirectory per engine |
  | `Brand("SubFlow")` | injected at construction | no product name is compiled into the layer |
  | the call site | `discover()`, `route()`, `run()`, `plan_sentence`, `outcome_sentence` | the app's own code |

  PyInstaller will not find those four packages by itself, so they go into the spec's
  collection as well as into `requirements.txt`: `collect_all("PIL")`,
  `collect_all("pypdfium2")`, `collect_all("numpy")`, `collect_all("edge_tts")` - the
  module names, which are not all the package names.

  **The external binaries are found by the engine, not by the app's own lookup.** The app
  already ships `ffmpeg.exe` and `ffprobe.exe` in `build\tools` and finds them there for its
  own use, but an engine does not look in the app's folder. Each one resolves its binaries
  this way:

  | engine | lookup order |
  | --- | --- |
  | OCR | the argument it was given, then `OCR_TESSERACT`, then a copy beside the package (its root, `bin/`, `vendor/`), then `PATH`, then `Program Files\Tesseract-OCR` |
  | formats | the argument it was given, then `FORMATS_FFMPEG` / `FORMATS_FFPROBE`, then `PATH` |
  | TTS | `TTS_FFMPEG` / `TTS_FFPROBE`, then `PATH` |

  So the app has two working choices and should pick one: put its `tools` folder on the
  child's `PATH`, or set `FORMATS_FFMPEG`, `FORMATS_FFPROBE`, `TTS_FFMPEG` and
  `TTS_FFPROBE` to the shipped executables before running a job. For OCR, `OCR_TESSERACT`
  is the direct route; a copy beside the OCR package also works and deliberately wins over
  a system install, so an old system tesseract cannot read Arabic with the wrong model.

  **TTS needs a network connection.** Its default provider is an online service, so a
  machine with no internet can transcribe and burn with OCR and formats but cannot
  synthesise speech through TTS. That is what the engine does, not a defect in it.
- **The three engine directories on disk**, unpacked wherever the app keeps its
  components, and their paths passed as `engine_dirs`. The engines are not in this tar and
  are not embedded in the layer.
- **A writable state root** the app owns, passed as `state_root`; the layer keeps one
  subdirectory per engine there and refuses to share a directory between two engine ids.
- **A call site** in the app where it currently invokes an engine, replaced with the three
  steps above. If the app shows progress or offers a cancel button, wire `progress=` and
  `cancel=`; if it shows the app's name in engine sentences, inject `Brand`.
- **Nothing else.** No schema, no migration, no config file: the engine's manifest is the
  only description the layer reads, and it reads it from the package.

## What this cut does not claim

- **Windows is unrun on all three engines.** It is being run separately in the engines
  repository. Nothing here says the layer or the engines work there.
- **The engines' mutation tables are scoped rather than proved.** Each entry is scoped by a
  `-k` selector and the harness refuses a selector that selects no tests, so a red comes
  from the tests the entry names; the table reports red or green per entry, not which test
  failed or why, and the causal attribution of every entry was not audited. The honest
  reading is "each named selector went red and the control stayed green".
- **Four tests are skipped**, the same four as the previous signed cut: two Korean and one
  Japanese model, and one tesseract `psm-3` precondition. Nothing quietly stopped testing.
- **A different archive is a different row.** The three engine rows above name the bytes
  they were verified at; the layer's behaviour is the same for any package, but the
  verification does not travel to a package that has not been through it.
- **The identity of the build a cost table was measured on is the engine's to compare, not
  the layer's - and the layer inherits that comparison by reading the right entry.** The
  layer asks the engine's own entry for its capability answer: for formats that is
  `formats_engine.api`, `Engine.load`, whose `capabilities` splits the stored rows by build
  identity before publishing them, and it never calls `contract.capabilities` directly. On
  the signed r46 archive with every row of the table stamped to another machine, this layer
  reports 129 rows, all `unknown`, with the engine's own `not_measured_here` note carried
  beside each one and no number to route on; on the same table stamped for this machine it
  reports 129 `current`. Nothing in the layer does that work - the engine does, and the
  layer inherits it because it goes through `api`. A caller that reached
  `contract.capabilities` directly would lose it: that path publishes the same 129 numbers
  as current in both cases, which is the defect the newest formats cut carries. The layer
  itself has no field naming the build the numbers came from, so it cannot re-check one,
  and two engines' costs compared by the router are only as trustworthy as each engine's own
  identity comparison.
