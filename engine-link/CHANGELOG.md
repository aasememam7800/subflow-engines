# What changed, cut by cut

One entry per version: what moved and why. A version whose numbers moved without
an engine change says so in those words, because a jump in the test count reads
as a fix otherwise.

## 1.3.31 — the layer implements contract 1.5, and names the provider itself

- **Contract 1.5.** An engine that sends the job's own content to a service names that
  provider on every job and affirms consent for the run. The layer is the app's side of
  that rule, so it does the same: it reads the provider a package's manifest marks
  `"network": true`, names it at construction, and affirms consent on every capability
  call whose signature takes it.
- **Why the layer had to move.** With the refusals in place an engine refuses an
  unconsented catalogue request by name, and the layer read that refusal as "the engine
  cannot tell live from a snapshot" and answered from the stored catalogue. The dub test
  then skipped instead of exercising the engine, which is a green that says nothing. It
  now names the provider and affirms, so the run is the run the app makes.
- **The dub job names its provider.** `runner.jobs_for` and `run_jobs` carry the
  provider and the consent, so a dub in the layer's own five-job run is an affirmed one.

## 1.3.30

The real-engine fixture now fails, rather than skipping, when engines are configured and the
packages are refused on contract version: a suite that skips its own subject reads as green
on every summary anyone will look at, and the runner's vendored copy of 1.3.17 proved it -
ten of its thirteen skips were version skips, and the rows it appeared to have were rows
that never ran.

`plan_sentence` gains a clause when the job's cost row is not current: "How long it takes is
not measured on this machine", then the engine's own note verbatim and attributed. Each
format choice carries its own row's note. `match_cost` no longer collapses several unusable
rows into the first. `_choose_format` requires a number as well as `usable` before a row can
be the cheapest, because `or 0` would sort a missing number as the fastest option.

Two Windows-fragile fixtures now write bytes rather than text, and the state-root test reads
the error's own fields rather than a substring of its rendered message.

## 1.3.29

The handover answers the question that would otherwise be discovered at integration: the
app runs Python 3.11 (64-bit) and carries its own frozen interpreter, so the layer's 3.10
floor is met with no system Python needed; the app already calls
`multiprocessing.freeze_support()`, which the layer's spawned worker requires; and the
engines' own dependencies are not collected by PyInstaller because engines are imported at
run time, so the bundle needs `Pillow`, `pypdfium2`, `edge-tts` and the `tesseract` binary
and a reconciled `numpy` pin. Documentation only.

## 1.3.28

`HANDOVER.md`: the one page a person needs to pick this up without the conversation that
produced it - what the layer is, the three engine rows with the archives and builds they
were verified at, the three steps a caller takes, what the app-side integration needs that
is not in this tar, and the four things this cut does not claim. No code changed: the
trees of 1.3.27 and 1.3.28 differ only in documentation.

## 1.3.27

The real-engine suite now asks the question the earlier checks could not: an identity
function that walks the directory is indistinguishable from one that reads the
declaration on a clean tree. `test_an_engines_identity_reads_the_declaration_and_not_the_directory`
copies each loaded package, adds one undeclared file, and requires the engine's own
identity to be unmoved.

Result against the signed packages today: OCR passes, formats passes, **TTS r23 fails**
(`0.4.0+a50569a74d06` becomes `0.4.0+e246fb4ae81d`) because `tts_engine/contract.py::shipped_paths`
walks the tree. The failure stays in the suite until r24 lands. The layer is unchanged
for it: the fix belongs in the package, not in a compensating exclusion here.

Running the whole real-engine suite for the first time in a while also turned up a
stale literal: the manifest test asserted OCR's contract version was `"1.3"`, which it
had been when the line was written and is not now (the package declares `1.4`). It went
unnoticed because that suite only runs when engines are configured. The test now reads
the declared version out of the package and holds the layer to it, for every package.

The layer's own fingerprint had the same door: it skipped `*.pyc` and `*.pyo` by
extension while its comment said everything but import byproducts and version control
is engine content. A `.pyc` outside `__pycache__` is a file the package ships and an
engine can load, so the fingerprint could call a tree unchanged after the file that can
run had changed. It now skips the directory component `__pycache__` and nothing by
suffix, which matches the three engines' new build functions and this suite's own
helpers. Test added, mutation-checked.

