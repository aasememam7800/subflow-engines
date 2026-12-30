# The shared engine contract

Three engines - OCR, TTS and this one - sit behind one interface. These are the
documents and the field names they share. The names are identical in all three;
a reader written for one engine reads the others.

`formats_engine.contract` builds them, and `Engine.manifest()`,
`Engine.capabilities()` and `Engine.run(job)` return them.

## Rules that hold for every document

1. **Every number is an envelope.** A bare number outside an envelope is a
   defect, and the test suite walks every document to prove there is none:

   ```json
   {"value": 0.041, "unit": "s", "basis": "measured",
    "measured_at": "2026-12-26T04:12:59+00:00",
    "sample": "audit row matroska/video, 0.4 s synthetic source",
    "source": "audit", "derived_from": null,
    "expires_at": "2027-01-25T04:12:59+00:00"}
   ```

   - `basis` is `measured`, `derived` or `policy`. `policy` is a number that
     comes from a rule rather than from a measurement; it names the rule in
     `derived_from` and carries no measurement date.
   - A `derived` number names the measured numbers it came from in
     `derived_from`, and carries their date and their expiry.
   - Every envelope carries `expires_at`: when the number stops being true.
   - `sample` names an artefact that exists: a stored audit row, a file the
     run wrote, a table row. A number that cannot name one is not measured
     and is not derived, it is policy. See "Sample provenance" below.
   - A **cost envelope** is an envelope plus `samples` (an envelope counting
     the ok runs behind the number) and `tolerance` (a derived envelope, half
     the spread of the same runs).

2. **A field that does not apply is present as `null` and listed in
   `not_applicable`** as `{"field": "<dotted path>", "reason": "<why>"}`, never
   absent. Paths use `name[i]` for list entries.

3. **Nothing here is a user-facing sentence.** The engine answers with codes,
   and the app renders every word a person reads. The one exception is `note`
   on a cost entry, which is written for a person to read when a cost is
   unknown.

4. **Only a registered path may carry a schema of its own.** The registered
   list is `contract.EXEMPT_PATHS`, and for this engine it is
   `("report.decision",)`. A schema-bearing dict anywhere else is a failure,
   and a registered one is validated by its own validator rather than trusted.

## Sample provenance

`sample` is the only thing that says the work was done, so an invented one is
worse than a wrong number: a wrong number can be measured again, invented
provenance cannot. Every `measured` envelope's `sample` must resolve to
something a reader could open, and the suite checks it:

| sample string | resolves to |
| --- | --- |
| `audit row matroska/video, 0.4 s synthetic source` | that row of `data/audit.json`, and it must be `verified` |
| `output in.mp3 written by this job` | the file this run wrote, by name, in the run result's `outputs` |
| `output in.mp3 read back by this job` | the same file, after the engine read it back |

A sample that resolves to none of these is a failure, not a warning.

## Cost rule

The same sentence in all three engines, in `manifest.cost_rule` and
`capabilities.cost_rule`:

> value is the median of the ok runs in the sample set, range is their min and
> max, tolerance is half that spread floored at half the median so it is never
> zero, a run outside the range widened by the published tolerance asks for a
> refresh, a tolerance of zero or an expired envelope is never used as a number,
> and fewer than min_samples ok runs leaves the cost unknown; only a
> successful run adds a sample.

`min_samples` is 3 and its basis is `policy`. Two consequences are accepted
rather than worked around: a brand-new install routes on capability alone
until a row has three ok runs, and a number measured on another machine is not
a substitute for one measured here.

## manifest

