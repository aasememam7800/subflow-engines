# What the layer requires of an engine, and what it promises the app

This is the effective contract of `engine_link`. It is written from the code, not
from the engines' own documents, and it says where the two differ.

## The trust model, first

**Loading an engine is running its code in the app's process.** The layer imports
the package the manifest names and calls it. Nothing here is a sandbox: an engine
is a trusted executable extension, exactly like a plugin, and a hostile engine can
do anything the app can. What the layer does is contain the engine's *outputs* —
the result document, the files it claims, the numbers it reports — so a broken or
lying engine cannot make the app claim a job succeeded. It does not contain the
engine's code, and this document does not pretend otherwise.

If an engine is ever untrusted, it needs its own process with restricted
filesystem, environment and network. The child process the layer already uses to
enforce deadlines is a step toward that, not a substitute for it.

## What the layer requires of an engine

1. **A manifest.** `manifest.json` in the engine directory, or a `manifest()`
   call on the object the entry returns. Required fields: `contract_version`,
   `id`, `version`, `operations`, `entry {module, factory}`.
2. **An entry.** `entry.module` names an importable module inside the package;
   `entry.factory` is a name, or a dotted path such as `Engine.load`. The factory
   takes the state location in a parameter called `state_dir` or `state_path`, or
   takes no state parameter at all.
3. **Three calls.** `manifest()`, `capabilities(live=False)`, and
   `run(job, progress=None, cancel=None)`.
4. **A capability answer** with `engine`, `version`, `operations`, `costs`,
   `min_samples`, and per cost row: `cost` (an envelope), `samples`, `expired`,
   `usable`, `cost_state`.
5. **A result document** from `run`: `status` in `ok|failed|cancelled`, `outputs`
   (a list of mappings), `errors` (a list of `{code, detail}`), `metrics` (a
   mapping), `report` (a path inside the job's `outputs_dir`, or a mapping, or
   null), `warnings` (a list).
6. **A cost is a measurement or it is not a cost.** An envelope with a finite
   non-negative value, an `expires_at` the layer can parse, and at least
   `min_samples` samples behind it. Anything else is unknown and is not routed on.

## What the layer promises the app

- **A verdict it made itself.** `Output.verification` is `layer`, `engine_only`,
  `partial` or `failed`. `layer` means: the file exists, is a regular file, is
  inside this job's workspace, is the size the engine claimed, its kind is one the
  manifest declares, the engine gave a readback sentence, and — where the layer can
  parse the kind — the bytes decode as text or parse as JSON. `engine_only` means
  the file passed every structural check and the layer cannot parse that kind
  (media): the engine read it back, the layer did not, and the record says so.
  `partial` means the job did not finish. `failed` means a check the layer made
  did not pass.
- **The engine's claim kept apart.** `Output.engine_verified` is only ever what
  the engine said. `RunOutcome.verified` is the layer's verdict: status ok, every
  output `layer`, and the result document present.
- **The result document is this job's.** It must be inside the workspace and
  written after the job started.
- **A deadline the layer holds.** The engine call runs in a child process. On the
  deadline the child is terminated and killed, and the outcome is `run_timed_out`
  with the elapsed time — not a hung app.
- **A cancellation the layer holds.** A cancellation requested before the result
  arrives makes the outcome `cancelled` even if the engine returned `ok`.
- **One job at a time.** The state root carries an OS file lock held for the
  duration of a run, across threads and across app instances.
- **A malformed result is a failure, not a traceback.** The result is validated
  before anything reads it, and the whole interpretation is guarded.
- **State where the app put it.** `<state_root>/<engine id>/`, with the id
  sanitised so two ids cannot collide and a Windows device name is not a
  directory. Containment is checked on resolved, case-folded paths, so a junction
  or a symlink cannot smuggle one directory into another.
- **An engine that changed under it is refused**, by a fingerprint of the package
  taken at load and checked before each run.

## What the layer does not promise

- It does not check that a media file's *content* is what the engine says: it
  cannot decode H.264 here. That is `engine_only`, and the record says so.
- It does not verify a cost by re-measuring it: an expired or under-sampled cost
  is reported unknown and the engine is routed on capability.
- It does not sandbox the engine (see the trust model).
- It does not decide for the user: an unproven language or a voice without a
  measured quality is offered and routed, with the fact stated in the record,
  because hiding an option that works is a worse failure than naming its limits.

## Contract 1.2, noted here and not yet enforced

Two rules the app's gate is adopting, which the layer will hold in its next pass.
Neither is enforced today because the engines do not satisfy them yet, and
enforcing them now would fail every dub:

1. **A slot is `(kind, language)`, and there is one file per slot.** At most one
   output per slot, and every kind must be one the operation's `produces`
   declares. Today TTS writes `dub_en.wav` and `dub_en.mp3` — two files of kind
   `audio` in one language — so the rule cannot be turned on before the engine
   changes.
2. **`report` is not a file kind.** A report travels inside the run result, not on
   disk. A file output declared as `report` is off-contract and will be a
   mismatch. Today TTS writes `report_en.json` and `report_en.md` as file outputs
   of kind `report`.

The containment rule the gate and the layer now share: resolve the path
(`os.path.realpath`), case-fold it (`os.path.normcase`), and require it to be the
job's `outputs_dir` or inside it. That is exactly what `run._inside` does, so the
two agree by construction.