1.3.26 remains the archive under review; this cut adds the check only.

## 1.3.26

- **The bytecode exclusion is about a directory, not a suffix.** 1.3.25 skipped
  every `.pyc` at any depth, which would record a build covering less than what
  ships for a package that legitimately carries a compiled module - the same defect
  as OCR's first build id, one file at a time. The exclusion is now a path
  component: `__pycache__` or `.git` anywhere in the relative path. A `.pyc` outside
  them is a shipped file and is covered.
- **A symlinked directory is a finding, not an invisibility.** `os.walk` does not
  follow it, so its contents were silently outside the coverage check. It is now
  reported with its target, because a package whose contents depend on where it was
  built is exactly what this check exists to notice.
- **Both exclusions have tests and mutation entries**, four cases: the root manifest
  is excluded, a subdirectory manifest is covered, a `.pyc` inside `__pycache__` is
  excluded, a `.pyc` outside it is a defect. The two mutation entries turn the
  directory rule back into a suffix rule and the root-manifest rule off, and both go
  red - the table had only one entry that removed the whole coverage check, so a
  change to either exclusion could not have turned anything.
- **The three-number table still agrees after both changes**: TTS
  `0.4.0+a50569a74d06`, OCR `1.0.0+730939f68b87`, formats `1.3.2+19199ccb8231`, and
  the coverage checks are silent on all three.

## 1.3.25

- **A build identity changed the first time the package was imported, and the
  directory entry is why.** OCR declares `ocr_engine` as a path; expanding it
  covered the whole subtree, so the `__pycache__` that Python writes on import
  entered the set and the recompute moved from `1.0.0+730939f68b87` to
  `1.0.0+7ef13601ab09`. TTS could not have shown it, because it declares files and
  no directories. A directory entry now covers its subtree **minus what the build
  excludes** - `__pycache__`, `*.pyc`, `.git`, `manifest.json` - and the identity is
  the same before and after an import: measured on a fresh extraction, 17 bytecode
  files written between the two readings, both `1.0.0+730939f68b87`.
- **The three-number table is complete and agrees across the fleet.** TTS
  `0.4.0+a50569a74d06` over 82 files, OCR `1.0.0+730939f68b87` over 59 files from 12
  declared paths, formats `1.3.2+19199ccb8231` over 40 files from 17 declared paths
  including six directories. The engine's declared value, the coordinator's
  independent recompute and the layer's recompute agree in all three, and both
  coverage checks are silent on all three.
- **The layer has no machine-path check and does not read the two facts formats
  flagged.** `recorded_at` in the data records and the ffmpeg `--prefix` in
  `build.configuration` are read by nothing in this package: the layer carries the
  manifest as it came and judges outputs, not provenance. The exemption question
  belongs to the gate's check, and the layer has no opinion to reconcile.

## 1.3.24

- **The build identity is proven on a signed 1.4 package, and the three numbers
  agree.** TTS r23, sha256 `402816ff…481fd6`, 83 files, declares
  `build 0.4.0+a50569a74d06` over 82 `shipped_paths` resolving to 82 files. The
  engine's declared value, the coordinator's independent recompute and this layer's
  recompute over the declared set are all `0.4.0+a50569a74d06`. The field a consumer
  is supposed to trust now names one value whoever computes it, on real bytes.
- **The coverage check fired twice on that package and both were the check's fault,
  not the package's.** First `manifest.json`: it is the document that declares the
  set and the build is written into it, so it cannot cover itself - the contract
  excludes it from the build for exactly that reason, and counting it would call
  every correct 1.4 package defective. Second `__pycache__` and `*.pyc`: bytecode
  the checker's own import wrote into the package while testing it. The coverage
  check now excludes what the build excludes - `manifest.json`, `__pycache__`,
  `*.pyc`, `.git` - and both directions are silent on the package.
- **The declared-path-that-does-not-exist check was silent throughout**, which is
  the answer that check should give for a package that ships what it declares.

