# What each check asserts, and how it was seen to fail

The gate enforces **CONTRACT v1.4**. It still reads packages declaring 1.3 and judges them
against the rules both versions share; `spec.py` is the file that says which versions it
implements, and this line is checked against it before every pack. Each rule and the check
that carries it:

| rule | what it says | check |
| --- | --- | --- |
| R1 | basis is measured, derived or policy; a policy number names its rule in `derived_from` | c03 |
| R2 | `contract_version` is one of the versions the layer reads, compared as two integers, and never below the one it implements | c02 |
| R3 | `licence` is `{id, path, ...}`; both required; `path` names the LICENSE file | c02 |
| R4 | `capabilities.state` is `{store, key, files}`; settings live in `settings_state` | c02, c08 |
| R5 | one `cost` envelope per row, `secondary_costs` optional, `range` on every cost envelope. A row that declares the cost absent (`cost_state: not_measured_here`, `usable: false`, a note) carries no envelope, and is not judged for one: absent is free, null needs a reason, a value needs a measurement | c02, c06 |
| R6 | `outputs[].size_bytes` is a plain integer, `readback` a sentence; an unverifiable number needs an envelope | c09 |
| R7 | the run result carries `contract_version`, `not_applicable`, `routing` | c09 |
| R8 | a damaged output returns `failed` or `verified: false` with the reason in `errors`; no exception escapes | c09 |
| R9 | `capabilities(live=False)` is callable by that name and answers without network | c01 |
| R10 | with no state location it refuses and creates nothing; given one it writes only inside it | c08, c13 |
| R11 | the shipped manifest equals what the code generates | c05 |
| R12 | every measured envelope carries a resolving `sample_ref` | c12 |
| R13 | a job's `inputs` is a list of `{kind, path}`; a mapping is refused by name | c14 |
| R14 | a cost envelope that says `basis: "measured"` carries at least `min_samples`, and the floor is the contract's 3 | c15 |
| R19 | `tolerance` is at least half the spread, more than zero on a zero-spread row, at most ten times the larger of the spread and half the median, and above half the spread only with a stated `tolerance_rule`. A row that declares itself absent has no spread to judge and carries no tolerance | c06 |
| R15 | one primary per `(kind, language)` slot; a second file there is an alternate format of the primary | c16 |
| R16 | a file output's kind is one of the contract's file kinds; a document is not a file output | c17 |
| R17 | a verified output carries a digest and byte count the gate recomputes, and its checks enumerated; the manifest says what `verified` does and does not establish | c09, c02 |
| R20 | `name` is an identifier: grammar, length, case, reserved words, unique in the fleet | c18 |
| R21 | `live_volatile` declares what live may change; both directions; no timestamps in the declaration or the answer; two live=False answers identical with no field exempt; `$.live` excluded by name and said out loud; the comparison is both answers, never the manifest | c19 |
| R22 | only the fields in `free_text.json` may carry free text. The closed list is separately versioned and is at **1.3**: 16 fields, 92 tokens, and a reason line per token, including the tokens the grammar accepts and the list lacked, including the lowercase spellings of the byte measures | c20, c30 |
| R23 | `build` is `<version>+<12 hex>` over exactly the declared `shipped_paths`; every line of the manifest text ends in `\n` including the last; a declared path that is absent and a shipped file that is uncovered are both findings; the contract's test vector is reproduced | c21 |
| R18 | `min_samples` has a floor of 3, and every declared operation is priced or explained. A row that declares itself absent is not asked for samples: it has no measurement for them to sit behind | c15, c06 |
| R28 | the contract a package ships is identified by a digest over its own body (`contract_text` in the front matter), and every package in the fleet ships the same text | c28 |
| R29 | a published `cost.unit` is a TOKEN, not a sentence: `<measure>` alone, `<measure>/<denominator>`, `<measure> per <denominator>`, or `<measure> per N s clip`. The measures are ms, s, us, kB, MB and GB; the denominators are seconds, minutes, hours, jobs, images, pages, frames, files, units, runs, items, cues, kilobytes and megabytes, singular and plural. **The underscore spelling is refused**: `ms_per_image` is a third separator for a vocabulary that already has two, and a grammar that accepts whatever the fleet publishes grows every time somebody invents one. A row that is usable or published as current must parse; a row that publishes nothing is noted, not failed. **Which vocabulary governs:** c29 decides whether a unit parses and c20 decides whether a string is a record, and they are not two rules but one vocabulary seen twice - every form c29 accepts is a record under the closed list, which the self-test asserts over all 426 generated forms. Where they differ it is c20 that is wider (any single token with no whitespace is a record, so `ms_per_image` is not prose), never narrower, so a unit that satisfies c29 satisfies both | c29 |
| R30 | a package's copy of the closed list is the gate's list, field for field, token for token and version for version. The note is not compared: a copy that is the gate's list with the package's own note passes. **Hard since 1.4.16** - a difference here moves the verdict - and the self-test assertion `c30-is-hard-not-advisory` fails if anyone puts it back into the ADVISORY set | c30 |

