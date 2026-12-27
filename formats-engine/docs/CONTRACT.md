# The shared engine contract
contract_text: 773bc30dcae0

**`contract_text` says which text this is.** The second line of this document is
`contract_text: <12 hex>`: the first twelve hex digits of sha256 over this document's body -
every byte below the front matter, with trailing whitespace trimmed. It covers the body and
not the front matter, which is why it can sit in the front matter without chasing itself. A
reader can then tell whether two packages ship the same contract without diffing them, and a
package whose `contract_text` differs from another's is carrying a different contract: that
is a finding rather than a variation. Where a run is given only one package the comparison
does not run, and the gate says so rather than passing quietly. This file is the working copy
of the contract that ships at a package root as `CONTRACT.md`; it carries its own digest
because it is its own text.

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
| `costs` | one entry per measured capability: `{operation, format, intent, codecs, cost, expired, usable, cost_state, note}`; `cost` = `{wall_clock_seconds, output_bytes, seconds_per_megabyte}`, each a cost envelope |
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
| `cost_state` | `"current"` or `"unknown"` |
| `note` | one sentence for a person saying why it is unknown, or what the number is |

An expired cost has its envelopes withheld rather than handed out. An
under-sampled or zero-tolerance cost keeps its numbers but is reported with
`usable: false` and `cost_state: "unknown"`, so a reader can see what was
measured and that it is not a cost to route on. `Engine.measure_cost(muxer, intent)` re-measures one row: it takes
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

---

## 6. Where the machine is recorded, what a row carries, and what a pointer resolves to

Three silences in 1.4 that every engine filled by guessing, and one engine's guess
happens to be the one the gate reads. They are stated here so the next engine builds to
a shape instead of discovering a gate.

**6.1 One place, one value space.** An engine that writes measurement records declares
`measurement_table` with three fields: `path` (the document, relative to the package
root), `kind` (`packaged` or `host-read`), and `build_pointer` (a JSON pointer into the
document at `path`). The pointer names one string: the identity of the machine that took
the measurements, **in the same value space the rows use** - the same kind of value a row
carries in `measured_on`, so a row and the document that holds it can be compared
directly. A hostname is not that value, and neither is a date. An engine whose identity
is a hostname or a date has not satisfied this clause, because a comparison between two
different kinds of value is a comparison that cannot be made.