## 1.3.23

- **The harness's self-test could not fail, and it is replaced.** Every assertion in
  it was a property of "a file that does not compile does not execute": such a file
  cannot print a summary or return zero, so the test could not fail - which is the
  defect the cut existed to answer, sitting inside the test that was meant to answer
  it. The replacement runs the harness on a copy whose table **parses, runs and does
  nothing**: an empty table, and a table whose selector names no test. Both must exit
  non-zero, neither may print a line that reads as clean, and only the retargeted
  selector may be reported missing. The `SyntaxError` case is kept, because it is a
  real case; it is just not the one that protects the property.
- **The collection pass was inverted.** One combined `--collect-only` call stops at
  the first bad selector, so every other selector is absent from the output and the
  check reported sixty-one wrong ones. It now checks one selector at a time, which
  costs about three seconds and cannot invert.
- **An empty table prints no summary line at all.** It exited non-zero before, and
  still printed `entries: 0, caught: 0, survived: 0`, which reads as a clean run to
  anything that greps stdout instead of reading the exit code.
- **The 1.3.22 sentences are true now rather than narrower.** "A table that is empty,
  truncated or never ran cannot print a clean line" holds because the empty case
  prints nothing; "a selector whose test was renamed fails loudly" holds because it
  names the renamed one.

## 1.3.22

- **The mutation harness is the instrument it claimed to be.** The 1.3.21 entry
  said "the table has to parse before it runs, and parsing is the first thing it
  does", and there was no parse anywhere in the file: the sentence described a fix
  that did not exist, which is the same as a test that asserts a property it does
  not check. Now: a collection pass runs first in one call, so a selector whose test
  was renamed fails loudly instead of counting as a caught mutation that was never
  applied; every run prints `entries: N, caught: N, survived: N`; and the exit code
  is non-zero unless the number of results equals the number of entries and the
  table is not empty. A table that is empty, truncated or never ran cannot print a
  clean line.
  **Correction, 1.3.23:** three of the claims in this entry were not true of this cut.
  The collection pass ran in one combined call and inverted; an empty table still
  printed a summary line; and the self-test asserted a property that could not
  fail. 1.3.23 is the cut that made them true, and a reader who stops at this one is
  told so here rather than in the entry for the cut after it.
- **And a self-test for the case that proved it.** A copy of the harness carrying a
  deliberate `SyntaxError` must exit non-zero, print no summary line, and the
  message must name the file. That is asserted in the suite, because three
  instruments today reported success for failing to run - a workflow step that
  exited 0 for having nothing to do, a test that lost its body, and this table - and
  none of them had one.
- **The layer reads `shipped_paths`.** It is in the manifest record, the manifest
  file and the engine's own answer must agree on it, and a package that declares a
  `build` with no `shipped_paths` gets a note saying the build cannot be recomputed
  by anyone - a number the package asserts rather than one a consumer can check. Not
  a refusal, because absent is the interim rule and refusing would break every
  package in circulation; and not a load-time recompute, because the gate judges an
  identity and every start should not pay to hash a whole package. The shape rules
  (sorted, unique, POSIX, no `./`, no trailing `/`) are recorded as a finding rather
  than enforced, for the same reason.

## 1.3.21

- **The shipped set is a declared field: `shipped_paths`.** A consumer cannot
  recompute `build` over "the files the package ships" unless the package says which
  files those are, and every walk is a different set - which is how the layer and
  OCR disagreed in the first place. The recompute reads the declaration, expands a
  directory entry to the subtree under it, and hashes exactly that.
- **Both machine checks are made, not just the first.** A declared path that does
  not exist is a defect, and a file present in the package that no declared path
  covers is a defect - the second is the case that started this, because an identity
  that does not cover what ships is a number nobody can check. The shape rules are
  checked too: sorted ascending, no duplicates, POSIX separators, no leading `./`,
  no trailing `/`.