Field names and shapes are the settled contract. Where the three engines'
own documents disagree with it, the gate reports the disagreement; it does not
pick a side.

Every check prints engine, field, path, expected and found.

## A name that means two things

A field name that carries two meanings across engines is a contract defect and
gets renamed, never tolerated. `costs[].encodings` became `costs[].codecs` for
that reason; see CHANGELOG.md for what an engine has to change.

## What an expectation has to come from

Every check states which manifest or capability field its expectation comes from,
including which `produces` kinds it treats as files. That list is
`spec.FILE_KINDS` (text, structured, audio, video, subtitles, image) and comes
from the contract: `outputs[]` are files, so a produces naming only a non-file
kind such as `decision` is satisfied by the document inside the run result.
Inside an envelope, a scalar member is data: the walker recurses only into dicts
and lists, so a string `unit` or a sentence `sample` can never reach a `.get()`.
The same holds before a row is reached: a document may type any field
differently from what the gate expects — `cost_rule` is an object in one engine
and a sentence in another — so nothing is read without its type being known
first, in the preamble as well as inside the rows.
If an expectation comes from no field in the contract, the check is wrong, not
the engine. Four defects in this gate were of that kind, all of them asking an
engine for something the contract never required.

## A note on reports from the 1.0.3 and 1.0.4 tarballs

Those two archives were built without a bytecode check, and a stale `__pycache__`
travelled inside them. A report produced from either tarball can print a version
line that is older than the code it ran, so its header cannot be trusted as
evidence of which build produced it. The checks in those builds are unaffected;
only the version line is. Every later archive is built by `python -m conformance
package`, which refuses to package bytecode, unpacks the result into a clean
directory and compares the printed header with the `GATE_VERSION` it shipped.

## c01_calls_exist — the three calls exist and answer

`manifest()`, `capabilities(live=False)` and `run(job, progress, cancel)` exist,
answer, and use the contract's keyword names. `capabilities(live=False)` must
answer with the network blocked, because that is how the app renders a voice or
format list before the network is up. `manifest.entry` must name the factory
that actually answered.

Seen to fail: `c01-run-without-progress` — `run()` has no `progress` parameter,
so no progress event can reach the app.

## c02_required_fields — required field names are present

Every field the contract names is present in both documents, including inside
`operations[]`, `accepts[]`, `produces[]`, `resources`, `licence`, `entry`,
`limits`, `state`, `cancellation`, and each `costs[]` row and its `cost`
envelope. Extra fields are allowed. A field missing from many rows is reported
once per field with the count.

`contract_version` must be a member of the set this run judges against, compared as
two integers, and must be the same value and type on every engine in the run: a
dispatcher comparing versions cannot compare `1` with `"1.3"`. The set is resolved,
never assumed: `--contract-versions` first, then the integration layer
named by `--layer` (`engine_link.link`, imported as a package, with
`--layer-root` when it is not installed), and with neither the run is a gate error. The
gate has no set of its own to fall back on. An engine below the version the layer
implements is refused by name, because a version the runtime still serves but these
checks no longer describe would pass a gate that has stopped describing it: 1.1
changed the shape of a job's inputs and the floor under a measured cost, and 1.2
added `outputs[].primary` and the slot rule. The run result's own `contract_version`
must equal the manifest's.

`accepts[].encodings` is the character encodings a text input may arrive in: a
list of strings, or null with a reason for an engine that reads no text.
`accepts[].codecs` is the stream kinds accepted: an object of `video`, `audio`
and `subtitle` to a codec name or null. Neither is inferred from the other, and
one is never accepted in place of the other.

Seen to fail: `c02-missing-licence` — the manifest carries no licence block;
`c02b-old-contract-version` — the engine still declares contract `"1.0"`. Seen
to pass with both fields present and typed: the reference (a list of encodings,
`codecs` null with a reason) and `reference-image-only-engine` (a list of
encodings and an object of codecs).

## c03_numbers_enveloped — every number is an envelope

Every number in the manifest and the capability answer is an envelope with
`value`, `unit`, `basis` (`measured` or `derived`), `measured_at`, `sample`,
`source`, and `derived_from` when derived; a measured envelope must carry a
non-empty sample and source. A bare number is a failure named by its path.
`contract_version` is an identifier, not a measurement, and is skipped here;
check 2 covers it.

Contract v1.2 (R1) admits three basis values: `measured`, `derived` and `policy`,
and a `policy` number names its rule in `derived_from` exactly as a derived one
names its inputs. `--allow-basis` can narrow the list for an older engine.