| field | meaning |
| --- | --- |
| `contract_version` | the contract this document follows, `"1.4"` |
| `id` | engine id, `"formats-engine"` |
| `name` | the identifier `formats` - not a label: the app owns the words a person reads and never renders this |
| `version` | engine version, the release label |
| `build` | `<version>+<12 hex>` over the shipped tree, the identity a consumer reads to know which bytes it has |
| `shipped_paths` | the set `build` was computed over: paths relative to the package root, POSIX separators, sorted; a directory entry names its subtree |
| `live_volatile` | `$.`-rooted paths that may differ between `capabilities(live=False)` and `capabilities(live=True)`; empty here, which is the claim that live changes nothing |
| `kind` | `"formats"` / `"ocr"` / `"tts"` |
| `operations` | `[{id, accepts, produces}]` - operation ids, the input kinds each takes and the output kinds it makes |
| `accepts` | `[{kind, formats, encodings, text_languages}]` |
| `produces` | `[{kind, formats}]` |
| `languages` | text languages, or `null` with a reason |
| `resources` | `{cpu_cores, ram_mb, disk_mb_per_minute, network, gpu_required, external_binaries}`; `gpu_required` says this engine needs no GPU of its own |
| `licence` | `{id, path}` |
| `providers` | external providers, or `null` with a reason |
| `limits` | `{max_concurrent_jobs, max_input_bytes, max_duration_seconds, job_id_required}`; `job_id_required` is an obligation on the caller, not a limit of the engine |
| `cost_rule` | the cost rule above, one sentence, identical in all three engines |
| `min_samples` | policy envelope: ok runs needed before a cost is called current |
| `not_applicable` | `[{field, reason}]` |
| `entry` | `{module, factory}` - the importable entry point |

The manifest is generated from the code and the measured table, so it cannot
drift from behaviour. The rules themselves - the four changes that took the
contract to 1.4 - are in `CONTRACT.md` at the package root, shipped verbatim; this document
describes this engine's documents and must not contradict it.

The capability answer carries no clock. The measurement's time is in the audit
table, in each envelope's `measured_at` and in the table's `recorded_at`, which
dates the numbers it sits on. The rule about which timestamps a shipped record
may carry is stated once, in `CONTRACT.md` section 5, and this document does not
restate it.

## capabilities

| field | meaning |
| --- | --- |
| `contract_version` | `"1.4"` |
| `engine` | engine id |
| `version` | engine version |
| `live` | whether the volatile facts in this answer were refreshed from a live source at call time; this engine declares none (`live_volatile` is empty) and answers `false` on every call. Whether the rows were measured on this build is `Engine.rows_are_local`, which routing uses |
| `operations` | `[{id, available, reason}]` - `available` says whether this build can do the operation at all, not whether a number has been measured for it; `reason` is always present and is null only when `available` is true |
| `languages` | text languages, or `null` with a reason |
| `costs` | one entry per measured capability, plus one `not_measured_here` entry per declared pair this build has not measured (see "A cost entry's state"): `{operation, format, intent, codecs, cost, expired, usable, cost_state, note}`; `cost` = `{wall_clock_seconds, output_bytes, seconds_per_megabyte}`, each a cost envelope, or `null` on a `not_measured_here` entry |
| `costs_not_measured` | `[{operation, format, intent, reason}]` - every supported operation with no measured cost, named rather than left as a gap |
| `cost_rule` | the cost rule above |
| `min_samples` | policy envelope: 3 ok runs |
| `limits` | as the manifest |
| `state` | `{store, key, files}` - where this engine keeps its measured tables |
| `streaming` | `false` where the engine streams nothing |
| `translates` | `false` where the engine refuses rather than translates |
| `cancellation` | `{granularity, worst_case_ms}`; `worst_case_ms` is twice `contract.CANCEL_GRACE_SECONDS` (5 s), because the stop path waits for terminate and then, if the process ignored it, kills and waits again: an unreapable process takes 10 s on POSIX, not 5 |
| `refresh_after` | how long a measurement stays true, basis `policy` |
| `expiry_rule` | the sentence saying what an expired number means: it is never used as a value |
| `remeasure` | `{supported, method, price_ms}` - how a cost is measured again, and what asking costs |
| `not_applicable` | `[{field, reason}]` |

## run

Job:

| field | meaning |
| --- | --- |
| `job_id` | the caller's id, echoed back |
| `engine` | engine id |
| `operation` | `"probe"` or `"convert"` |
| `inputs` | `[{kind, path}]` |
| `options` | engine options; here `{intent, target_format, target_path, deep}` |
| `outputs_dir` | where to write |

Result:

| field | meaning |
| --- | --- |
| `contract_version` | `"1.4"` |
| `job_id` | echoed |
| `engine` | engine id |
| `operation` | echoed |
| `status` | `ok` / `failed` / `cancelled` |
| `outputs` | `[{kind, path, size_bytes, readback, format, language, verified}]`; `size_bytes` is a plain integer because it can be checked against the file, and `verified` is true only after the written file was read back and parsed |
| `metrics` | `{wall_clock_seconds, media_seconds, speed}` |
| `warnings` | strings |
| `errors` | `[{code, detail}]` |
| `report` | `{decision}` - the engine's own measured answer; the decision carries its own schema and is the one registered exempt path |
| `not_applicable` | `[{field, reason}]` |
| `routing` | `{engine_id, eligible, basis, cost}` - why a dispatcher may route here, so the reason can be shown |