- **A check that reports success for failing to run, named as its own defect.** The
  first pass at the new mutation entries left a `SyntaxError` in
  `tools/mutation_check.py`, and the check reported "survived: 0" from a file that
  could not be parsed. That is the same class as a workflow step that exits 0 for
  having nothing to do and a test that lost its body: three instruments today, one
  failure mode, and each of them reported success. **Correction, 1.3.23:** this
  entry described a parse gate that did not exist in the code; 1.3.22 built the
  counting and 1.3.23 built the rest, so the sentence above is true only from
  1.3.23 onwards.

## 1.3.20

- **The build recompute reads the declared shipped set, not a directory walk.** A
  walk over an installed directory picks up whatever else is there, and then the
  value the packer computed and the value a checker computes can never be
  guaranteed to agree - which is how OCR's first build id came out unreproducible.
  `build_from_a_shipped_set(directory, shipped)` takes the declaration;
  `declared_shipped_set(document)` reads it, and a package that declares a build and
  no shipped set fails the test with that sentence rather than passing quietly.
- **The algorithm is pinned by a vector**, because two implementations disagreed on
  one package: one sorted the rendered `<sha256>  <path>` lines, which sorts by
  digest, and joined without a trailing newline. The vector is `a.txt` holding
  `61 0a` and `b/c.txt` holding `62 0a`, sorted by path, every line ending in a
  newline, giving `3637ddbd6c31`. The two file digests are asserted with it, so an
  implementation that differs in the bytes, the sort or the newlines fails here.
- **`cache_key` returns `None` for a malformed build**, not just an absent one. The
  docstring says "build, or nothing" and a value the layer has already called a
  finding is not an identity. Nothing reads it yet, which is why it is right now.
- **The duplicate-id refusal names the two directories, not the identifier.** That
  detail is rendered in a sentence the app shows, and it was the one place
  "diagnostics only" did not hold; the id stays in the error's fields. The marker
  test now covers `failure_sentences`, which it did not before.
- **Five mutation entries the reviewer had been applying by hand**: the quote
  choice, the control-character escaping, the clock rule, the identifier grammar,
  and a malformed build as an identity. All five are red under their mutations.

## 1.3.19

- **Contract 1.4, the layer's half.** `IMPLEMENTED_CONTRACT_VERSION` is `1.4` and
  the supported set is `("1.4", "1.3")`, newest first, because the three engines are
  signed against 1.3 and are in circulation while they move.
- **A contract version the layer does not know is loaded, named and left
  unassessed.** Three answers, and the third did not exist before: read; read and
  older (a note plus `below_implemented_contract`, never a pass); and not read and
  not assumed - loaded, `contract_unknown` true, `conformance: None` on every run
  so nothing reads as conforming, and a note saying the rules were not assessed. A
  value that is not a version at all is still refused.
- **`name` is an identifier, and the layer never refuses a package over it.** A
  value that is not an identifier (every engine in circulation ships a display
  name) is carried as an opaque key with a note; a value that is not a string is
  recorded as absent rather than coerced. Two packages sharing a name are refused,
  because a name is the app's label key and a collision would show one word for
  two engines.
- **`build` is read, and a version never stands in for it.** Present and well formed
  (`<version>+12 hex`), it is carried and `cache_key` returns it; absent or
  malformed, `cache_key` returns `None` rather than the release label, because TTS
  shipped two different packages as 0.4.0. The layer's manifest test carries the
  check the document asks for: a 1.4 package must carry one, and it must be
  recomputable from the files the package ships - over the shipped set, not over a
  working tree, since a tree carrying more than its archive has no reproducible
  identity.
- **`live_volatile`: absent is not empty.** Absent is `None` and the note says the
  app must treat it as unknown; an empty list is `()` and is the engine's claim that
  live changes nothing. A path that names a clock (`generated_at`, `measured_at`)
  gets its own note, because a timestamp differs between any two calls whether or
  not live is permitted, so declaring one satisfies "every declared path differs"
  on its own.
- **A path in a sentence: one rule, four cases.** The quote character is the one
  the path does not contain, preferring single, with inner single quotes doubled
  when it contains both; control characters are escaped; backslashes are never
  touched; nothing is truncated. The sweep found three sites it had missed,
  including the load-failure sentence that showed the path bare in one slot and
  quoted in the detail beside it.