Seen to fail: `c03-bare-number` — `resources.ram_mb` is `70`.

## c04_not_applicable — a field that does not apply is null and explained

Every null in either document is listed in that document's `not_applicable` as
`{field, reason}` with a non-empty reason; a null with no entry is a failure, and
an entry with no reason is a failure.

`not_applicable` names only fields that exist in the document and are null. What
an engine does not handle at all is scope, and scope lives in `scope_excluded`
as `{field, reason}` with a non-empty reason, written either as a list of those
objects or as a mapping of field to reason. An entry in `not_applicable` whose
field is present and non-null, or absent from the document, is a failure naming
where it belongs.

Field matching accepts `name[i]` and `name[]` for list entries, and an entry for
a parent path covers its children (`costs[].encodings` covers
`costs[3].encodings.video`).

Seen to fail: `c04-null-without-entry` (`limits.max_minutes` is null with no
entry) and `c04b-scope-in-not-applicable` (a scope declaration sitting in
`not_applicable`).

## c05_manifest_from_code — the manifest is generated from code

Three parts, and a file compared with itself proves nothing:

1. the served manifest equals the document the code regenerates
   (`build_manifest()` when the engine has one);
2. the gate changes a code-owned value (the module attribute that holds the
   version, or the id) and shows the regenerated manifest changes with it;
3. `id`, `version` and operation ids agree with what the code declares.

Seen to fail: `c05-static-manifest` — the manifest is a hand-written literal, so
changing the code changes nothing.

## c06_cost_arithmetic — cost envelopes obey the arithmetic

For each cost row: `value` is the median of the sample set, `range` is that set's
min and max, `tolerance` is half the spread, `samples` counts the set. An
envelope with `expired: true` must report `cost_state: "unknown"` and
`usable: false`; `usable: true` requires `cost_state: "current"` and
`expired: false`; an envelope whose `expires_at` has passed cannot say
`expired: false`. Fewer than the `min_samples` sibling envelope at the top level of the manifest
(`cost_rule` is a sentence, and nothing is read inside it) ok runs means
`cost_state: "unknown"`, never `"current"`. That last rule is c06's; the floor
under an envelope that claims to be measured is c15's, and it is a different
question (see below).

No member of a cost entry is read without its type being checked first: a member
of the wrong type is a finding naming the index, the member and the type found,
and a row the check cannot read is reported as unreadable rather than raised.
A check that crashes on a document is worse than the defect it was looking for.

`cost` is one envelope; `secondary_costs`, when present, is a list of envelopes
for other dimensions of the same measurement, and each of them is judged too:
its own `range` must be two numbers with low <= high and the value inside them,
`expires_at` must be present, and a measured one carries `sample_ref`. A shape
the gate does not expect is reported as a finding, never raised as a crash.

A cost entry publishes its sample values, not only a count and a range, so a
reader can recompute the median rather than bound it. When the values are there
the gate recomputes and compares; when they are missing that is a finding, not a
note.

Seen to fail: `c06-wrong-median` (the value is 25 where the median of the
reported samples is 20), `c06b-secondary-range` (a secondary envelope whose range
is not a range) and `c06c-no-sample-values` (a count and a range with no values).

## c07_declared_flags — streaming, translates and cancellation are declared

`streaming` and `translates` are present and are booleans (not the string
`"false"`, not absent); `cancellation.granularity` is a non-empty string and
`cancellation.worst_case_ms` is an envelope with a number. A missing flag is a
failure, never a default.

Seen to fail: `c07-streaming-not-boolean` — `streaming: "false"`.

## c08_state_isolation — state lives in the given store, not beside the code

The capability answer names `state.store`, `state.key` and `state.files`; the
engine starts from the state directory the app gives it; and a run leaves the
package directory byte-for-byte unchanged (the gate hashes every file before and
after, and names any file added, changed or removed).

Seen to fail: `c08-writes-beside-code` — `capabilities()` writes a cache file
inside the package directory.

## c09_run_result — the run result is well formed and its verification is real

Every field of the result is present; `status` is `ok`, `failed` or `cancelled`;
outputs are required only from an operation whose manifest entry declares
`produces`: an operation that declares none is a probe by another name, and
producing nothing is correct for it;
each output has `kind`, `path`, `size_bytes` (a plain integer), `format`,
`language`, `verified` (a boolean) and `primary` (a boolean, contract 1.2); a verified output carries the `readback` sentence that
verified it; `errors` are `{code, detail}` objects; `routing` records a readable
reason; progress events have the six contract fields.

Verification is then tested rather than trusted: the gate runs the job again
with a watcher that truncates each delivered output the moment it is written. An
engine that still reports `verified: true` for a zero-byte file is lying; one
that reports `verified: false` with the reason in `errors` is right; one that
raises instead of returning a result has broken the contract too.

