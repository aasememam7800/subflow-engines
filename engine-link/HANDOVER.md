# engine-link — handover

The app side of the shared engine contract: the Python layer the Windows app calls to use
the three engines (OCR, TTS, formats) through the contract only. It loads an engine from a
directory, asks what it can do and what that costs, chooses an engine and options with a
stated reason, runs one job, and treats the result document the engine returned as the
only truth. It never imports an engine's internals and carries no product name of its own:
the app injects that.

Verify this archive before trusting it:

    sha256sum -c INVENTORY.sha256      # every shipped file, from inside the archive
    python -m pytest -q                # 229 passed, 12 skipped with no engines loaded

## The three engines, verified on the bytes that were signed

| engine | archive sha256 (first 8) | build | declared shape | verdict |
| --- | --- | --- | --- | --- |
| OCR | `c58755c5` | `1.0.0+c847c6aeef25` | 12 declared paths, 3 directories, 59 files | verified and signed |
| TTS | `281a9bba` | `0.4.0+e34d90f21d06` | 83 declared file paths, no directory | verified and signed |
| formats | `0a2f12e1` | `1.3.2+547d1cd40f13` | 17 declared paths, 6 directories, 40 files | verified and signed |

Each row was checked on the archive's own bytes: the quoted sha256, the manifest's
`build`, this suite's independent recompute over the same declaration, the coverage
checks, and four identity questions (a file at the package root must not move the identity
and must be reported; a file inside a declared directory must move it and must not be
reported; a `.pyc` inside a declared directory is a file like any other; `__pycache__`
inside one moves nothing). A different archive is a different row.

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
