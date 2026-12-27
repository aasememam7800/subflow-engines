# Changes an engine has to make

## 1.4.10 — a document's rows belong to the machine that measured them, and a foreign table is judged

- **c25_published_build, new and required.** A row that carries a measurement must be
  stamped with the identity the document reports for the machine rendering it
  (`build.identity` here, `host_identity` or `rendered_on` elsewhere), and a cost row
  published as current that names a machine must name that one. Until 1.4.10 nothing
  compared the two: the engine compared its table header against the live machine at
  runtime, and neither the document nor the gate asked whether a row's stamp agreed with
  the header it sits under.
- **The table is the document, and it is read where the engine says it is.** c25 reads
  the tables the capability answer declares in `state.files`, and falls back to the
  package only when nothing is declared, so a broken declaration stays c08's finding
  rather than becoming a silent pass here. A package search first would have found the
  copy the engine shipped, which is the document before whatever the engine did to its
  own copy.
- **A row is judged by its own numbers.** A row that reports attempts and seconds must
  say which machine spent them; a row excluded before anything ran reports zero and is
  not asked for a stamp. That predicate needs no engine's status word, which is what
  lets the same check run against three engines whose vocabulary differs.
- **Two legs, and the record says which ran.** Leg one is internal consistency and needs
  no trust. Leg two is the identity the engine declares for itself at load, recorded by
  the probe: weaker, because an engine that declares its identity wrongly passes it, and
  worth running because it catches a document that is internally consistent and names
  the wrong host.
- **The finding quotes the engine's own vocabulary.** An engine whose documents name no
  rendering machine is a finding, not a pass, and the text says what its nearest
  machine-facing stamp is and where. On the repo trees at 841d9f9 that is ocr: "no
  document in the package names a rendering machine, and 7 of 7 rows are published as
  current with nothing saying which machine measured them".
- **c26_foreign_table, new and required.** The engine declares
  `measurement_table: {path, kind: host-read|packaged, foreign_fixture?, build_pointer?}`.
  The gate constructs a second document from that declaration alone - the engine's own
  fixture, or a build pointer rewritten to a build no host recognises - probes the same
  package against it, and judges what the engine publishes: a row measured on this
  machine must be published as a cost, a row measured elsewhere must not be, and a row
  with no verified measurement must not be either. An engine that declares neither
  construction is refused by name at fail weight, and the text says "no measurement_table
  declaration": a skip and a pass look the same to a reader, and the difference here is
  the whole point of the leg.
- **c24 counts what its path reached.** An entry whose path reaches no value in the
  document it sits in is now a finding. A path that reaches nothing and a path that
  reaches only nulls both published no value and both used to read as agreement; they
  are not the same statement, and the difference is what hid a broken resolver behind a
  green in a reviewer's own tool for a whole round.
- **c27_swallow_handlers, new and advisory.** The count of handlers that return or pass
  on a caught error is made by the reviewer's tool, not by a second implementation in
  this gate. No digest is pinned in conformance/baselines/ yet, so the row says "the
  handler sweep tool is not wired" by name on every run. It is advisory: it reports and
  does not move the verdict.
- **The weights are unchanged and stated, because they were asked about.** A skip never
  counts as a pass and is printed on the verdict line beside the fail count; an advisory
  finding is counted on its own and excluded from the verdict; a check that cannot run
  for a reason the engine owns is a fail with the reason, not a skip. c26 is the case
  that made this explicit: an engine that does not say where its table is does not get
  an overall green.

## 1.4.9 — a row-level fact stated at shape level is now a finding

- **c24_not_applicable_path, new and required.** A `not_applicable` entry names a field path and
  says the field does not apply. This check resolves that path against the document the entry
  sits in and reports when any row the path names publishes a value there: "not_applicable for
  costs[].codecs, and the document publishes a value for it in 4 of 7 rows".
- **The name of the defect is a row-level fact stated at shape level.** The sentence is true of
  the rows the engine had in mind and false of the other rows under the same path, and it is
  written once, against the shape. The fix that follows from the name is not "delete the entry"
  but "explain it per row when the rows disagree": a shape-level sentence is only true when
  every row under it agrees.
