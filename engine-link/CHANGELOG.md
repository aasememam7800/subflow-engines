# What changed, cut by cut

One entry per version: what moved and why. A version whose numbers moved without
an engine change says so in those words, because a jump in the test count reads
as a fix otherwise.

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