- **The free-text list, version 1.1, ships with the package** as
  `contract-free-text.json` (16 fields, sha256 `9ade02b8699c...e868bc`), the version
  and hash the contract cites. The layer does not scan for prose - that is the
  gate's check - and it travels here so the app, the gate and the contract read one
  artefact rather than three copies.
- **Two corrections to 1.3.18's record, both counted from the artefact this time.**
  The mutation table at 1.3.18 was 47 entries, not the 48 reported; and only
  `CHANGELOG.md` changed in that doc fix, not "the two docs".

## 1.3.18

- **Two tests asserted nine bytes from a fixture that holds ten on Windows.** With
  the read fixed, the settling-file test and the digest-recheck test both failed on
  a bytes comparison, not on what they exist to prove: they wrote "one line" with a
  newline in text mode, which Windows stores as ten bytes, and then asserted the
  nine characters that went in. Both now assert `path.read_bytes()`, so the claim
  is that the second attempt returned the file the platform actually wrote, which
  is the assertion that was meant, and it holds on both platforms without being
  weakened to a length check.
- **A path in a sentence is shown, not repr'd.** A Windows refusal read
  `refusing to keep state at 'C:\\Users\\...'`, every separator doubled, to a
  person who had just typed that path. `errors.shown_path` quotes without escaping
  and the sweep replaced every path that a sentence shows: 33 sites across
  `link.py`, `loader.py`, `router.py`, `run.py` and `state.py`. The `fields` of an
  error still carry the raw path, so nothing that reads a field is affected; this
  is a change to the words a person reads. One test that compared against `repr`
  now compares against the same shower the layer uses.
- **No verdict changed.** The classifier, the retry, the codes and the digests are
  as 1.3.17 left them; this cut fixes what two tests asserted and what the layer
  says out loud.

## 1.3.17

- **A Windows read was in text mode, so every text output read short.** The
  descriptor in `_read_once` was opened with `os.O_RDONLY` and no `os.O_BINARY`.
  On Windows that is a text-mode descriptor, which translates CRLF to LF on input
  and reads 0x1A as end of file, so a read returned fewer bytes than the file
  holds. The size check then fired on every attempt and the re-read never settled:
  a file with Windows line endings could not be read at all, and every subtitle,
  text or JSON output produced on Windows would have failed the job. The numbers
  that identified it were 10 bytes at the name and 9 read, from a nine-character
  string that Windows had written as ten bytes. It was reproduced on Linux by
  simulating the translation, which produced all four failing tests verbatim, so
  the fix is testable without Windows - and the Windows run is still the control,
  because POSIX has no text mode and the new test passes there either way.
- **Every descriptor open in the package swept, not just the two that were
  wrong.** `os.open` appears exactly twice: `engine_link/run.py` (the output read)
  and `tools/stat_probe.py` (the identity probe), and both now pass the binary
  flag. The probe never reads bytes, so text mode never changed its numbers; it is
  fixed so the call has one shape wherever it is copied from. The builtin `open`
  calls were read one by one: every read of bytes that are hashed or compared is
  already `"rb"` (`_hash_name`, the loader's fingerprints, the state tree digest,
  the packer), and the ones in text mode read a document the layer parses as text
  (`"r"` with an explicit encoding), which is what text mode is for.
- **The verdict is the most specific condition that held.** Identity first, then
  size, then digest. A rename that also changes the size is an identity change,
  and reporting the size sent the next reader looking for a write that ran long
  instead of a name that moved. The conditions that also held are named in the
  detail, so the order costs the record nothing. When the platform reports no file
  index and the size already disagrees, the detail says the name was not hashed
  again rather than implying the digest was compared.
- **Three tests, and what each one is worth.** A file carrying CRLF and 0x1A must
  read back byte for byte with its true sha256; on POSIX that passes either way
  and the test says so in its own text, because the control is the Windows run. A
  Windows-only test asserts the descriptor carries `O_BINARY`. A rename that
  changes identity and size together must report `identity_changed` and still name
  the size, with a mutation that lets the size own the verdict to prove it.