- **c04 could not see it, and that is why this is a new check.** c04 asks that a field be null
  somewhere and explained; a shape entry is satisfied by one null anywhere under it. It never
  asks whether the same field is non-null on another row the entry speaks for. On 2026-12-27 all
  three signed engines passed c04 while two of them carried this defect.
- **What counts as a published value, because that choice is the check.** A missing key publishes
  nothing. None publishes nothing. A dict or a list publishes when it carries at least one
  non-null leaf at any depth, so `{"video": null, "audio": null}` says what a null says. An empty
  dict and an empty list carry no leaf and publish nothing. An empty string IS a published value:
  it is a scalar the engine chose to write, and a field that does not apply is written as null.
- **The path is read as the entry wrote it.** `languages[0].obtain` names row 0; only `[]` or
  `[*]` speaks for every row. Normalising the path first would widen a single-row entry into a
  shape entry and report rows it never mentioned, which is the same class of error as the defect.
- **The reason text is not judged.** Whether a reason is true of the document is not a mechanical
  question, and a check that pretended to answer it would wave through the documents this one
  catches.
- **The selftest shows it failing.** The variant appends a cost row that publishes a codec to a
  document whose other row does not, and files the entry at shape level. c04 passes that
  document, c24 fails it, and the clean reference and the image-only reference both stay green.

## 1.4.8 — an advisory check, so a rule that is not in the contract yet still reports

- **Checks can be advisory.** An advisory check reports on every run and never changes the
  verdict: a failure is counted on its own, printed on the verdict line as `advisory N`, and
  excluded from the fail count and from the engine's status. The flag is carried through a
  report rebuilt from its own JSON, so a reader cannot turn an advisory finding into a red
  verdict by re-rendering it, and the selftest pins the non-effect with a case that fails the
  advisory check and asserts the verdict does not move.
- **c23_refresh_window, new and advisory.** The window `refresh_after` declares, in calendar
  days, must equal the distance between `measured_at` and `expires_at` on the engine's own
  measured envelopes, on the manifest and on the capability answer. It is advisory because
  the contract paragraph that defines `refresh_after` as how long a published number stays
  usable lands with the next contract version; it becomes required in that same change. Until
  then every run carries the row and the count.
- **Calendar days, not elapsed time.** An `expires_at` is usually a date and a `measured_at`
  often carries a time of day, so subtracting timestamps reads a 90-day envelope as 89.311 to
  89.814 days and would report a representation difference as a contradiction. Only the date
  part of each value is read, and the check says so in its docstring.
- **The note says what it could not judge.** A policy envelope has no `measured_at`, so its
  expiry is derived from whatever the engine chooses and this check cannot see it; the note
  names how many envelopes were left out and of which basis, so a count that excludes them
  is never silent.
- **The reference fixture declares the window its own envelopes carry**, so the document the
  gate is proved on is conformant under the rule the check reports.

## 1.4.7 — a document's dates are judged against its evidence, not against the runner's clock

- **c22_measurement_dates, new.** Every envelope with `basis: measured` must carry a
  `measured_at` equal to the `recorded_at` of the artefact its `sample_ref` names. The
  check reads the served document against the package's own evidence; it does not
  compare two documents the engine produced. An unresolvable ref, an artefact with no
  date, and a date that is not the artefact's are three findings, and the finding names
  the envelope. It is judged on the manifest and on the capability answer, because the
  app reads the answer.
- **c05 no longer reads the runner's clock.** The regeneration runs with the engine's own
  date reads frozen at the last day its own evidence records, so the same archive no
  longer gets opposite verdicts either side of midnight. A `measured_at` that differs
  only as two days differ is counted and named rather than failed, because c22 asserts
  that same leaf against the artefact it cites. A date on any other field still fails,
  `expires_at` included: no check derives an expiry, and a note is not a check.
