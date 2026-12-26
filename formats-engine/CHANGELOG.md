# Changelog

## r41 - 26 December 2026

**The Windows liveness probe now tells two Win32 answers apart.** `OpenProcess`
fails with `ERROR_INVALID_PARAMETER` (87) when the pid does not exist and with
`ERROR_ACCESS_DENIED` (5) when it does and may not be inspected. Both were
answered "alive", so on Windows a lock naming a dead pid was never reclaimed and
that output path stayed unconvertible forever with nothing naming the file to
delete - the failure `_lock_is_stale`'s own docstring says it exists to prevent.
87 is now dead and anything else is alive, read through `ctypes.get_last_error`
with `use_last_error=True` already set. The test that asserts a lock naming pid
999999 is stale is the proof: it fails under the old mapping and passes under
this one.

**The probe test no longer proves itself.** It compared `os.getpid()` to itself,
which cannot fail, and its spy watched one call to one function. The spy now
covers both entry points that can reach a pid from a lock - the probe and the
stale-lock decision - and the test's docstring says what it does not cover. The
survival check is a second call to the probe rather than a comparison with
itself.

**ffmpeg's output is decoded as UTF-8 on every platform.** `subprocess.run` had
`text=True` and `errors="replace"` with no encoding, so Windows decoded with the
ANSI code page and an Arabic title in a file's metadata arrived in the error
detail as replacement characters - and that detail is what a person reads when a
conversion fails. `api.py` already named `encoding="utf-8"` for the same reason;
this was the other call site.

**Recorded, not fixed, because nobody has tested them on Windows:**

- `os.replace` is `MoveFileEx` with `REPLACE_EXISTING`: atomic, but it fails with
  a sharing violation when the destination is open in another process, so a
  consumer holding the table or an output makes the atomic write fail where
  POSIX would succeed. There is no test for it.
- There is no `MAX_PATH` handling and no reserved-name check, so a target named
  `nul.flac` writes to the null device and a long path fails with `OSError`.


## r40 - 26 December 2026

**The liveness probe no longer terminates the process it probes.** The stale-lock
check used `os.kill(pid, 0)` as a liveness probe. On POSIX that is a probe. On
Windows it is not: any signal other than `CTRL_C_EVENT` or `CTRL_BREAK_EVENT`
goes to `TerminateProcess` with the exit code set to the signal, so a probe of a
live pid kills it - and the pid in a lock can be the caller's own, which makes
two conversions to one destination in one process kill that process. That is a
product defect, not a test artefact, and it explains the runs that died at the
same test with no summary and a green step.

`process_is_alive(pid)` now asks the operating system instead of signalling it:
on Windows `OpenProcess` with `PROCESS_QUERY_LIMITED_INFORMATION` and
`GetExitCodeProcess`, which has no effect on the process it asks about; on POSIX
`os.kill(pid, 0)` as before. `os.kill` is not reachable on Windows under any
branch.

Three tests: the probe is asked about the current process and the process
survives, with a spy on Windows that fails if `os.kill` is called at all; two
conversions to one destination in one process both return, which is the product
behaviour the defect broke; and staleness is decided by asking, so a lock naming
this process is live, a lock naming an impossible pid is stale, and a lock with
garbage or nothing in it is stale - none of which needs a signal to be
deliverable.


## r39 - 26 December 2026

**The exclusion set is one contract constant.** A path with a component named
`__pycache__` or `.git` is not shipped; the manifest file at the package root is
not shipped because it carries the value; nothing else is excluded and nothing
is excluded by suffix. `work` was this package's packer convention and is out:
`pack.sh` still deletes it before packing, but the identity no longer pretends
it does not exist, because an identity computed over a set a packer happens to
clean means something different in every package. A compiled file anywhere else
is a shipped file, and a package carrying one is a finding.

**The declared-set check and the build now use one rule.** The check skipped
`.pyc` by suffix while `tree_build` counted it by path, so a shipped `.pyc` was
a file to the build and invisible to the check that requires every file to be
declared. Both skip by path component now, with no suffix anywhere, and a test
plants a `.pyc` at the root of a declared tree and requires the check to report
it.


## r37 - 26 December 2026

**Build output is skipped by path, never by suffix.** `tree_build` skipped any
file ending `.pyc` under a declared directory, so a package that accidentally
shipped bytecode outside `__pycache__` would have carried it in the archive and
not in its build - the build quietly covering less than the package holds. The
skip is now a path component: only `__pycache__`, `.git` and `work` are skipped,
and a `.pyc` anywhere else counts. Two tests hold it: a `.pyc` inside a declared
directory moves the build and the contents of `__pycache__` do not, and a file
that is not declared does not move it at all - which is the property the
positive `shipped_paths` declaration exists for.