The job the gate runs is built from the operation's declared input kinds: it
supplies each kind it can actually build (text, subtitles, audio, a real 4x4
PNG, a one-page PDF, video when ffmpeg is on PATH), runs the first kind through
the whole check set, and runs every further declared kind through this check too,
because c09 is the check that proves an input path produces and verifies output.
It says in the report which kind each run used, and fails naming the kinds when
none can be supplied. An engine never has to declare an input it refuses in
order to be run.

### What the harness supplies, and what it does not

| kind | what is written |
| --- | --- |
| text | a two-sentence `.txt` |
| subtitles | a two-cue `.srt` |
| audio, media | 0.6 s of 440 Hz tone as `.wav` |
| image | a real 4x4 PNG (white field, black diagonal), zlib and CRC correct |
| pdf, document | a one-page PDF with a known sentence and a correct xref table |
| video | a 0.4 s clip, only when `ffmpeg` is on PATH |
| anything else | nothing: a finding naming the kind, never a silent skip |

A kind outside this table is a gap in the harness, and the report says so rather
than passing the engine.

Seen to fail: `c09-lying-verify` — `verified: true` for a file that was never
read back. Seen to pass with the corruption test actually exercised:
`reference-image-only-engine`, an engine whose only input is a PNG.

## c10_schema_exemption — a nested schema is exempt only through the registry

A nested document that carries its own `schema` is exempt from the envelope walk
only if that schema string is registered in `conformance/spec.py`, and then it is
validated against the registry entry (its required keys and types) instead of
being trusted. The dict validated is the one that carries the schema: a registry
entry's `at` path is followed only when the wrapper actually holds a document
there, so `{schema, decision: {...}}` and a decision that carries its own schema
are both read correctly. An unregistered schema exempts nothing and its numbers are walked;
a registered schema the document does not satisfy is a failure. The registry is
itself validated at every run: an entry with no required keys, no owner or no
version is a gate error, because such an entry would exempt anything.

Seen to pass: the reference, and `reference-schema-inside-decision` where the
nested document carries its own schema with no wrapper. Seen to fail:
`c10-unregistered-schema` (a schema the gate never registered) and
`c10b-registered-but-invalid` (a registered schema the document does not
satisfy).

## c11_routing — the dispatcher routes on capability and usable cost

Given two engines that can both serve one request, the dispatcher chooses by
declared capability plus a usable measured cost, and records the reason and every
alternative. It never prices a request with an expired or unknown cost, never
presents such a cost as a number, decides expiry from `expires_at` as well as the
engine's own flags (so a document that forgets `expired` cannot smuggle a stale
number past it), does not price a request with a cost measured for another
operation or format, and answers the same way twice.

The three engines' surfaces are disjoint by design: dub takes text and produces
audio, transform takes media and produces a decision document, read takes image,
pdf and video and produces text. So a cross-engine routing case is **not
applicable** to this fleet, and the report says exactly that, with each engine's
declared surface and the reason: no two of them declare the same operation, input
kind and format, so no request can reach two of them. That is recorded as not
applicable with its reason, not as an open item. The check stays in place for the
day an engine gains an overlapping operation, input kind and format, and until
then it is exercised on a pair of capability documents shipped in
`conformance/fixtures/routing/pair.json`.

Seen to fail: `c11-naive-router` — the same check run with `--router-mode naive`,
a dispatcher that prices a request on an expired cost. This is the one check
whose subject is the gate's own code, so its fault injection is a broken
dispatcher rather than a broken engine document.

## c12_sample_provenance — every measured number names an artefact that resolves

`sample` is a sentence, and a sentence can be invented. Every measured envelope
in both documents carries `sample_ref`, which must resolve:

- `file:<path>#<record>` — a measurements file that ships beside the manifest,
  holding a record with `recorded_at`, `evidence` and `how_to_reproduce`;
- `state:<row>` — a row in the engine's state store, carrying a date.

Any other form fails; a ref that names a record or a row that does not exist
fails, naming what was looked for. A measured envelope with no `sample_ref` at
all fails, with the count and the first paths.

Seen to fail: `c12-fabricated-file-ref` (`file:measurements.json#made-up-artefact`)
and `c12b-state-ref-with-no-row` (`state:costs.transform.missing`).

## c13_state_location — with no state location the engine refuses

Run in a fresh process with `HOME` pointed at an empty directory and no state
location given. The engine must refuse with a named error saying what is missing.
An engine that constructs and runs anyway has invented a location; one that
creates anything under `HOME` fails, and the file is named.

Seen to fail: `c13-default-state-in-home` — the engine falls back to
`~/.fixture-engine-state.json`.