- **The reference fixture no longer reads the wall clock.** Its measured envelopes take
  the date their own record carries, and its policy and derived envelopes take a fixed
  build day, so the fixture the gate is proved on is the same document every day.
- **R5, R18 and R19 now document the declared-absence exemption** that 1.4.6 added to
  the code and left out of the rules: a row that declares its cost absent is not judged
  for a cost, a tolerance or samples.

## 1.4.6 — a run that could not establish a fact must not read as a fact

- **c06 and c15: a declared absence is exempt.** An entry with `cost_state`
  `not_measured_here`, `usable` false and a note is not judged for cost, tolerance or
  samples, because those three judge a measurement and a declared absence is not one.
  Everything that identifies the entry is still judged.
- **The contradiction is a finding.** A row that declares itself unmeasured and carries a
  cost, a tolerance or a sample set is contradicting itself, and the finding names which.
  Absent is free; null needs a reason; a value needs a measurement.
- **A package that cannot be imported is not judged, not failed.** When the load fails with
  a missing module, the finding names the module and the verdict reads UNJUDGED: "this
  package could not be imported: No module named 'edge_tts'" instead of eight red checks
  and a traceback. A missing dependency is a fact about the machine, not about the bytes.
- **The verdict line says what it means.** The second number is not-applicable checks, not
  router checks; the router check is always one, and on the reference the two coincided so
  nobody noticed.
- **The c19d fixture no longer reads the clock.** The drifting timestamp is a counter:
  nt ticks at 15.6 ms and two calls could return the same stamp, so the case could pass for
  a reason that is not the defect.

## 1.4.5 — what the shipped set may not contain, said as findings

- **A declared `manifest.json` is a finding**, with the reason and what to do instead:
  the file the value is written into is excluded from the hash, so it is neither declared
  nor required to be covered. The convention is the other way: TTS declares 81 paths
  against 82 files in the archive and the declaration reproduces its build.
- **Bytecode and a VCS directory in a package are findings**: `__pycache__`, `*.pyc` and
  `.git` are never written by running a package, so their presence is a shipping defect
  nothing else catches. `.cache` stays exempt and the check says so, because tooling
  writes it during a run and c08 already fails a package that writes beside its code.
- **The probe no longer writes bytecode into the package it reads** (it sets
  PYTHONDONTWRITEBYTECODE for the import), so bytecode found there is the package's own
  and not the gate's footprint.

## 1.4.4 — a declared path may be in one answer only, and the gate's own record is path-free

- **c19: a declared path must exist in at least one of the two answers.** It need not
  exist in both. A subtree that only exists when there is no catalogue is present in the
  live=False answer and absent in the live=True one, and that absence is the difference
  the declaration claims, not a missing field. The check says so in a note when it finds
  one, so a reader sees why a path that is not in both was not called missing.
- **The gate's own record names no directory.** Every rendering replaces the package root
  with `<package>`, and the absolute paths are printed to the console instead of written
  into the record, so a package can re-run its own gate from another directory and get
  the same bytes. A record an instrument writes into a package is subject to the rule the
  package is held to: it may name only what is true wherever it will be read.

## 1.4.3 — `shipped_paths`: the set `build` is computed over, declared

The rule said "over the files the package ships" and never said which files those are,
so every consumer walked a directory and every walk was a different set. That is how
two implementations of the same rule came to disagree about a shipped engine.

- **`shipped_paths` is a required manifest field**: a list of paths relative to the
  package root, POSIX separators, sorted ascending, no duplicates, no leading `./`,
  no trailing `/`. A directory entry names the whole subtree under it; a file entry
  names that file.
- **`build` is computed over exactly that set and nothing else.** c21 checks the form,
  fails on a declared path that does not exist, and fails on a file in the package that
  no declared path covers. An uncovered file is a finding, not a note: a stray file
  that is visible and tolerated is the state where something is wrong and the run is
  green.
- **A 1.3 package is unaffected.** The field is required of a 1.4 package and dropped
  from the required list for a 1.3 one, and c21 does not run at all for 1.3.
