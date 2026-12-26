# What each check asserts, and how it was seen to fail

The gate enforces **CONTRACT v1.2**. Each rule and the check that carries it:

| rule | what it says | check |
| --- | --- | --- |
| R1 | basis is measured, derived or policy; a policy number names its rule in `derived_from` | c03 |
| R2 | `contract_version` is the string `"1.2"` everywhere, compared as two integers | c02 |
| R3 | `licence` is `{id, path, ...}`; both required; `path` names the LICENSE file | c02 |
| R4 | `capabilities.state` is `{store, key, files}`; settings live in `settings_state` | c02, c08 |
| R5 | one `cost` envelope per row, `secondary_costs` optional, `range` on every cost envelope | c02, c06 |
| R6 | `outputs[].size_bytes` is a plain integer, `readback` a sentence; an unverifiable number needs an envelope | c09 |
| R7 | the run result carries `contract_version`, `not_applicable`, `routing` | c09 |
| R8 | a damaged output returns `failed` or `verified: false` with the reason in `errors`; no exception escapes | c09 |
| R9 | `capabilities(live=False)` is callable by that name and answers without network | c01 |
| R10 | with no state location it refuses and creates nothing; given one it writes only inside it | c08, c13 |
| R11 | the shipped manifest equals what the code generates | c05 |
| R12 | every measured envelope carries a resolving `sample_ref` | c12 |
| R13 | a job's `inputs` is a list of `{kind, path}`; a mapping is refused by name | c14 |
| R14 | a cost envelope that says `basis: "measured"` carries at least the engine's own `min_samples` | c15 |
| R15 | one primary per `(kind, language)` slot; a second file there is an alternate format of the primary | c16 |
| R16 | a file output's kind is one of the contract's file kinds; a document is not a file output | c17 |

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

`contract_version` must be the contract this gate enforces, `"1.2"`, compared as
two integers, and must be the same value and type on every engine in the run: a
dispatcher comparing versions cannot compare `1` with `"1.2"`. An engine still
declaring `"1.0"` is refused by name, because the shape of a job's inputs and the
floor under a measured cost both changed in 1.1 and a gate that accepted 1.0 would
be judging a contract nobody is building to; 1.2 adds `outputs[].primary` and the
slot rule, and a gate that accepted 1.1 would be judging a contract nobody is
building to either.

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
- every `path` is a regular file inside the job's `outputs_dir`, after
  `realpath` then `normcase` (case fold), compared as equal or as a prefix
  followed by a separator. That is the integration layer's rule, in the layer's
  order, so an engine cannot pass here and fail there;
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
written beside the outputs directory) and `c16-output-directory` (a directory
reported at the size the OS gives it). Seen to pass: `reference-two-kinds` (text
and structured from one content), `reference-two-languages` (audio in two
languages), `reference-primary-and-alternate` (one file primary, a second format
beside it) and `reference-two-alternates` (primary wav with mp3 and flac
alternates, so the rule is not a rule against more than one alternate).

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
