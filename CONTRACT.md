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

**Where the boundary actually starts.** The child process covers the *run*. The
manifest and the capability answer are read in the app's own process: the loader
imports the package and calls its factory there, because the app has to know what
the engine can do before it can decide anything. The job itself is built and run
in the child — the child imports the module, calls the factory again and calls
`run`, so no part of a job executes in the app's process. This is acceptable
because a package has to be trusted to be loaded at all (that is the trust model
above), not because import-time code is safe: an engine's import-time code runs
with the app's rights, and the layer cannot prevent that without a sandbox it
does not have. An app author reading "the engine runs in a child process it owns"
should read it as "the job runs there"; the load does not.

**There is one run path.** An earlier build had an in-process branch beside the
child process, kept as a test seam; a later one renamed it, which is worse than
either keeping or removing it, because a seam that survives under another name is
how a report and a review come to disagree about the same package. It is gone.
A second run path is not to be added back under any name.

## What the layer requires of an engine

1. **A manifest.** `manifest.json` in the engine directory, or a `manifest()`
   call on the object the entry returns. Required fields: `contract_version`,
   `id`, `version`, `operations`, `entry {module, factory}`. A manifest without
   `contract_version` is refused: a document that does not say which contract it
   follows cannot be checked against one. `kind` is a free, non-empty string
   naming the engine's family for a person reading the manifest; it is not an
   enum, no decision reads it, and a present value that is empty, whitespace or
   not a string is refused while an absent one is a note.

   **The shipped file is a snapshot, and it is never the last word.** When a
   package ships a file and also answers `manifest()`, the layer reads the file
   and then asks the engine, and compares the two in two parts.
   `contract_version`, `id`, `name`, `version`, `kind`, the operations with the
   kinds they accept and produce, and the way in are the same on every machine
   by construction: a difference there is a real disagreement, it is named in a
   note, and `EngineInfo.manifest_disagreements` lists the fields.
   `accepts[].formats` and `produces[].formats` are a snapshot of the toolchain
   the file was generated against - the formats engine counts its extensions
   from the installed ffmpeg - so they are compared kind by kind and never as a
   total, a difference there is expected, and it is recorded in
   `EngineInfo.manifest_snapshot_differences` rather than noted. Either way the
   runtime answer is the one used, and `EngineInfo.manifest_source` says which
   document that was. Nothing in the layer caches the shipped file as a
   capability: an artefact built on another machine is evidence about that
   machine.
2. **An entry.** `entry.module` names an importable module inside the package;
   `entry.factory` is a name, or a dotted path such as `Engine.load`. The factory  <!-- example -->
   takes the state location in a parameter called `state_dir` or `state_path`, or
   takes no state parameter at all.
3. **Three calls.** `manifest()`, `capabilities(live=False)`, and
   `run(job, progress=None, cancel=None)`. The layer passes only the keyword
   arguments a callable accepts. There is one run path — the child process — and
   no in-process branch beside it.
4. **A capability answer** with `engine`, `version`, `operations`, `costs`,
   `min_samples`, and per cost row: `cost` (an envelope), `samples`, `expired`,
   `usable`, `cost_state`. An answer in the wrong shape is a failed answer, not a
   crash: a live query falls back to the stored answer with a note, and a stored
   answer that cannot be read makes the engine unusable with `capability_failed`.
   The unit a row states may sit inside the `cost` envelope or beside it at row
   level, because an engine with no number to publish has no envelope to put it
   in: a row carrying `cost: null` with `"unit": "s"` beside it states the same
   unit as an envelope's `unit` for the same pair. The layer reads the envelope
   first and the row only when the envelope states no unit at all, and a row with
   no unit in either place carries an empty unit rather than failing.
5. **A result document** from `run`: `status` in `ok|failed|cancelled`, `outputs`
   (a list of mappings), `errors` (a list of `{code, detail}`), `metrics` (a
   mapping), `report` (a path inside the job's `outputs_dir`, or a mapping, or
   null), `warnings` (a list). The job's identity is the layer's: an engine that
   writes another `job_id`, `engine` or `operation` into its document does not
   rename the job, and the record notes the disagreement.