- **No translated digest was ever recorded, and the record does not carry the
  worry.** `Output.layer_digest` is set only after a read succeeds, and on Windows
  a text output failed the size check before any digest existed; it lives in the
  returned object and in the runner's diagnostic JSON, and nothing in the package
  reads a recorded digest back to verify anything. The layer's own fingerprints
  and the state tree digest were already binary and never affected.
- **`CONTRACT.md` corrected in one place that said the opposite of the code**: it
  called a name that cannot be read again a replacement, when the code reports
  `output_name_unreadable` and says in as many words that it is not one.

## 1.3.16

- **Two sentences corrected, and it is a version because the sentence was false.**
  1.3.15's entry said a name that cannot be read is not retried; the tuple retries
  it, and the code is right. A package whose own change log misdescribes its
  behaviour is the defect this whole day has been about, so the correction gets a
  number rather than a quiet edit. What is taken again is the four change states
  and `name_unreadable`, because a name that cannot be opened is very often a
  sharing violation on Windows and a moment is exactly what a second look is for;
  what is not taken again is a name that is not there, a file that is not a
  regular file, and a read that failed with an error, because those are facts
  about the file rather than moments in its life. `CONTRACT.md` says the same, in
  the same words.
- No behaviour changed: every file under `engine_link/` is byte-identical to
  1.3.15 except `__init__.py`, which differs only in its `__version__` line.

## 1.3.15

- **A real TTS output failed on Windows because the engine wrote it the right
  way.** `dub_en.wav` came back `output_replaced_while_reading` on a real job
  against a real engine. The engine publishes by renaming a finished file into
  place, and on Windows that rename gives the name a new file identity, so a read
  that straddles it sees the file change. The layer now takes the read again,
  bounded (`READ_ATTEMPTS` = 3, 50 ms apart), and `Output.read_attempts` records
  how many reads it took, so a re-read is visible rather than silent. A file that
  will not settle is `output_never_settled`, naming the condition seen last. The
  retry cannot hide a replacement: it is bounded, counted, and a file that keeps
  changing fails the job.
  **What is retried, and why:** the four change states and `name_unreadable` - a
  name that cannot be opened is very often a sharing violation on Windows, which
  is exactly the moment worth looking again. What is not retried is a name that is
  not there, a file that is not a regular file, and a read that failed with an
  error: those are facts about the file, not moments in its life.
- **Four conditions, four codes.** One code and one sentence covered a stat that
  failed, a size that moved, a name that pointed elsewhere, and a digest that
  disagreed - which is why four measurements on a settled file could not say
  which had happened. They are now `output_name_unchecked`,
  `output_size_changed`, `output_identity_changed` and `output_digest_changed`,
  each with its own detail: the errno for the first, both sizes for the second,
  both file identities for the third, both digests for the fourth.
- **An engine's `verified` claim is no longer manufactured by the layer.** The
  claim was read as `bool(value)`, so an engine sending `"false"` - or any text -
  was recorded as having claimed it verified the file. That is the one fact the
  whole verification exists to establish, invented by the reader. A claim that is
  not a JSON boolean is now not taken, and the output carries
  `output_verified_not_boolean`.
- **The same rule wherever a declared boolean is read**, because the defect was
  never specific to `verified`: a capability's `available` that arrives as text is
  unavailable with the reason, and `streaming`/`translates` that arrive as text
  are not declared. `bool("false")` is `True`, so a boolean field in text inverts
  under coercion and the reader would believe the opposite of the document.
- **Three rules in CONTRACT now cover every field**: coerce silently where the
  coercion is faithful (a numeric string is twelve), refuse and record where it is
  not, and apply the declared default with a note where the field is absent, since
  silence there would read as an assertion.
- **`tools/pack.py --repository URL`** records the URL an operator asserts the
  commit lives at, with a field saying it was supplied at pack time rather than
  read from the checkout, so a supplied claim is never mistaken for a discovered
  fact.
- **Every failure is printed in one line**, before and after the traceback, so a
  truncated CI log still carries the assertion message instead of forcing the
  diagnosis to be inferred.
- **`CHANGELOG.md`** itself, written back to 1.3.11.

## 1.3.14