## r36 - 26 December 2026

**A corrupt capability table no longer stops the engine.** `Engine.load` caught
the parse error, checked for a state directory and called `build_catalog` - a
name the module never imported at module level - so a truncated table raised
`NameError` instead of re-measuring, which is the exact outcome the branch's own
docstring says it exists to prevent. The import is module-level now, and a test
loads a store whose table is `{not json` and requires the engine to come up with
its operations intact. The test is red on the old code with
`NameError: name 'build_catalog' is not defined`.

**The clock left the field it was renamed out of.** Three writers put the moment
of the write into `recorded_at`:

- `catalog.build_catalog` stamps a catalogue with the time it read the binary,
  which is when the numbers in it were taken. Kept, and it is the one of the
  three that was already true.
- The on-demand writer set the *table's* `recorded_at` to now, so a single local
  conversion moved a foreign table's stamp from 11:31:30 to 11:38:37 while the
  348 rows under it stayed the same rows. It no longer touches the table: the row
  it measured carries its own `measured_at`, and the table keeps the audit
  pass's stamp.
- `report.merge_audits` wrote its own clock while `report.merge_runs` wrote
  `max(stamps)`. Both now write the latest stamp they were given, because a
  merge measures nothing.

Three tests hold it: a job leaves the table's stamp alone and stamps its own row,
a merge takes the latest part's stamp, and a corrupt table still loads.

**One rule, one document.** `docs/CONTRACT.md` restated the rule about a clock in
the capability answer, by name, in words the rename satisfied while the value
kept a clock. It now states what this engine emits and points at `CONTRACT.md`
section 5 for the rule, which is the only place the rule lives.


## r35 - 26 December 2026

**A stale measurements file no longer ships.** `data/measurements.json` was a
leftover from an older store layout: nothing in the package reads it - every
reference to a measurements file points at the root `measurements.json` - and it
carried 158 records dated 06:39 while the tables beside it were dated 13:31. A
shipped file that nothing reads and that contradicts the files next to it is
worse than a missing one, so it is gone, and `pack.sh` removes it before the
check so it cannot come back by accident.


## r33 - 26 December 2026

**The package ships the contract it implements.** `CONTRACT.md` at the package
root is the rules document, shipped verbatim (sha256
9497a8ab7fef50c8a20db5ad66bb35222a231b0ea5881ab071974bc78f22ea70). The package
shipped no document describing the 1.4 shape it implements: `docs/CONTRACT.md`
described 1.3 - a display name, `generated_at` in the capability answer, no
`build`, no `shipped_paths` - which is the same defect as a manifest that
describes different code, one level up. It now describes 1.4, and where the two
documents meet the rules document wins.

**Three small corrections the reviewer found.** The exemption in
`test_no_shipped_file_names_the_machine_that_made_it` was keyed by the bare name
`configuration` at any depth, so a planted path in a field called `configuration`
anywhere in a shipped document stayed green; it is now exempt only at
`build.configuration`, by path, and a test plants a path in both places to prove
the difference. The two usage lines under `tools/` that named the packer's FFmpeg
now say `/path/to/ffmpeg`, because a usage example is a string a reader pastes.
And the audit paragraph's numbers were right with the wrong words: 3,687 and
4,341 are the totals, 3,813 and 3,160 are the counts outside the closed token
list.

**Empty costs on a consumer's machine is the normal case, not a bug.** The
shipped table was measured against FFmpeg 8.1.3-instinct (identity
424aaf08a1a1fbff). A consumer runs what it has: the Windows runner carries
9.1-essentials_build, identity 2810eef12fb3ae51, so the shipped table is foreign
there, `live` is false, `costs` is empty and `costs_not_measured` names the four
gaps. That is the fix working, not a missing measurement: a cost measured against
another build describes another program. The first conversion of a format
measures that row on the consumer's build. It also explains the r26 green: on
that machine a green from the default load path could not have come from a table
measured there, so the only r26 path that published a foreign table's costs was
`measure=False`, which r28 deleted.


## r32 - 26 December 2026