- **The contract's test vector is a self-test case.** The gate's own implementation is
  checked against the document's vector on every run, because the gate and its own
  reference fixture had agreed with each other while both were wrong about the line
  terminator. Agreement between two implementations is evidence only when something
  outside both of them says which is right.

## 1.4.2 — the build line terminator, a test vector, and the set the build is over

Section 4 of the contract said "one line per file, sorted by POSIX path" and did not
say how a line ends. Two implementations of it were measured on the same shipped tree
and produced different values: one sorted the rendered lines, which sorts by digest,
and joined with a newline and stopped; the other ended every line with one. A field a
consumer is told to trust named two things depending on who computed it.

- **Every line ends with a single `\n`, including the last**, and the sha256 is over
  the UTF-8 bytes of that text. The sort key is the POSIX path, never the rendered
  line. Both the gate and the reference fixture now implement it that way.
- **A test vector in the contract.** Two files, `a.txt` holding `61 0a` and `b/c.txt`
  holding `62 0a`, give `build` = `<version>+3637ddbd6c31`. The gate's own
  implementation is checked against it in the self-test, so the document's example and
  the gate's arithmetic cannot drift apart.
- **c21 states the set it hashes.** A package may carry a `shipped` list; when it
  does, that list is what is hashed, and any file in the directory the list does not
  name is printed in the notes rather than silently counted. Without a declaration the
  check walks the package root and prints the basis and the exclusions it applied, so a
  reader can see what was counted instead of assuming it. A declared path that is not
  in the directory is a finding.

## 1.4.1 — the timestamp has no exemption

A defect in 1.4.0: the stability comparison skipped `generated_at`, and the answer
was never checked for the name, so an engine that put a call-time timestamp in its
capability answer passed both halves. That is the shape OCR had. The exemption is
gone: two capabilities(live=False) answers must be identical in full. The name is
refused in the answer as well as in the declaration, because a timestamp at second
resolution can be identical across two calls. `generated_at` stops being a required
capability field for a 1.4 package; a 1.3 package is judged exactly as 1.3.6 judged
it, where the field is still required. Two self-test cases, one for each property.

Two more rules the check now states instead of leaving to the engine:

- **`$.live` is excluded from the difference by name, out loud.** The contract
  forbids listing `live` in `live_volatile` and requires the flag to report whether
  live was permitted, so the one difference every honest engine has is the one
  difference the comparison cannot count. It is not a silent skip: when the path
  differs, c19 records the path and the reason in its notes.
- **An empty declaration is compared against both answers, flattened in full.**
  Never against the manifest. A manifest can be stable while the answer changes,
  which is how an empty declaration can be wrong twice without anyone noticing.

## 1.4.0 — contract 1.4: the four changes, and a gate that judges two versions

Contract 1.4 is CONTRACT-1.4.md. This cut carries it and judges 1.3 and 1.4 in one
build, so a package on either can be signed by the same gate.

- **c18 `name` is an identifier.** Grammar `^[a-z][a-z0-9]*(-[a-z0-9]+)*$`, 2 to 40
  characters, lowercase, not one of the reserved words, unique in the fleet. The app
  owns the words a person reads.
- **c19 `live_volatile`.** Required, may be empty. Stability first: two
  capabilities(live=False) calls must agree, with no field exempt, so a difference
  between them is named as non-determinism rather than as a live defect. Then the
  both-direction comparison under --allow-network, and the network-blocked leg: with
  the network blocked, live=True must fail with a named code or answer live=false.
  A timestamp is a finding in two places: in the declaration, because it varies with
  the clock and not with live, and in the answer, because two calls a second apart
  agree at second resolution and the comparison cannot see it. The time the catalogue
  was probed belongs in the engine's measurements, not in the capability answer, and
  `generated_at` is no longer a required capability field for a 1.4 package.
- **c20 free text.** Only the fields in `free_text.json` may carry free text; a
  string of three or more words outside them, whose tokens are not units or codes, is
  a finding. The list is closed and grows only with a contract change.