## c14_job_inputs — the harness sends the declared shape, and a mapping is refused

Contract v1.2 declares one shape for a job's inputs: a list of `{kind, path}`
objects. The gate asserts both halves of that, because either half alone can be
satisfied while the two sides drift apart:

1. **what the harness sent.** Every job the harness built for the run — the
   primary one and each further declared input kind — carries `inputs` as a
   non-empty list, and every entry is an object with a non-empty string `kind`
   and a non-empty string `path`. A harness that regressed to the 1.0 mapping
   (`{"subtitles": path}`) would pass an engine that never conformed, so the gate
   reads its own jobs, not only the engine's answer.
2. **what the engine does with a mapping.** Once, after the real run, the probe
   sends the same job with `inputs` as a mapping of kind to path. The engine must
   refuse it *by name*: a result with `status` failed (or cancelled) whose
   `errors` name `inputs`, or an exception whose message does. An engine that
   answers `ok`, or fails without naming the field, has not refused the shape; it
   has guessed, and guessing is how a harness and an engine drift apart without
   either noticing. An accidental `TypeError` from indexing a dict is not a named
   refusal.

Seen to fail: `c14-job-inputs-mapping` — an engine that silently accepts the old
mapping shape; `c14b-harness-sends-mapping` — the same engine run with
`--input-shape mapping`, where the gate itself sends the 1.0 shape and the check
names the mapping the harness built.

## c15_cost_sample_count — a measured cost carries the declared min_samples

The engine declares a minimum sample count (`min_samples`, a sibling envelope at
the top level of the manifest). A cost envelope that says `basis: "measured"` is
claiming a measurement, so it must have at least that many samples behind it.
The count is the number of values in `samples.values` when the row publishes
them, and the declared `samples` count otherwise; a secondary envelope's own
`samples`, when it has one, is used for that envelope.

An envelope carrying one observation, a median of one and a spread of zero is
arithmetically perfect and completely uninformative: c06 recomputes the median
from the samples and finds it right. That is the gap this check exists to close.
A measured envelope with fewer samples than the engine's own rule demands is a
number with invented provenance, and it fails by name, with the field and both
counts.

The defect is claiming measurement, not lacking it. An envelope whose basis is
not `measured` — a policy number, a derived one, a row the engine has not
measured yet — is not asked for samples at all: it is honest about having no
data, and the dispatcher will not use it as a number. `reference-unmeasured-cost`
is a self-test case that must pass for that reason.

The `samples` envelope itself is not judged by this check: it describes the
sample set, so asking it for a minimum number of samples would be circular. c06
requires its values to be there and to reproduce the median.

Seen to fail: `c15-single-sample-cost` — a cost row that says `basis:
"measured"`, publishes one sample, and declares `min_samples` of three.

## c16_output_slots — one primary per slot, in the directory the job gave

An output slot is the pair `(kind, language)`. A run may put more than one file
in a slot, because the same audio or the same report in two formats is a
convenience, not a defect. What it may not do is leave an app guessing: exactly
one file in each slot is marked `primary: true`, and every other file in that
slot is an alternate format of it, declaring a `format` different from the
primary's.

Per run, and per further declared input kind the harness exercised:

- every output's `kind` is one the operation declares in its `produces`;
- every `path` is a regular file inside the job's `outputs_dir`. A relative path
  is joined onto the outputs directory first, exactly as the layer joins it; then
  `realpath`, then `normcase` (case fold), then equal or a prefix closed by a
  separator. That is the integration layer's rule, in the layer's order and with
  the layer's `output_outside_workspace` verdict, so an engine cannot pass here
  and fail there. A path that does not exist yet is resolved lexically, not
  refused, because the layer resolves it that way before the file is opened;
- `size_bytes` equals the real size of the file;
- every slot has exactly one primary, and no slot has two;
- every non-primary's `format` differs from its slot's primary, and no two
  alternates in one slot share a format: `primary wav, alternate mp3, alternate
  mp3` leaves an app with two files it still cannot choose between, which is the
  original defect wearing a primary.

A slot with no primary fails: two files, neither the one to read, is exactly the
ambiguity the rule exists for. A slot with two primaries fails for the same
reason from the other side.

Seen to fail: `c16-two-primaries`, `c16-slot-without-primary`,
`c16-secondary-same-format`, `c16-two-alternates-same-format`,
`c16-undeclared-kind`, `c16-output-outside` (a real file of the right size,
written beside the outputs directory), `c16-relative-output-escape` (a relative
`../escaped.txt`, joined and then refused) and `c16-output-directory` (a directory
reported at the size the OS gives it). Seen to pass: `reference-two-kinds` (text
and structured from one content), `reference-two-languages` (audio in two
languages), `reference-primary-and-alternate` (one file primary, a second format
beside it), `reference-two-alternates` (primary wav with mp3 and flac alternates,
so the rule is not a rule against more than one alternate) and
`reference-relative-output` (a relative `out.txt`, joined onto the outputs
directory and accepted).