**The capability answer carries no clock.** It had `generated_at` at the root:
the audit's measurement time, fixed in the table, identical between any two
calls. That reasoning was sound and is no longer enough, because conformance
gate 1.4.1 refuses a leaf named `generated_at` in this document by name - the
stability check compares two calls milliseconds apart, so a second-resolution
clock is invisible to it and a constant record cannot be told from a slow clock.
The field is gone. The measurement's time is where it belongs: in the audit
table, and in every envelope's `measured_at`, which dates the number it sits on.

**`source` on every envelope is a code.** The field's three multi-word values
("audit rows", "contract policy", "run loop") became single tokens: `audit`,
`contract`, `run`. No string was added or removed: the totals are 3,687 before and
4,341 after, which is exactly the 654 values that changed shape (3,687 + 654 =
4,341), and the count outside the closed token list is 3,813 after against 3,160
before. The scan flags strings of three or more words, so r30 passed it
too: this did not turn a red scan green. Its value is that a two-word value can no
longer hide a phrase. The words belong in ENGINE-NOTES, read once in one place,
rather than repeated in a field of a document the app renders.

**`build` sorts by path and ends every line with a newline.** The layer recomputes
this value before it trusts a package, so the two must agree byte for byte. Two
mistakes would have made a correct package fail another component's recompute:
sorting the rendered "<sha256>  <path>" lines sorts by digest, and joining with a
bare newline between lines drops the last one. Both are fixed, and the shared test
vector - a.txt holding 61 0a, b/c.txt holding 62 0a - now gives 3637ddbd6c31 here,
which is the value the layer gets.

**Shipped tables name the program, not the machine's path.** The audit and
capability tables recorded the absolute path of the FFmpeg that measured them;
they now record its name, with the version, configuration and content digest
carrying the identity. Shard parts and per-pass run records are build output and
no longer ship at all. A test walks the files the package ships and refuses an
absolute path, a home directory or a drive letter in any of them.

**A limit worth stating:** the measurement identity covers five modules - audit,
catalog, contract, ffmpeg and probe. `api.py` holds the on-demand writer and
`report.py` holds the merge, and neither is hashed, so a change to either leaves
the digest still while the numbers move.

**The free-text list ships with the package** at `tools/contract-free-text.json`,
version 1.1, 16 fields, copied byte for byte from the layer's file, and
`tools/free-text-scan.py` reads that copy by default. The list a package is
judged by travels with the package.


## r30 - 26 December 2026

Contract 1.4, and the record corrections and instrument that were owed from r28.

**`contract_version` is `"1.4"`** in the manifest, in the capability answer and
in every run result. A reader that only knows 1.3 would not know that `name` is
an identifier, that `live_volatile` and `build` exist, or that the free-text
list is closed, so the number moves forward.

**`name` is an identifier: `formats`.** It is checked where it is written, not
trusted as typed: `^[a-z][a-z0-9]*(-[a-z0-9]+)*$`, 2 to 40 characters, lowercase
only, and refused if it is a reserved word (`engine`, `unknown`, `none`, `null`,
`true`, `false`, `default`, `conformance`, `fixture`). The app owns every word a
person reads and never renders this one; a name it has no label for renders one
app-owned word instead.

**`live_volatile` is present and empty.** Empty is a claim, and it is tested:
`capabilities(live=True)` and `capabilities(live=False)` return the same
document, because this engine asks no outside world anything. The keyword
`live` is accepted and changes nothing.

**The free-text list is closed, and one string moved.** `tools/free-text-scan.py`
scans the manifest, the capability answer and a run result against the layer's
`contract-free-text.json` (carried by path and hash, not restated). It found one
offender: `remeasure.method` was a sentence. It is now the code `"audit"`, and
the sentence it carried lives in `remeasure.note`, which is on the list. The
scan is clean.

**`build` is `<version>+<12 hex>` over the packed tree**: one line per shipped
file, sorted by POSIX path, `<sha256>  <path>`, excluding `__pycache__`, `*.pyc`,
`.git` and the manifest itself so it can be computed before the manifest is
written. The same tree packs to the same build; a file moved to another path is
a different build. This is not the audit's `build.identity`, which fingerprints
the FFmpeg binaries the numbers describe: the two answer different questions and
are not meant to agree. `build` says which bytes the app has; `contract_version`
says what it is compatible with; `version` is the release label.