- **c21 `build`.** `<version>+<12 hex>` over the packed tree, recomputed by the gate.
  `version` stays the release label and is not identity.
- **Two versions in one cut.** SUPPORTED_CONTRACT_VERSIONS is ("1.3", "1.4"). A
  package declaring 1.3 is judged by the 1.3 checks and the four 1.4 checks are
  recorded not applicable; a package declaring 1.4 is judged by all of them.
- **The runtime may be behind the gate.** A layer implementing 1.3 is judged, not
  refused, because this gate carries the checks for it. A layer reading a version the
  gate has no checks for is still a gate error, and the message names the version.

## 1.3.6 — the gate says what it was told, who told it, and what it refused

1.3.5 could not consult the layer in the repository where it runs, and three of its
new rules could be turned off. Every item here closes one of those, and nothing was
loosened to make a case pass.

- **The layer is named with `--layer`** (or `CONFORMANCE_LAYER`), as a dotted module
  (`engine_link.link`) or the path of its package directory, with `--layer-root` /
  `CONFORMANCE_LAYER_ROOT` for a directory that has to go on `sys.path`. It is
  imported as a package, so the real layer's relative imports work. There is no
  implicit `link` import left: a module that happens to be called `link` is never
  consulted, and a run that names no layer and no set is a gate error saying so.
- **The implemented version is stated, never inferred from ordering.**
  `--contract-versions` naming more than one version without `--implemented-version`
  is a gate error; an implemented version outside the set is a gate error. The last
  element of a list is not a statement about the runtime.
- **The interface is two declarations.** The layer publishes
  `supported_contract_versions` and `implemented_contract_version`; the gate owns the
  comparison. `below_implemented_contract()` is no longer required or consulted, so
  what the changelog calls policy and what the code does now agree: any module the
  run names and that carries those two declarations is treated as the layer.
- **The run result's version is compared at the path it is actually read from**
  (`evidence[engine]["run"]["result"]`), so the comparison can fire; the finding names
  `run.contract_version`.
- **A runtime behind the gate is a gate error**, the mirror of the ahead case: the
  gate's checks describe a contract the runtime does not serve, so neither a pass nor
  a fail there is about the app.
- **Every report says what the run was judged against**: the set, the implemented
  version, and who said so, in both the text and the markdown report, on every run.
- **A single `.py` layer is refused by name**, because a layer with relative imports
  cannot be imported that way and pretending otherwise hides the failure.

The layer publishes two module attributes on the module the run names, and that is
the only surface the gate reads:

    supported_contract_versions: tuple[str, ...]
    implemented_contract_version: str

Uppercase constants in the layer's own `contract` module and properties on its
`EngineLink` are the layer's business; the gate neither reads them nor constructs an
`EngineLink` to ask, because constructing one prepares a state directory. When the
names are absent the refusal lists the ones it looked for and did not find, and what
the module does carry.

Nothing else about the layer is assumed.

## 1.3.5 — the three findings that made the gate green when it should not have been

Nothing here changes what a correct 1.3 engine must do. Every item closes a way the
gate could pass something it had not judged.

- **The below-implemented rule is wired.** 1.3.4 computed it and then built the check
  context with `below_implemented=False`, so the rule never ran outside its tests. It
  now compares each engine's version with the resolved implemented version, per
  engine, and the self-test has a case where an engine on 1.0 is judged against a set
  of 1.0 and 1.3 and must be refused with that reason named.
- **A module named `link` is not the layer.** Importability alone let a two-line
  `link.py` satisfy the "ask the layer" path and produce a green report claiming the
  layer had answered. The module must carry `supported_contract_versions`,
  `implemented_contract_version` and `below_implemented_contract()`; anything else is
  treated as no layer at all, and the report says so.
- **A runtime ahead of the gate is a gate error.** If the layer reads or implements a
  version newer than the newest one this gate implements, the gate refuses to judge:
  what it passes is not what the app will run.