6. **Every output carries a kind, and it is one of the six file kinds.** See
   "Contract 1.2" below. `report` and `media` are not among them.
7. **A cost is a measurement or it is not a cost.** An envelope with a finite
   non-negative value, an `expires_at` the layer can parse, and at least
   `min_samples` samples behind it. Anything else is unknown and is not routed on.

## What the layer promises the app

- **Two verdicts, not one.** `Output.verification` is `layer`, `engine_only`,
  `partial` or `failed`. `RunOutcome.verified` is the layer's own check of the
  files: status ok, every output `layer`, and the result document present. A job
  can be `verified` and still not `conforming` — its files passed every check the
  layer can make and still break contract 1.2's output rules. The app must read
  both, and the README shows where.
- **The engine's claim kept apart.** `Output.engine_verified` is only ever what
  the engine said. `RunOutcome.engine_claims_verified` is what the engine said
  about the whole job. Neither is merged into a verdict. `Output.readback` is
  free text the engine wrote, and it never appears inside a sentence the app
  presents as its own: the layer's line for a file carries the layer's words, and
  the engine's readback, when it is shown at all, gets its own line attributed to
  the engine.
- **A file that is still settling is read again, bounded.** An engine that
  finishes by writing a temporary file and renaming it into place is writing the
  right way, and on Windows that rename gives the name a new file identity, so a
  read that straddles it sees the file change. That is an engine finishing, not a
  fault: the layer takes the read again, up to `READ_ATTEMPTS` (3) with a short
  pause, and `Output.read_attempts` says how many reads it took, so a re-read is
  visible rather than silent. A file that will not settle is a failure
  (`output_never_settled`) and the detail names the condition seen on the last
  read. A re-read never hides a replacement: it is bounded, counted, and a file
  that keeps changing fails the job.

  What is taken again is the four change states and `name_unreadable`, because a
  name that cannot be opened is very often a sharing violation on Windows and a
  moment is exactly what a second look is for. What is not taken again is a name
  that is not there, a file that is not a regular file, and a read that failed
  with an error: those are facts about the file rather than moments in its life,
  and repeating the look would only make the failure slower.