**The r28 record corrections.** The CHANGELOG and STATUS now say the table
becomes this build's when every row was measured here, or carries no stamp under
a header that already names this build - the mechanism was true and the earlier
sentence described it one notch stronger than it behaves. The dependency is
written where a reader of the fallback meets it, in `_rows_for_this_build`'s
docstring and in STATUS: the fallback is harmless only because every writer in
this package stamps `measured_on`, and it is not harmless in general. Measured
on this tree, stripping the stamp from all 348 rows under a header naming this
build makes every row local and publishes 129 costs; forging the 255 stamped rows
to another build leaves exactly the 93 unstamped excluded rows local, which
publish nothing.

**The mutation table now covers the split.** `split_keeps_every_row` breaks
`_rows_for_this_build` so it keeps every row, and the packaged instrument runs
it: six tests go red (five failures, one error) across `LaunderingTests`,
`BuildIdentityTests` and `OperationAvailabilityTests`. The instrument also
reports how many tests each mutation broke, and accepts more than one test
target, so a mutation that reddens a single assertion cannot pass for a
mutation that reddens the fix.

**Cost rows on a machine that did not measure the table.** Unchanged and
deliberate: a package publishes costs for rows measured on its own build, so on
a machine whose FFmpeg differs, `capabilities.costs` is empty, `live` is false
and `costs_not_measured` names the four gaps. That is the laundering fix
working, not rows lost: the archive carries 348 rows, 152 of them verified, and
the measuring machine publishes 129 costs.


## r28 - 26 December 2026

**A signed cut carried a defect that let one conversion relabel the whole
table.** In r23 through r27, `Engine.load(..., measure=False)` skipped the step
that keeps rows measured on another machine out of the answer, and the
on-demand measurement then wrote the table back with this build's identity and
a fresh timestamp. So on a machine whose ffmpeg differs from the one the table
was measured on, one conversion could publish another machine's rows as current
for this one and overwrite the provenance that said where they came from. The
per-row stamps survived; the table's identity did not, and nothing reported the
contradiction.

Fixed by keeping the rows and stopping the relabel:

- Rows are split at load into those measured on this build and those measured
  elsewhere. Only the first are planned on, published as costs, or counted.
- The table keeps the identity of the build whose rows it holds. It becomes
  this build's table when every row in it was measured here, or carries no
  stamp under a header that already names this build.
- `live` describes what is published for this build: it is true when at least
  one verified row was measured here, and it says nothing about rows the table
  carries from elsewhere.

**The `measure` and `measure_only` keywords are gone.** Since the launch
measures nothing, their only remaining effect was to skip the discard above:
the flag's only purpose was to publish another machine's numbers as current, and
removing it means the relabel path cannot be reached by accident at all. Nothing
in the package passes them, and both of the reproducers that needed them are now
tests that run without them.

**Two shapes of "no reason" look the same in a log and are not the same.** r26
sends no `reason` field at all, so a reader prints None because the key is
absent; r27 and later send `reason` on every operation, null when the operation
is available and a sentence when it is not. A log from one and a log from the
other will both show None for an available operation, and only the later one
means "the engine said there is no reason".

**Merging shard tables dropped the provenance of every row in them.** The
documented way to build the shipped table is to measure in shards and merge
them, and `merge_audits` rebuilt each row without `measured_by` or
`measured_on`, so the merged table could not say which revision of the
measuring code judged a row or which build it described. The engine reads both
before it publishes a cost, so the loss would have made every row look like it
belonged to whatever build the table named. Fixed: the merge keeps both fields,
writes the schema version the rows are in, and refuses parts that disagree
about the build or the measuring code instead of joining them into a table that
names one and holds two. The pack check caught this: it compared the tree's
audit against the code and found 152 verified rows with no measuring code.

Also in this cut:

- An absent audit file no longer raises on the first conversion
  (`self.audit` was `None`; it is now always an index).
- Every audit row records `measured_on`, the build it was measured on, beside
  `measured_by`, the revision of the measuring code.
- `capabilities.operations[].available` is computed from the build rather than
  from the table, and every operation carries `reason` (null when available,
  a sentence when not, with the null explained in `not_applicable`).
- `tools/pack_check.py` runs from `pack.sh` and refuses to pack when
  `manifest.json` or `data/capability.json` do not match the code in the tree,
  or when a verified row was measured by a different revision of the measuring
  code.
- Documentation: a pass is 348 rows and 1,620 attempts (55.2 s here, 358 rows
  and 186.0 s on gyan), not "348 attempts"; `cli audit` no longer prints the row
  count under the name "attempts".

## r23 - 26 December 2026

Local-build measurement: a table whose identity does not match the build in
front of it is not published, nothing is measured at load, and each format is
measured the first time a job asks for it. This is also the cut that introduced
the defect fixed in r28.