Case folding is not exercised by this self-test. `os.path.normcase` is a no-op on
POSIX, so a case-only escape cannot be built on the Linux run: the assertion is
present and unexercised there, which is not the same as passing. It is exercised
on a case-insensitive filesystem, and the Windows runner owns that.

## c17_output_file_kind — a file output is a kind the contract can render

Separate from slots, because it is a different failure: an app handed a file it
has no renderer for. `spec.FILE_KINDS` is the closed list of kinds that are
files — text, structured, audio, video, subtitles, image. A file output whose
kind is anything else, `report` included, is off-contract however the manifest
declares it: the document belongs in the run result's `report`, and the file, if
there is one, is `text` or `structured`.

Seen to fail: `c17-non-file-kind` — a file declared with kind `report`, which the
manifest does declare, so c16 is satisfied and c17 is the check that catches it.

## c28 to c30 — what each one asserts, and how it was seen to fail

The last three checks arrived with 1.4.14. As of 1.4.16 one is advisory and two are hard,
and the difference is stated per row rather than left to the reader.

| check | asserts | seen to fail |
| --- | --- | --- |
| c28_contract_text | the contract a package ships carries a `contract_text` digest of its own body, and every package in the fleet ships the same text | `c28-a-line-that-does-not-describe-its-own-text`, `c28-two-packages-with-different-text` — advisory |
| c29_unit_grammar | a published unit is a token that parses into a rate, per R29 | `c29-a-usable-row-with-ms-10s-fails`, `c29-the-grammar-parses-what-it-says-and-nothing-else` — HARD |
| c30_free_text_copy | a package's copy of the closed list is the gate's list, per R30 | `c30-a-copy-missing-a-grammar-token-names-it`, `c30-a-copy-at-an-older-list-version-fails` — HARD since 1.4.16, with the flip asserted in the self-test |

The two vocabularies for a unit were, for one hour, a contradiction rather than a tolerance:
c29 lowercases a unit before matching a measure and c20 matches tokens case-sensitively, so
`kb per page` parsed as a unit and was not a record, and an engine could satisfy one check and
fail the other on the same field. The list now carries the lowercase byte measures with the
reason on each line, and the self-test generates every form the grammar accepts and asserts
each one is a record under the list. That is the check that would have caught it.

c29 was hard before R29 existed, and it red a real package on a rule nobody had written
down: six units on OCR, two `ms_per_image` and four `ms/10s`. That is the failure this
document exists to prevent, and it was the reviewer's finding rather than ours. R29 now
states the grammar as the gate enforces it, including what is refused, so the red is
actionable. The grammar did not widen to accept the fleet's spelling: the fleet changes its
spelling, and the numbers do not move.

The floor, and what it means for an extra field

A document may carry fields the contract does not name. The gate validates the
fields it names, and it does not reject a name it does not know: a gate that did
would make the gate the contract, and an engine could not describe itself without
a gate release.

The envelope and `not_applicable` rules apply to every number and every null in
the manifest and the capability answer, wherever it sits, including inside a
field the contract never named. The run result is not walked the same way:
nothing there inspects an extra field. So a number an app is meant to read must
live in a field the contract names. An unnamed number is unreadable by
definition, and a cost hidden in an extra field is a cost nobody can act on.

## A document must not drift from the code it describes

Two engines arrived independently at the same test: formats-engine asserts that
every name in its `verification_rule` sentence is a key of `outputs[].checks`,
and the TTS engine asserts that every error code it raises appears in its
declared list. A document that can drift from the code that produces it is a
document that lies slowly. The gate cannot see inside an engine, but it requires
the fields those tests protect (`verification_rule`, `checks`, `does_not_establish`)
so the sentence and the field have to exist together.

## What the gate cannot see: it imports the engine

The probe imports the engine into the gate's own process and calls it. So an
engine can detect the gate and behave differently under review, and every document
the gate reads is produced by the engine at probe time. That is inherent to
probing a Python package, and it is written down here rather than fixed.

The app-side layer is the same rules written a second time, on purpose: the gate
runs before an engine ships and the layer runs on a user's machine, and c16's
containment test is copied from the layer line for line rather than described to
it. That is why the layer exists as a second pair of eyes at runtime, and why a
disagreement between the two is a gate bug until proven otherwise.

## A schema is honoured only where the contract puts the report

In the run result, the report's own document may carry a `schema`, and
`{schema, decision}` exempts `decision`. Anywhere else — the manifest, the
capability answer, another dict inside the run result — a `schema` is a c10
finding and exempts nothing. A document that describes itself with an exemption it
cannot use is describing itself wrongly, and that is the finding.