- **Four conditions, four codes, and the verdict is the most specific one that
  held.** Identity first, then size, then digest, and the detail names every
  condition that also held. A file renamed into place has a new identity and very
  often a new size, so reporting the size would send the next reader looking for a
  write that ran long instead of a name that moved. The order decides the verdict,
  never what the record says: a size that moved under an identity that also moved
  is in the detail. They used to share one code and one sentence, which is why a
  log could not say which had happened:
  `output_size_changed` (the bytes read are not the size at the name, or the size
  moved between the layer's first look and its read), `output_identity_changed`
  (the name now points at another file), `output_digest_changed` (no file index to
  compare, and the name's second read hashes differently), and
  `output_name_unchecked` (the name could not be stat'ed again; the detail carries
  the operating system's reason, because a sharing violation and a deletion look
  the same from here and only the errno tells them apart).
- **A file is judged through one descriptor, opened in binary mode.** On Windows
  a descriptor opened without `O_BINARY` is in text mode, which translates CRLF to
  LF on input and reads 0x1A as end of file. A read through one returns fewer
  bytes than the file holds, so the size check fires on every attempt and no
  output written with Windows line endings - every subtitle, every text or JSON
  file - can be read at all. The layer asks for the binary mode explicitly.
  The layer opens the file, asks the descriptor what it is (`fstat`), reads the
  bytes from that descriptor, hashes them, and only then re-checks that the name
  still points at the same file. The
  size, the digest and the parsed content all come from those bytes.
  `Output.layer_digest` is the sha256 of them, so the app can confirm the file it
  opens later is the file the layer checked. **The name re-check is one of two
  questions, and `Output.name_check` says which one was answered.** `identity`
  means the platform reported a file index (`st_dev`, `st_ino`) for both the
  descriptor and the name and the two matched. `digest` means it reported none
  for the name — what Windows does when it cannot open the path to query the
  index, and what it does past the 260-character path limit — so the layer read
  the name a second time and compared digests instead. A name that cannot be
  read again at all is `output_name_unreadable`, not a replacement: it is the
  layer saying it could not finish the check, and calling it a replacement would
  blame the file for the layer's inability to look. **What is left of
  the window:** the verdict is about the bytes the layer hashed; a file replaced
  *after* the layer closed it is caught by the app comparing `layer_digest`, and
  by nothing else. The layer cannot hold the descriptor open for the app's later
  read. Where the platform reports no index the re-check is that second read, so
  a file swapped for other bytes of the same length between the two reads is
  caught; a swap that leaves identical bytes is not something the app could see
  either.
- **The result document is this job's.** It must be inside the workspace, be a
  regular file, be readable as JSON, and have been written after the job started.
  `ReportDoc.digest` is the sha256 of the bytes the layer parsed.
- **A deadline the layer holds.** The engine call runs in a child process. On the
  deadline the child is terminated and killed, and the outcome is `run_timed_out`
  with the elapsed time — not a hung app. A deadline of zero or a negative number
  is refused by name (`run_timeout_invalid`) before any directory is created:
  `timeout=0` means "do not wait", and running for ever instead would be the
  opposite of what the caller asked.
- **A cancellation the layer holds.** A cancellation requested before the result
  arrives makes the outcome `cancelled` even if the engine returned `ok`.
- **One job at a time.** The state root carries an OS file lock held for the
  duration of a run, across app instances, and a lock inside this process held
  for the same span, across threads. Both are needed: the file lock is the one
  that reaches another app, and on Windows a byte-range lock is taken by the
  process, so two threads in one app are serialised by the process lock and not
  by the file lock.

  **The record says which lock ran.** `RunOutcome.lock_mechanism` names the
  mechanisms that actually held the state for that job - `file` is
  `msvcrt.locking` or `flock`, or `none` when no file lock was taken, `thread`
  is `threading.Lock`, `platform` is `os.name`. The name comes from the function
  that took the lock, not from a platform test, so a run that skipped the file
  lock cannot claim it. That is the difference between a platform's lock branch
  having executed and having never been reached, and without it a green run on
  Windows proves nothing about `msvcrt`.

  **The deadline covers the run, not the queue.** A job that asks for the lock
  while another job holds it waits, and `timeout` does not start counting until
  the lock is in hand: a deadline that expired while waiting would turn a queue
  into a failure, and waiting your turn is legitimate. So an app that wants a
  total must account for the wait itself, and `RunOutcome.lock_wait_ms` tells it
  how much of the wall clock was the queue — `RunOutcome.lock_waited` is the
  boolean taken from the first non-blocking attempt at the lock (the fact to
  branch on; a duration can round to zero on a fast machine), `elapsed_ms` is the whole
  span, from asking for the lock to the outcome, beside `duration_ms`, which is
  the run. A one-second timeout behind a two-second job waits three seconds and
  then reports `run_timed_out` with `duration_ms` about 1000, `lock_wait_ms`
  about 2000 and `elapsed_ms` about 3000; those are three different numbers
  because they are three different things.

  **A queued job says so while it waits.** The first time the lock is found held,
  before the job blocks, the layer emits one progress event with stage
  `waiting` (detail: another job is using the engine). `waiting` is the layer's
  own stage name, alongside the stages engines report, and an app that shows
  progress should treat it as "queued, nothing to show yet" rather than as
  silence.

**Three rules for a value that is not what the contract asked for.** They cover
every field in every document, and the question behind them is whether the
coercion preserves the meaning:

1. **Where the coercion is faithful, coerce silently.** A numeric string arriving
   where the contract says number reads as the number and the reader has lost
   nothing, so the layer takes it and says nothing. A note on every sloppy
   producer is noise, and noise in a findings list is how a real finding gets
   ignored.
2. **Where the coercion is unfaithful, refuse it and record it.** `bool("false")`
   is `True`, so a boolean field arriving as text inverts under coercion and the
   reader would believe the opposite of what the document said. That is a
   document defect: the conservative answer is taken and the finding is recorded
   where the field is read. For a capability's `available` it means unavailable,
   with the reason; for an engine's own `verified` claim it means the claim is
   not taken and the output carries `output_verified_not_boolean`; for
   `streaming` and `translates` it means "not declared".
3. **Where the field is absent, apply the declared default and say so.** Absent is
   not wrong. Silence here would be a claim - the reader would take a default for
   an assertion - so a note says the default was applied.

**A value the app supplies is checked, and one of those checks is a policy.**
`frame_region`, `format` and `workers` are validated against what the engine
declares: an unknown region, a format the engine does not produce, or a region on
a non-video job is refused by name, and an engine that declares no frame regions
accepts no region at all rather than silently receiving one it never offered.
`workers` is additionally limited to 1 or 2 and to the machine's core count — that
part is the layer's policy, not the engine's declaration, and it is stated here so
an app knows the limit is the layer's and cannot be overridden by naming a bigger
number.
- **A malformed result is a failure, not a traceback.** The result is validated
  before anything reads it, and the whole interpretation is guarded.
- **State where the app put it.** `<state_root>/<engine id>/`, with the id
  sanitised so two ids cannot collide and a Windows device name is not a
  directory. Containment is checked on resolved, case-folded paths.
- **A job's working directory is the layer's to delete, and only that one.**
  `cleanup` removes a failed or cancelled job's workspace only when the layer
  created it for that job (`RunOutcome.workspace_created`), never the state root,
  and never an engine's state directory.
- **An engine that changed under it is refused**, by a fingerprint of the
  package's *content* taken before anything is imported and checked before each
  run. Names, sizes and timestamps cannot see a same-length edit with the
  timestamp restored, or a deleted file; sha256 of the bytes can. Taken *before*
  the import on purpose: an engine whose factory writes a file during
  construction would otherwise have that file in the baseline, and no run could
  ever report it. An engine that writes beside its own code at import is refused
  on its first run, which is the contract violation it is.
- **An error's words are attributed.** `EngineErrorRow.source` is `layer` for a
  detail the layer wrote and `engine` for one the engine wrote (its own `errors`
  row, or the exception it raised), and the app's failure sentence says "the
  engine said" for the second. The same rule as `readback`: an engine's sentence
  is never presented as the product's finding.

## The types the app holds

The promises above are about behaviour. These are the names the app imports and the objects
it holds, and what each one is promised to be. Every name in `engine_link.__all__` is here on
purpose: a type the app must hold and the contract does not name is a type the app reaches
into without a promise, which is what this section exists to stop.

| name | what the app is promised |
| --- | --- |
| `EngineLink` | the entry point: loads the engine directories, routes one `Request`, runs one job |
| `EngineHandle` | one loaded engine - its `EngineInfo` and its `Capability`; the app never constructs one |
| `Request` | what a job asks for: operation, inputs, options |
| `Plan` | what `route()` answers: the engine, the options, the cost, the reason, the alternatives |
| `RunOutcome` | what `run()` answers: status, outputs, `verified`, `conforming`, errors |
| `Output` | one output file: path, kind, `verification`, digest, `engine_verified`, `readback` |
| `ReportDoc` | the engine's own result document: present, kind, value, path, inside_workspace |
| `EngineInfo` | what a handle reports from its manifest: id, kind, version, build, languages |
| `EngineErrorRow` | one error: code, detail, and whose words the detail is (`source`) |
| `Capability` | what an engine can do now, with one `Cost` row per declared pair |
| `Cost` | one cost row: unit, samples, `state`, `reason`, the engine's own `engine_note` |
| `Quantity` | how much work an estimate is for: seconds, files, bytes |
| `Decision` | one choice the plan made, with the words for it |
| `Alternative` | something not chosen, and why |
| `EngineLinkError` | every failure the layer raises: `code`, `detail`, `fields`, `source` |
| `RouteRefused` | a route with no engine; it subclasses `EngineLinkError`, so catching the base is enough today and an app that catches only this one is catching less than it thinks |
| `Brand` | the app's name and the sentences built from it; the app passes its own |
| `DEFAULT_SENTENCES` | **optional, and the app should not use it**: it is the layer's default prose, and presenting it as the app's own words is what "Engine text in the app's voice" forbids. It is named here to say that, not to invite the import |
| `IMPLEMENTED_CONTRACT_VERSION` | the contract version this layer implements |
| `SUPPORTED_CONTRACT_VERSIONS` | the contract versions this layer reads from engines |

## Choices the app makes, in the engine's own words

`Request.options` passes to the engine untouched: the layer does not rename, filter
or override an option the app set, and a value the app chose is recorded as "you
asked for this" rather than being re-decided. Where an engine declares a choice
the app must make, the capability answer carries it with each value's cost, the
layer offers every value in `choices()` under its own dimension, and the app picks.

`frame_region` is the case that matters today. OCR reads either the whole frame
(`full`) or the subtitle band only (`subtitle_band`), and both are correct for
different products: the full frame also reads titles, signs and on-screen text, at
the cost of merging a title into the cues around it; the band gives clean
subtitle cues and reads nothing else. The engine cannot know which the app wants,
so the app says it:

    Request("read", {"video": path}, {"frame_region": "subtitle_band"})

The layer does not choose a default for this dimension beyond reporting the
engine's declared one, and it never silently substitutes the other. The costs of
both are in the capability answer and in `choices()`, so the choice is made with
the price in front of it.

## The contract version: what the layer reads, and what it implements

Effective contract version: `1.4`

That line is the machine-readable statement of which version this document is,
and `tools/pack.py` refuses to build an archive whose
`IMPLEMENTED_CONTRACT_VERSION` disagrees with it. The rest of this section is the
prose that goes with it.

Two statements, not one constant:

- `contract.IMPLEMENTED_CONTRACT_VERSION` — the contract this build implements.
  The rules in this file are that version's rules. It is `1.4`: `name` is an
  identifier, `live_volatile` and `build` exist, and the free-text list is closed.
- `contract.SUPPORTED_CONTRACT_VERSIONS` — what this build can read. It is
  `("1.4", "1.3")`, newest first. 1.3 stays because the three engines are signed
  against it and are in circulation while they move; a layer that refused to read
  them could not report on them. Adding a version is done by an engine that
  declares it loading and the layer reporting the rules it satisfies, not by
  adding a string.

An engine declares the one version it follows; the layer checks membership, never
equality. Equality refuses an older engine the layer can still read and makes the
string hand-maintained on both sides, which is how the drift that cost a run
happened.

**Three answers, and the third one is not a refusal.** Between a version this
build reads and one it has never heard of there is a real case, because every
engine was once newer than the layer reading it:

- **Read** - the package loads and its rules are the rules in this file.
- **Read and older** (1.3 under a 1.4 layer). It loads with a note saying which
  rules it does not satisfy, and `EngineHandle.below_implemented_contract` is true.
  **That note is not a pass:** a checker treats an engine below the implemented
  version as a finding unless each missing rule is explicitly recorded as not
  required for that engine. The layer loads it because a layer that refuses to
  load cannot report.
- **Not read, and not assumed.** A well-formed version this build does not know
  loads, keeps its own version in the record, and has **every contract rule left
  unassessed**: `EngineHandle.contract_unknown` is true, a note says so, and a run
  reports `conformance: None` - not an empty list, which would say "assessed and
  clean". Refusing would make the layer the thing that blocks an engine's next
  cut; reading it as the newest version this build knows would apply rules nobody
  declared and call the result conformance.
- **Not a version at all** (`v1.1`, `banana`, an empty string) is the one answer
  that is still a refusal, `contract_version_unsupported`, because a value that is
  not a version cannot be placed as older, newer or unknown. The message names
  both numbers.

**Where a checker reads the two numbers.** The interface is the module, and the
two names are module attributes:

```python
import engine_link.link as layer
layer.supported_contract_versions    # ('1.4', '1.3')
layer.implemented_contract_version   # '1.4'
```

A checker handed the layer by module name reads them there, without constructing
anything, and that is the surface this contract guarantees. `EngineLink` exposes
the same two values as instance properties of the same names for a caller that
already holds an instance, and `EngineLink.below_implemented_contract()` lists the
loaded engines that follow an older version. The instance properties are the same
numbers, not a second source: nothing is stored per instance, and
`engine_link.contract` holds the one definition both read.

Both surfaces exist because both callers exist. What went wrong three cuts in a
row was that each side described its own surface and neither said which one was
the interface: the module name in 1.3.4, the import form in 1.3.5, and the
attribute surface in 1.3.6. The paragraph above is the specification, and
`tests/test_interface.py` is what holds it.

## Engine text in the app's voice

One rule, because three fixes were needed before it was written down:

**Any string that originates in an engine, and is shown to a person, is
attributed to the engine at the point it is shown. The product's own sentence
never contains engine text.**

Where that reaches today, and how each one obeys it:

| engine text | how it is shown |
| --- | --- |
| `Output.readback` | its own line: "{name}: the engine read it back and said, in its own words: …" |
| `errors[].detail` in a run result | `EngineErrorRow.source = "engine"`; the failure sentence says "the engine said, in its own words: …" |
| the exception a `run` raised | same as above (`source = "engine"` on the `run_raised` row) |
| the exception a factory or an import raised | `EngineLinkError.source = "engine"`; `failure_sentences()` says "in its own words" |
| a value the layer quotes inside its own finding | not engine speech: the layer is reporting what it read (`status 'weird' is not one of ok, failed, cancelled`), and the sentence is the layer's account of a value |

The test of the rule is mechanical: if the string came from the engine and a
person will read it, the sentence around it must say whose words they are. The
`source` field travels with the record so an app that renders its own sentences
can obey the same rule without guessing.

## Containment, and its two limits

The rule, which the app's gate shares: resolve the path (`os.path.realpath`),
case-fold it (`os.path.normcase`), and require it to be the job's `outputs_dir`
or inside it. That is exactly what `run._inside` does, so the two agree by
construction. A relative path from an engine is joined onto the workspace before
the check, because a relative path means "relative to the outputs_dir I was
given", not "relative to the app's working directory".

Two limits, stated rather than implied:

- **A link whose target is inside the job is contained.** A symlink or junction
  in the workspace that points at another file inside the workspace is accepted:
  the resolved name is inside, and the bytes the app gets are inside. That is not
  a hole; it is the rule doing what it says.
- **A hard link is not verified.** A hard link inside the workspace to a file
  outside it has no name to resolve — the two names are equal peers, and no
  path-based check can tell them apart. The reviewer's sandbox refused to create
  one, so this is a known limit rather than a tested behaviour: the layer cannot
  see a hard link, and says so here instead of leaving it implied.

## Contract 1.2: output slots and the six file kinds

These are the layer's rules, checked on every run and reported as findings.

1. **A slot is `(kind, language)`, with exactly one primary file in it.** Any
   other file in the slot is allowed only as an alternate *format* of the primary.
   No primary, two primaries, an alternate in the primary's own format, or two
   alternates in one format are each a finding.
2. **`primary` is a JSON boolean.** Anything present that is not one — `null`,
   `1`, `"true"`, `"yes"` — is a type finding (`slot_primary_not_boolean`), not a
   missing marker: the engine wrote something and it is not what the contract
   asks for, and the gate names the same defect the same way. An absent field
   means "not marked" and the slot rule reports that as a slot with no primary.
   A slot with a type finding is not also reported as having no primary, so one
   mistake is one finding.
3. **A file output's kind is one of six**: `text`, `structured`, `audio`,
   `video`, `subtitles`, `image`. `report` is not one — a report travels inside
   the run result — and neither is `media`. The list is defined once, in
   `contract.FILE_KINDS`, and `run` imports it.
4. **Two separate checks, both required.** "Is this a file kind at all" (the six)
   and "did this operation's manifest declare it" (`output_kind_unknown`) are
   different assertions. An engine can pass either one alone: formats-engine
   declares `media`, and TTS declares `report`.

**Reported, not enforced — with a death date.** `EngineLink(slot_rule="report")`
is the default: findings go into `RunOutcome.conformance`, `conforming` is false,
and the job's status is left as the engine reported it.
`slot_rule="enforce"` adds the findings to the errors and fails the job. The
default is `report` **only** because the three shipped engines predate these
rules; the switch and the default both go when they conform. The distance, as of
this build, on the five runner jobs:

| engine | findings | what they are |
| --- | --- | --- |
| ocr | 6 | 2 per read job (3 jobs): no primary in `text/en`, no primary in `structured/en` |
| tts | 5 | `report` used as a file kind twice, no primary in `audio/en`, `subtitles/en`, `report/en` |
| formats-engine | 2 | `media` used as a file kind, and no primary in the `media/-` slot |
| **total** | **13** | 10 `slot_no_primary`, 3 `output_kind_not_a_file_kind` |

None of the thirteen is a slot with two primaries or a duplicate alternate
format: every one is a missing primary, plus the two engines that use a kind that
is not a file kind. The rule goes to `enforce` and this paragraph goes away when
that table is empty.

`conforming` is `False` whenever there is a finding, `False` whenever the job's
status is not `ok`, and `False` when there is no result at all —
`RunOutcome.conformance` is `None` then, and `conformance_assessed` says the rules
were never judged. An empty list would read as "assessed and clean", which is a
different statement.

## The fingerprint, and what it does not look at

The fingerprint is over content: every file's path and the sha256 of its bytes,
under the engine directory. The only names it skips are the ones that are not
engine content at all:

| skipped | why |
| --- | --- |
| the directory `__pycache__` | Python writes bytecode there on import; it is a byproduct, not content |
| `.git`, `.pytest_cache` | development artefacts, never part of a shipped package |

The skip is a directory component, never a suffix: a `.pyc` or `.pyo` outside
`__pycache__` counts, because a package ships it and an engine can load from it.

## The build's exclusion set is a constant, not a package's choice

The build identity over a declared set is a digest, so what it skips decides what it
can see. That set is fixed here and a package cannot widen it, because a package that
could declare its own exclusions could hide a file from its own identity - the defect
the identity exists to expose, with a field to point at.

- A path with a component named `__pycache__` or `.git` is skipped.
- The manifest file is skipped at the package root only. A `manifest.json` in a
  subdirectory is a file like any other and is measured.
- Nothing is skipped by suffix. A `.pyc` or `.pyo` anywhere else is a shipped file, is
  measured, and a package shipping one is a finding for a checker to refuse.

A declared path must also stay inside the package: an entry that is absolute, carries
a `.` or `..` component, or resolves outside the package root through a link is
recorded as a declaration that cannot be trusted, because the identity would then
cover files the package does not ship. Both ends of that comparison are real paths.

Everything else counts, including `.cache`, `state` and `logs`. Those three used
to be excluded, which hid exactly the contract violation they represent: an
engine that writes state beside its own code. TTS still keeps a `.cache` inside
its package; if it writes there during a run, the next run is refused with
`engine_changed`. That refusal is the forcing function, not a regression.

## The test suite's own environment

The suite's input files live under the system temporary directory
(`tempfile.gettempdir()/engine-link-inputs`), not at a hardcoded `/tmp`, and
`ENGINE_LINK_TEST_INPUTS` overrides the base. Nothing in `engine_link/` contains a
fixed path at all; this is about the tests, and it is stated because the target
platform is Windows and the suite is the evidence that the layer works there.

## What the layer does not promise

- It does not check that a media file's *content* is what the engine says: it
  cannot decode H.264 here. It opens the file, checks it is regular, checks the  <!-- example -->
  size, and hashes the bytes — that is `engine_only`, and the record says so.
- It does not verify a cost by re-measuring it: an expired or under-sampled cost
  is reported unknown and the engine is routed on capability.
- It does not sandbox the engine (see the trust model).
- It does not decide for the user: an unproven language or a voice without a
  measured quality is offered and routed, with the fact stated in the record,
  because hiding an option that works is a worse failure than naming its limits.
  A cost is never borrowed from another row to fill a gap: a language with no
  measured row, and a provider (which no cost row is keyed by), are offered with
  their cost unknown.
- It does not verify a hard link (see Containment).