- **A state root inside the layer's own package is refused** (`state_inside_package`),
  naming the state root and the package directory, before anything is created.
  Writing beside the layer's own code is the same mistake as writing beside an
  engine's, with a smaller blast radius, and it happened: a run whose state root
  pointed inside this package left a directory of engine state in a signed
  checkout, where a commit picked it up.
- **The packer refuses a tree that contains engine state**, meaning a directory
  holding `capability.json`, `audit.json` and `measurements.json` together, and
  names each directory it found. Two of the three is not a refusal: a package may
  ship a capability document of its own.
- Four tests added and no engine behaviour changed, so the real-engine count went
  from 207 to 211 for that reason alone.

## 1.3.13

- **`kind` is a free, non-empty string.** It names the engine's family for a
  person reading the manifest, it is not an enum, and no routing decision reads
  it. A present value that is empty, whitespace or not a string is refused; an
  absent one is a note and the field is empty rather than the invented word
  "unknown".
- **The shipped manifest is compared in two parts.** Contract fields are the same
  on every machine by construction, so a difference is a named disagreement
  (`EngineInfo.manifest_disagreements`). Format lists are a snapshot of the
  toolchain the file was built against, so a difference is expected, recorded in
  `EngineInfo.manifest_snapshot_differences`, and not noted. The runtime answer
  always wins.
- **The real-engine tests read their expectations from the package** they are
  testing instead of asserting literals, which were snapshots of one machine
  pretending to be a contract.
- **`tools/pack.py`** writes `PROVENANCE.json` and `INVENTORY.sha256` inside the
  archive, generated at pack time, and refuses a dirty tree, an archive name that
  disagrees with the declared version, a contract version that disagrees with
  `CONTRACT.md`, and a delivery pack from a checkout with no origin.
- First measurement against the engines as they are (6a4ea4f): five of five jobs
  ok and 207 passed, 0 skipped. The two engine conclusions that turned out to be
  wrong rather than stale were both about formats-engine's pre-r20 `produces`.

## 1.3.12

- **A name that cannot be read again has its own state and code**
  (`output_name_unreadable`), instead of being reported as a replacement that was
  detected. "I could not finish the check" and "the file changed" are different
  answers and now have different codes.
- **The thread lock got a proof on the platform we can test**: the file lock is
  made a no-op and two threads still do not overlap, so the guarantee does not
  rest on the operating system's lock happening to cover it.
- **The lock record names the mechanism that ran** - `msvcrt.locking`, `flock` or
  `none` - because a green run on a platform whose branch never executed is not a
  proof of that branch.
- The mutation table's count in the 1.3.11 note was corrected: 33 entries, not 34.

## 1.3.11

- **The file-identity re-check stopped conflating two questions.** Where the
  platform reports no file index for the name, the layer called files nobody had
  touched "replaced"; now an index compared on both sides is `identity`, and
  where there is none the name is read a second time and hashed, which is
  `digest`. `Output.name_check` says which one ran, and `CONTRACT.md` states what
  the second read covers.
- **A failed output is no longer also a conformance finding.** A file the layer
  had just failed was reported as a slot with no primary, turning one read
  failure into two findings in the wrong vocabulary.
- **A missing result document is reported even when an output failed**, instead
  of the failure hiding it behind a status that had already moved.
- **The state lock takes a lock per state root inside the process as well**, so
  two threads contend on every platform and neither can write into the other's
  state whatever the operating system's lock does.
- **`RunOutcome.lock_mechanism`** records the mechanisms that actually held the
  state for the job.
- **`engine_link.link` carries `supported_contract_versions` and
  `implemented_contract_version` at module level.** That is the surface a checker
  handed the layer by module name binds to; the `EngineLink` properties are the
  same values for a caller that already holds an instance.
- **`EngineLink.discovery_account()`** accounts for every package the layer was
  pointed at, loaded or refused, so an empty handle list can no longer be
  confused with "nothing was configured".
- **The mutation harness clears cached bytecode before each run.** A mutation and
  its restore can differ by the same number of bytes, and Python keys cached
  bytecode on size and whole-second mtime, so a run could test the previous
  source.