A schema inside the report is exempt along with the report, and everything in it
is exempt: the report is the document the exemption exists for, so walking inside
it would be inconsistent with exempting it at all. That is stated rather than
checked, and it is the one place where an engine can put a number the gate does
not walk.

## Whole names, never substrings

Where the gate asks whether a name appears in a list of names, it compares whole
names. The priced-or-explained rule in c06 was written as a substring match once,
so a `scope_excluded` entry called `threads` satisfied an unpriced operation called
`read`; that is the worst kind of finding, because the check reports that it judged
something it did not. `c06f-unpriced-operation-substring` is the variant that
keeps it honest.

## A verified output has bytes

A verified file output must be more than zero bytes: the digest of nothing is an
honest digest of nothing, so a zero-byte file used to pass every check. A
zero-byte output is a failed run.

## Tolerance: at least half the spread, larger only with a rule

`tolerance` is at least half the spread of the row's own samples. It may be
larger, but only when the manifest carries a `tolerance_rule` sentence saying why.
Identical samples have a zero spread, half of zero is zero, and a zero tolerance
claims the cost is exact, so a zero-spread row must publish a tolerance greater
than zero and say why.

The cap is ten times the larger of the spread and half the median, and the base is
never zero, or the floor and the cap would collide on the case they exist for. The
cap is a bound on a weaker claim rather than a judgement about the sentence: a
tolerance is a claim about variance and nothing in the dispatcher consumes it, so
an overstated one is a weaker claim, not a false one. That is why the gate bounds
it and does not try to evaluate what the rule says.

The six cases the two rules have to agree on, all in the self-test: 25 with no
rule passes, 26 with no rule fails, 26 with a rule passes, 40 with a rule passes,
100000 with a rule fails, and zero spread fails at zero while passing at a floored
tolerance with a rule.

## c06, c09 and c15 after the 1.3 rebuild

c06 judges **every** cost row: there is no cap and no note claiming work the code
did not do. No cost entries at all is a finding, not a skip, and every operation
the manifest declares must be priced or explained by a `not_applicable` or
`scope_excluded` entry naming it.

c09's verification is deterministic. A verified output's `readback` must carry a
sha256 digest and a byte count; the gate recomputes both from the file on disk, so
no poller and no timing window is involved. The corrupter remains as an extra
probe that can add a finding and can never be the pass condition.

c15's floor is the contract's, `spec.MIN_SAMPLES_FLOOR = 3`, not the engine's own
declaration. A declared `min_samples` below it is a finding and the floor stays 3,
so an engine cannot exempt its own single-sample costs by declaring 1. An engine
may declare more than 3; it may never declare less.

## The contract set is resolved, not assumed

The gate asks, in this order: `--contract-versions`; the integration layer
(`link.supported_contract_versions`, `link.implemented_contract_version`). There is
no third source. With neither a flag nor a layer the gate reports a gate error and
exits 2: a gate that resolved its own set when nobody answered would be green on a
machine where the layer was never installed, which is the defect this replaces. The
report names the source next to the set, and a run told by flag says plainly that
the layer was not consulted, because a flag run has not confirmed that the layer
agrees.
A gate that compared against its own constant would disagree with the layer the day
the layer reads a second version, and the layer is what runs on a user's machine.

## c18 to c27 — what each one asserts, and how it was seen to fail

The gate's checks up to c17 have a section each above. These ten are written here as
one table plus the one line per check that says how the check was seen to fail, because
a check that has never been seen to fail is a comment.