Progress event, passed to the run callback:

| field | meaning |
| --- | --- |
| `job_id` | echoed |
| `stage` | `"encode"` and so on |
| `done` | envelope, work done so far |
| `total` | envelope, work expected |
| `fraction` | derived envelope, `done / total` |
| `detail` | free text for a log, never for a person |

Cancellation: pass a `threading.Event` (or any callable) as `cancel` to
`run`. The engine sends terminate, waits up to `CANCEL_GRACE_SECONDS` (5 s)
for the process to exit, kills it and waits up to the same bound again to reap
it, so a process that ignores terminate costs two waits and the bound is 10 s;
it writes to a per-job part file and renames it into place only on success,
deletes the part rather than leaving it behind, and returns
`status: "cancelled"` with the error code `cancelled` and the detail "the job
was cancelled". The check does not depend on FFmpeg printing progress: a
watchdog stops the process whether or not a line ever arrives. The bound is real for a process that ignores terminate, and a
test proves it.

On Windows there is no graceful phase: `terminate()` is `TerminateProcess`,
which a child cannot ignore, so a cancelled run kills FFmpeg outright. Nothing
truncated can be left under the real name, because the job writes to a part
file and renames only on success; a stopped run leaves `stem.part-<job>.ext`,
which does not read as a result.

## A cost entry's state

Four fields sit beside the numbers, so a dispatcher never has to read a
number to decide whether it may:

| field | meaning |
| --- | --- |
| `expired` | the measurement is past its `expires_at` |
| `usable` | true only when the cost may be routed on |
| `cost_state` | `"current"`, `"unknown"` or `"not_measured_here"` |
| `note` | one sentence for a person saying why it is unknown, or what the number is |

An expired cost has its envelopes withheld rather than handed out. An
under-sampled or zero-tolerance cost keeps its numbers but is reported with
`usable: false` and `cost_state: "unknown"`, so a reader can see what was
measured and that it is not a cost to route on.

`not_measured_here` is the state of a pair the table declares but this build
has not measured. Locality is per row: a row whose `measured_on` names
another FFmpeg build describes that build, so it is not published as a cost
for this one, whatever the table header says. The pair itself - format,
intent, codecs - is what this build can produce and survives, so the entry
is published with `cost`, `tolerance` and `samples` null,
`secondary_costs` empty, `expired: false`, `usable: false`, and a `note`
beginning `not_measured_here:` that says the first conversion of the format
measures the row here. This is every consumer's first state, because the
shipped table was measured on the build that produced it, and it is not an
error: the operation stays `available`, `convert` still runs, and the job
that first asks for the format measures that one row, reports what the
measurement cost, and publishes a `current` entry from then on. A table is
therefore routinely mixed - `current` entries beside `not_measured_here`
ones - and neither state says anything about the other rows. The same
prefix opens the `reason` of `Engine.verified_here(format, intent)` when
this build has no verified row for the format yet. A dispatcher must not
route on a `not_measured_here` entry's numbers, because it has none; it may
still send the job, which is how the row gets measured.

`Engine.measure_cost(muxer, intent)` re-measures one row: it takes
`min_samples` ok runs and returns the median, range, sample count and how long
the measurement took, which is the price of asking.

## What this engine cannot express

Nothing in the contract is missing for this engine. Two fields carry null and
a reason, as the rule requires:

- `languages` - the engine carries subtitle text as it is between text
  formats and never interprets or translates it, so it declares no language
  capability. It does handle subtitle text: `.srt` probes as `subrip` and
  converts to `.vtt`.
- `providers` - it has no provider accounts; it measures one local FFmpeg
  build.

`licence.id` is `"proprietary"` and `licence.path` is `"LICENSE"`: the package
ships a licence file reserving all rights. Dependency licences are listed
separately in `NOTICE.md`; FFmpeg is GPL v3 in the build this engine is
measured against, and that binds a distributed copy of FFmpeg, not this
package's own code, which runs it as a separate process.