- A run that judged no engine and recorded none absent is no longer a pass.
- `--contract-versions` that cannot be read is refused by name instead of falling
  through to the layer.
- The run result's own `contract_version` is compared with the manifest's.
- A flag run takes the last element of `--contract-versions` as the implemented
  version, stated in the help text, rather than inventing the maximum.
- The self-test now exercises the set and layer paths: no engine, an unreadable flag,
  a decoy `link` module, a runtime ahead of the gate, and an engine below the
  implemented contract.
- The `c16-output-directory` variant reports the directory as not verified, so it
  trips c16 on Windows as well as Linux instead of also tripping c09 there (a
  directory's size is 0 on Windows, which c09 reads as a zero-byte verified output).

## 1.3.4 — the contract set is asked for, not assumed

The gate no longer compares `contract_version` with its own constant. It resolves
the set of versions it judges against, in this order: `--contract-versions`, then
the integration layer (`link.supported_contract_versions` and
`link.implemented_contract_version`). There is no third source: with neither a flag
nor a layer the gate reports a gate error and exits 2, because a gate that resolved
its own set when nobody answered would be green on a machine where the layer was
never installed. The report names the source next to the set, and a flag run says
plainly that the layer was not consulted.

An engine's `contract_version` must be a member of that set, and must not be below
the version the layer implements. Nothing changes for an engine on 1.3.


## 1.3.3 — the tolerance floor and its cap

- **A zero-spread row may not publish a zero tolerance.** When the samples are
  identical, half the spread is zero, and a zero tolerance claims the cost is
  exact. Publish a tolerance greater than zero, and say why in `tolerance_rule`.
- **The tolerance is capped at ten times the larger of the spread and half the
  median.** Above that the samples are the problem, not the tolerance. Between
  half the spread and the cap, `tolerance_rule` is still required.

## 1.3.2 — the tolerance rule, and a report that is tested

- **`tolerance` may be larger than half the spread, with a rule.** At least half
  the spread always; above that, a `tolerance_rule` sentence in the manifest.


## 1.3.1 — two rules stated where they were only implied

Contract stays 1.3. Two engine-facing consequences of the review of 1.3.0:

- **A verified file output has bytes.** `size_bytes` must be greater than zero.
  A zero-byte output is a failed run, not a verified one: the digest of nothing is
  an honest digest of nothing, which is why it used to pass.
- **`tolerance` may be larger than half the spread, with a rule.** It must be at
  least half the spread of the row's samples; above that it needs a
  `tolerance_rule` sentence in the manifest. Identical samples have a zero spread,
  and a zero tolerance would claim the cost is exact.
- **A schema is honoured only where the contract puts the report.** In the run
  result, the report's own document may carry a `schema`; `{schema, decision}`
  exempts `decision`. Anywhere else — the manifest, the capability answer, another
  dict in the run result — a `schema` is a finding, because a document describing
  itself with an exemption it cannot use is describing itself wrongly.


## 1.3.0 — contract 1.3: verification you can check, and a floor under a cost

Fourteen findings from the independent review of 1.2.1 are closed in the gate,
and four of them change what an engine has to do.

- **`contract_version` is `"1.3"`.** Compared as two integers, against the version
  this gate enforces.
- **Verification is checkable.** A verified output's `readback` must carry a
  sha256 digest and a byte count of the bytes the engine read back; the gate
  recomputes both from the file on disk. `verified: true` also requires
  `outputs[].checks`, the checks that passed, enumerated. The manifest carries a
  required `verification_rule` sentence and a required, non-empty
  `does_not_establish` list: what the flag establishes, and what it does not.
  `verified` stays one name across the fleet; its strength varies by operation,
  and the obligation to enumerate it does not.
- **`min_samples` has a floor of 3.** An engine may declare more; it may not
  declare 1 and thereby exempt its own single-sample costs.
- **Every operation is priced or explained.** A cost row for every operation the
  manifest declares, or a `not_applicable`/`scope_excluded` entry naming it.
  Publishing no costs at all is a finding, not a skip.
- **A schema exempts only the document it names**, never the container that
  carries the key: `{schema, decision}` exempts `decision`; a schema at the root
  of a manifest or capability document is a finding and the walks continue.
- **`primary` is a JSON boolean.** `null` is a type violation with its own code,
  not "unmarked", and one defect produces one finding.
- **One file, one slot.** A path claimed by two kinds is one file handed to two
  renderers, and fails.
- **`alternate_of`**, optional on a non-primary, names the path of its slot's
  primary and must name an output the same run carries.


## 1.2.2 — a relative output path is joined onto the outputs directory

The contract stays 1.2. The gate now resolves an output path the way the
integration layer does, and one consequence is engine-facing: **a relative path
is joined onto the job's `outputs_dir` before it is resolved**, so `out.txt` is
inside the directory and accepted, and `../escaped.txt` is not and is refused
with the layer's `output_outside_workspace`. Before this build the gate resolved a
relative path against its own working directory and refused every relative path;
the layer joined it and accepted the ones that stay inside, so the two disagreed
on exactly that case. The runtime is what runs on a user's machine, so the gate
follows it.

Nothing else changes for an engine. The rest of this entry list is the 1.2.0
change, which is still what an engine has to do.


## 1.2.1 — an alternate is a second format, not a second copy

The contract stays 1.2: the slot rule already said an alternate is a second
format of the same file, and this build states the consequence it always had.

**No two alternates in one slot may share a format.** Primary `wav`, alternate
`mp3`, alternate `mp3` again is the original defect wearing a primary: the app
still has two files it cannot choose between. If you ship more than one
alternate, each one is a different format — `wav` primary with `mp3` and `flac`
alternates is fine and is a self-test case, because the rule is not a rule
against convenience.

Nothing else changes for an engine in 1.2.1. The rest of this entry list is the
1.2.0 change, which is still what an engine has to do.


## 1.2.0 — contract v1.2: an output slot, and which file in it to read

The contract moved to 1.2 because `outputs[]` was ambiguous. An engine may ship
the same audio or the same report in more than one format, and that is a
convenience worth keeping; what it may not do is leave an app to guess which file
to read. So a slot is the pair `(kind, language)`, exactly one file in a slot is
marked primary, and any other file there is an alternate format of it.

What an engine has to change:

- **`contract_version` is `"1.2"`.** Still compared as two integers, still
  compared against the version this gate enforces. An engine still declaring
  `"1.1"` — the contract it is coming from — fails c02 by name, and so does one
  still on `"1.0"`.
- **Every output carries `primary`.** A boolean. Exactly one output per
  `(kind, language)` slot is `true`; a slot with none, or with two, fails c16.
- **A second file in a slot is an alternate format.** `primary: false`, and its
  `format` must differ from the primary's. `dub_en.wav` primary plus
  `dub_en.mp3` alternate is exactly what the rule is for; two files that both
  claim to be the slot's audio are not.
- **Every output's kind is one the operation declares** in its `produces`, and it
  is one of the contract's file kinds: text, structured, audio, video,
  subtitles, image.
- **Every output's path is a regular file inside the job's `outputs_dir`**, after
  `realpath` and a case fold, and `size_bytes` is its real size. This is the
  integration layer's own rule in the layer's own order: a file the gate accepts
  and the layer rejects was the disagreement the gate exists to prevent.

### `report` is not a file kind

A file output declared `kind: "report"` is off-contract however the manifest
declares it. `report` is not a file kind, so the app has no renderer for it; the
decision document belongs in the run result's `report`, and the file, if there is
one, is `text` or `structured`. c17 asserts this on its own, because it is not a
slot question: it is an app being handed a file it cannot render.

TTS was off-contract twice on the same run: once for two files in one slot
(`report_en.md` and `report_en.json`, both `kind: report`, nothing marking which
the app should read), and once for calling a file a report at all. The second one
is the one that would have reached a user, because an app rendering a report kind
gets a file it cannot render. Both are now named failures: c16 for the slot, c17
for the kind.

The two pass cases that keep the rule honest: `text` and `structured` from the
same content, and audio in two languages. And `primary_and_alternate`, the case
the rule must not be a rule against: one file primary, a second format beside it.


## 1.1.0 — contract v1.1: one input shape, and a measured cost has to be measured

The contract moved to 1.1 and the gate moved with it. Nothing else in the
contract changed, and no existing check was loosened: every check that could
fail before can still fail, and each one still has a broken variant in the
archive that proves it.

**`contract_version` is `"1.1"`.** It is still compared as two integers, and it
is still compared against the version this gate enforces. An engine that still
declares `"1.0"` fails c02 by name. The version moved because two things an
engine declares changed shape and meaning: a job's inputs, and what a cost
envelope is allowed to claim.

**A job's `inputs` is a list of `{kind, path}`, and nothing else.** The harness
used to build a mapping for subtitle jobs (`{"subtitles": path}`) and a list for
everything else; the contract now declares one shape, so the gate sends one
shape. What an engine has to do:

- read `inputs` as a list of `{kind, path}` objects;
- refuse a mapping **by name** — a failed result whose `errors` name `inputs`,
  or an exception whose message does, saying inputs must be a list of
  `{kind, path}`. Do not guess which entry the caller meant. An engine that
  quietly accepts both shapes is how a harness and an engine drift apart without
  either of them noticing.

c14 asserts both halves: the shape the harness built, and the engine's refusal.

**A cost envelope that says `basis: "measured"` needs its samples.** An engine
declares `min_samples`; a measured cost envelope must have at least that many
samples behind it. A row carrying a single observation, a median of one and a
spread of zero passes the arithmetic in c06 — the median of one really is that
number — and fails c15 by name, with the field and both counts. A cost the
engine has not measured is fine, as long as the envelope does not claim it was:
`basis` other than `measured` (a policy number, a derived one, a row not yet
measured) is not asked for samples, because the defect is claiming measurement,
not lacking it.

**c11's cross-engine note is recorded as not applicable, with its reason.** The
three engines' surfaces are disjoint by design — dub takes text and produces
audio, transform takes media and produces a decision document, read takes image,
pdf and video and produces text — so no request can reach two of them. The note
now says that, with each engine's declared surface, instead of leaving it as an
open item. The check stays in place for the day an engine gains an overlapping
operation, input kind and format.


## 1.0.8 — `costs[].encodings` is now `costs[].codecs`

One name meant two things: `accepts[].encodings` is the character encodings a
text input may arrive in (a list of strings), and `costs[].encodings` was
whatever each engine thought it meant — a list of output encodings in one, a
per-stream codec object in the other. A field name that carries two meanings
across engines is a contract defect and gets renamed, never tolerated.

What to change in an engine:

- a cost row's `encodings` field is now `codecs`;
- `codecs` is an object of `video`, `audio` and `subtitle` to a codec name or
  null, describing the streams that row's conversion involves;
- where it does not apply, it is `null` with an entry in `not_applicable`
  (`{"field": "costs[0].codecs", "reason": "..."}`);
- a row still carrying `encodings` fails c02 by name, so nothing passes by
  keeping the old field.

`accepts[].encodings` is unchanged: a list of character-encoding names, or null
with a reason for an engine that reads no text.

## 1.0.7 — `accepts[].encodings` and `accepts[].codecs` are typed

`accepts[].encodings` is a list of character encodings. `accepts[].codecs` is an
object of `video`, `audio` and `subtitle` to a codec name or null. Neither is
inferred from the other, and one is not accepted in place of the other.

## 1.0.5 — the archive carries no bytecode

A stale `__pycache__` inside a tarball made an unpacked copy print an older
version than the source it shipped, so a report's header could not be trusted as
evidence of which build ran. `python -m conformance package` now excludes
bytecode, refuses an archive that carries any, and unpacks the result into a
clean directory to compare the printed header with the version it shipped.
Reports from the 1.0.3 and 1.0.4 tarballs carry a header that cannot be trusted.