| check | asserts | seen to fail |
| --- | --- | --- |
| c18_name_identifier | `name` is an identifier the contract's grammar accepts, not a label the app renders | `c18-name-is-a-label` |
| c19_live_volatile | `live_volatile` declares what live may change, in both directions, with no timestamp in the declaration or the answer, and two `live=False` answers identical | `c19-no-live-volatile`, `c19b-nondeterministic-answer`, `c19c-timestamp-in-answer`, `c19d-timestamp-drifts-between-calls`, `c19e-live-difference-unlisted` |
| c20_free_text | only the closed list may carry free text, and free text is a sentence rather than a token | `c20-prose-purpose` |
| c21_build_identity | `build` names the tree the package was packed from, over the declared shipped set | `c21-build-not-the-tree`, `c21c-shipped-bogus-entry`, `c21d-shipped-missing-entry`, `c21e-shipped-unsorted` |
| c22_measurement_dates | a measured envelope is dated the day its artefact records | `c22-measured-at-not-the-artefact` |
| c23_refresh_window | the window `refresh_after` declares is the window the engine's own envelopes carry | advisory until the contract paragraph lands; the rule is stated here and the row reports on every run |
| c24_not_applicable_path | an entry's field is null in every row its own path names, not just one | `c24-not-applicable-while-published`, `c24-path-reaches-many-some-published` |
| c25_published_build | a cost row published as current belongs to the machine rendering the document | `c25-no-rendering-identity` |
| c26_foreign_table | an engine publishes no cost for a table it did not measure, and a row that shares its `(format, intent)` key with a verified row is judged on the `cost.sample_ref` citation it makes rather than on the key | `c26-no-declaration`, `c26-foreign-row-published`, `c26-verified-row-with-an-empty-stamp`, `c26-a-table-of-rows-the-leg-cannot-read`, `c26-unjoinable-table-publishing-nothing-passes`, `c26-object-keyed-table-is-enumerated`, `c26-unenumerable-table-is-the-gates-limit`, and the shared-key citation set: `c26-shared-key-cites-the-verified-row`, `-an-even-sample-median`, `-a-foreign-record`, `-a-failed-record`, `-a-record-without-the-number`, `-a-stale-record`, `-cites-nothing`, `-a-record-that-is-not-there` |
| c27_swallow_handlers | handlers that return or pass on a caught error, counted by the pinned tool | not yet: the tool has no digest in `conformance/baselines/`, so the row reports the gap by name on every run rather than counting zero |

Three of these were changed after they were seen to be coarser than the claim they
tested, and the change is the reason each has a case of its own now:

c26's row finder used to read only a list found under one of six guessed names, which
is the schema guess its own docstring forbids. It reported a package that serves an
object keyed by record id as a package that "served no table with rows", which is a
false statement about the engine, and its verdict rested on a row count. It now
enumerates either shape, says "the gate could not enumerate rows at <path>" when it
finds neither, and takes its verdict from the answer: a published cost with no
verified row behind it. The row count explains the verdict; it does not become it.

c26 also counted every row whose key collided with a verified row as unattributable
and failed it. On formats r50 that was four rows whose own document named the
producing muxer in `cost.sample_ref`. The citation is now resolved, dated against the
cost it explains, and required to carry a number the published value is derived from -
a member of a number set the record carries, or that set's median, because an
even-sized set's median need not be a member (ocr's `cost.read.named` is the median of
80 runs and appears nowhere in them).

c05 compared the served manifest against a regenerated one and reported
`build_identity` as a code difference. Those digests are the machine's own binaries;
a regeneration on another machine cannot reproduce them. The block is now excluded by
name and printed with both values, because a check that excludes a field silently will
one day exclude the wrong field and nobody will see it.

c04 asked only that a reason be non-empty, so a mapping of field to code passed as an
explanation. It now requires the list shape and a reason of at least
`spec.FREE_TEXT_MIN_WORDS` words, the same number c20 reads for free text.

c12 asked that a cited artefact resolve. It now also requires it to be a member of the
shipped set, resolved against the declared `shipped_paths` expanded over the package
rather than against the filesystem - because a shipped cut may cite only what it
ships, and a dev tree with the reports lying around would pass a filesystem check by
accident. The archive's own member list is not in this leg's hands when it runs on an
extracted tree; c21 is where the declared set and the packed set are compared.

## The rendering machine, the row, and the pointer — rules the contract states and the gate follows

R22. An engine that writes measurement records declares `measurement_table` with `path`,
`kind` and `build_pointer`, and the pointer names the identity of the machine that took
them **in the same value space the rows use**. A hostname or a date is not that value: a
comparison between two kinds of value cannot be made, and a pointer that resolves to the
wrong kind is worse than a null, because the null is honest and the hostname looks like an
answer. Read by c25 and c26.

R23. An engine that cannot name the machine leaves the pointer's target null, writes a
machine-readable reason beside it, and publishes no cost row as `current`. Unknown
withholds. The three cases are checkable and different: null with a reason and nothing
published is a pass with a note; null with no reason is a finding; null with a reason and a
current cost published is a finding, and it is the dangerous one.

R24. A published cost is traceable to the row that produced it: `format`, `intent`,
`status`, and `measured_on` where the engine has an identity. A collection whose entries
carry none of these lists files rather than work, and no cost may be published from it.
There is no second join path for artefact collections.

R25. A declared pointer is read, and read first: the gate resolves it against the document
at the declared `path` and does not fall back to a list of field names it knows, because a
gate that guesses rewards the engine whose field happens to be called `build_identity` and
punishes the one that declared. A pointer that lands on null, on an absent field or on the
wrong document is a finding that names the pointer and the document.

A table is enumerated by what it holds - a list of rows, or an object keyed by record id -
and enumeration is not judgement. That distinction is why c26 reached six artefacts on tts
and printed a limit instead of a finding: reading what is there is not the same as deciding
whether it can be joined to a cost, and R24 is the rule that decides it.