**6.2 When the identity cannot be named.** An engine that cannot name the machine that
took its measurements - because the binary it ran was shipped by the app and cannot be
identified, say - must do three things together: leave the pointer's target null, write a
machine-readable token beside it saying why (`build_identity_reason`, a token from the
engine's own vocabulary, never prose), and publish no cost row as `current`. Unknown
withholds. A document that names no machine and publishes a current cost has claimed a
measurement it cannot attribute, and that is a finding. A document that names no machine,
says why, and publishes nothing current is a pass with a note: the engine has told the
truth about what it does not know.

**6.3 What a row carries, and what a row may be published for.** A published cost must be
traceable to the row that produced it. Every row a cost is attributed to carries the `format`
and the `intent` the cost is keyed on, a `status` that says whether the measurement verified,
and `measured_on` where the engine has an identity to stamp. A collection whose entries carry
none of these is not a table of measurements - it lists files, not work - and no cost may be
published from it. There is no second join path: a cost row that cannot be traced through
`cost.sample_ref` to a verified row in the declared table is a number with no evidence, and
the shape that makes it untraceable is the engine's to fix rather than the gate's to accept.

A row may only exist for a target the entry point accepts. A target is addressed by its
extension, and the extension map is what plan and decide read; a muxer that can write a file
under an extension no muxer offers has produced a true measurement of something the build
cannot do, and such a row is neither verifiable nor publishable. It is recorded as excluded,
with the extension the catalog does not offer, the muxer that wrote the file, and the
planner's refusal, so a reader can tell a target this build chose not to offer from one it
cannot write. The other half of this clause follows: a published cost must be traceable to a
verified row, and a verified row must be one the entry point can reach.

A published cost must cite the row it came from, and the citation is what makes it
attributable. A (format, intent) key is not an attribution on its own, because one extension
can carry more than one muxer: `.asf` is written by both `asf` and `asf_stream`, and `.mxf` by
both `mxf` and `mxf_opatom`, so a key can collapse a verified row and a failed one into a
single name. Where that happens, the published cost names the record it came from and a reader
follows the name; a published cost that names nothing is the defect, not the shared key.

The pairing is the point rather than a tidy-up, and one cut shows what it does: formats went
from 152 verified rows to 129 - minus 23 - with the same 348 keys before and after and
exactly 31 rows changing status (23 verified, 7 failed, 1 written_unreadable, all into
excluded), and c26 went from 27 findings on r53 to 3. Every one of those rows now carries the
three facts a reader needs: the extension the catalog does not offer, the muxer that wrote
the file anyway, and the planner's refusal by name. It also makes "measured here" and
"published here" the same statement, which is what a comparison across machines has to assume
before it can compare anything. And which gate sees what belongs beside it: the findings
against asf/audio, asf/video and mxf/audio exist under 1.4.11 and not under 1.4.12, because
1.4.11 attributed by key and 1.4.12 resolves the citation, so a reader who sees 1.4.11 red and
1.4.13 green on the same bytes is reading a gate that learned to look at the right thing
rather than a regression. The excluded rows are the targets the planner refuses by name -
unknown_target - bin/audio among them, because muxers_for('bin') is empty; they are not the
asf and mxf pairs, whose published costs cite records.audit-asf-audio and
records.audit-mxf_opatom-audio and are judged on those citations.

And a caution about the number that measures it. The shared-key count follows the TABLE, not
the answer: r52's 4 and r54's 3 both moved with the row set rather than with the fix, because
bin/audio's neighbour disappeared when argo_asf stopped being a verified row. A number that
follows a set rather than a fix looks like progress and is not, which is why this clause asks
for rows a reader can attribute rather than for a count of rows that changed.

**6.4 What a pointer resolves to.** A declared pointer resolves to a populated string in
the document at the declared `path`. A pointer that lands on null, on an absent field, or
on the wrong document is a finding that names the pointer and the document - not a
statement that the document names no machine anywhere, which is a different fact. Once an
engine declares a pointer, the gate reads the pointer and nothing else: it does not fall
back to a list of field names it knows, because a gate that guesses rewards the engine
that happens to use the guessed words and punishes the one that declared.

For the same reason, a table is enumerated by what it holds rather than by a fixed list
of key names: a list of rows and an object keyed by record id are both tables, and the
gate reads either. Enumeration is not judgement. What a row must carry for a cost to be
attributable is 6.3, and a collection that fails 6.3 is reported as failing it rather
than being read as an empty table or as no table at all.

**6.5 What a unit means.** A published cost's `unit` parses into a rate under the shared
grammar: `s`, `ms`, `ms per <x>`, `ms_per_image`, `ms per page`, `ms per N s clip`. A row
whose unit does not parse may be neither `usable` nor `current`, and that is one rule
rather than two: a consumer reads `value_ms` to compare or estimate a row, so a row that is
current with a number nobody can turn into a rate is a row that claims a measurement and
offers nothing. The case that produced this clause published `ms/10s` on four current rows:
a person reading the plan sentence saw a question mark where the number was, and the
router refused the row for want of `value_ms`, so it could never be chosen. Unreadable and
current cannot both be true.

That rule has a checker on the day it lands, as section 7's does: **a reviewer must refuse a
cost row whose unit it cannot parse into a rate, and the reviewer's verdict says which rows
it could not parse.** The gate will make this a check rather than a reading in the cut after
this one; until then the sentence is what keeps the clause from being a preference.

**6.6 What `measured_on` is.** `measured_on` is a field on the cost object itself, not a key
inside `raw`, and it carries the identity of the build that measured the row in the same
value space the build identity uses - the twelve hex digits over the tree. A provenance that
survives only inside `raw` is a provenance no consumer reads, and it is the one per-row
statement of where a number came from. A stamp of another shape identifies something this
contract does not define: a forty-hex value may be a digest of something, and until the
document says of what, a reader cannot tell whether the row is local.

## 7. An archive carries what its claims need, or the record does not make the claim

An archive is read by someone who did not build it. Every claim its record makes about the
bytes has to be checkable by that reader, or the record must not make it. "196 of 197 tests
passed" and "every mutation entry is still caught" are claims of that kind: from the shipped
bytes they are neither true nor false, only asserted, and a reader who cannot run them is
left writing a paragraph about what it could not verify. A claim that reads as a verified
claim is the same defect as a skip that reads as a pass, one level up.

So an archive takes one of two shapes, and its record says which:

- **The archive ships what the claim needs.** The tests and the mutation table are inside
  it, and "the tests pass" stops being a claim and becomes a check the reviewer runs. A
  fixed check whose verdict a record repeats belongs in the same place: a record may repeat
  a verdict only if the reader can reach the check that produced it.
- **The record states the claim's provenance and tells the reader not to count it.** Which
  claims were verified against the dev cut, by whom, and at what digest; and, in the same
  breath, that the reader of these bytes may not treat them as verified here.

What does not survive is a count of passing tests, or a mutation result, with nothing behind
it: a number a reader cannot reach is a number the record should not carry. An engine that
ships neither the tests nor the provenance has not made a weaker claim than the others; it
has made a claim it cannot support, and the shape that makes it unsupportable is the
engine's to fix rather than the reviewer's to work around.

The rule has a checker even where the gate is not one: **a reviewer must refuse an archive
whose record makes a claim its bytes cannot support, and the reviewer's verdict states which
claims it counted and which it could not.** The reviewer is the only party holding the bytes
and the record at the same time, so it is the only party who can make this judgement, and a
verdict that lists what it could not run is doing the work this clause asks for.

Two clauses in this document - 6.5 and section 7 - are checked by a reviewer rather than by a
program, and they say so in their own words. That is a pattern rather than an improvisation:
each of them is a judgement about bytes a person is holding, and each becomes a check in the
gate at the cut that can make it one. A clause whose checker is named is a rule; a clause
whose checker is nobody is a sentence somebody wrote.

## 8. What a green run establishes, and what it does not

Green here is conformance, not usefulness. A green real-engine run means the layer accepted
the documents: the fields the contract requires are present and of the required shape, the
units parse, the rows a cost is attributed to are verified and traceable, and the identity a
document declares resolves. It does not mean the numbers are right, that the engine is
useful, or that a refused property of an engine is visible here.

That gap is not hypothetical. Two engines whose own reviewers refused them produced
documents this layer accepted without a finding, because the refused properties - a
measurement table that is a list of artefacts rather than of work, an identity rule of the
engine's own - are invisible to a check that reads only the declaration and the files. The
same run accepted four current rows whose unit the layer could not parse into a rate, which
is why 6.5 exists. A reader who takes green as "this engine works" is reading a statement
nobody made.
