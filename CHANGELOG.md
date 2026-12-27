# What changed, cut by cut

One entry per version: what moved and why. A version whose numbers moved without
an engine change says so in those words, because a jump in the test count reads
as a fix otherwise.

## 1.3.50

The correction 1.3.49 wrote as a count is a list of names, and the pin in `HANDOVER.md` names the
conditions its number depends on.

**The count was wrong twice in the same direction, so the record is the names.** 1.3.48 said two
tests go red with the unconditional `forget()` put back; 1.3.49 corrected it to three; the review
measured four. The four are named in the 1.3.49 entry above, where the correction belongs, and they
were measured rather than counted: the mutation applied to these bytes, the file run, the failures
read. Both earlier numbers were carried forward from the previous entry instead of being measured
again, which is the defect this package exists to refuse, sitting in its own changelog. A list of
names is what the next person can check, because adding an assertion to that family means adding a
name; a number only invites an increment.

**The pin named one condition and depended on two.** `HANDOVER.md`'s verify block printed "267
passed, 14 skipped with no engines loaded", which is true on a box without PIL and false on one
with it: the reviewer's machine gives 268 and 13 on the same bytes, and nothing in that line lets a
reader tell an environment from a different tree. It now gives the count that does not move, 281,
and the categories behind the skips: 12 real-engine tests with no packages configured, 1
Windows-only test of a descriptor's text mode, and 1 that `pytest.importorskip("PIL")` removes. A
skip is an absence a count cannot show. A library missing for a reason that mattered would make the
suite quieter and nothing would say so, which is why the categories are named and not only totalled.

**The suite.** 281 tests: 267 passed and 14 skipped on a box without PIL, 268 and 13 with it. Both
measured here on these bytes.

## 1.3.49

**Cut and not signed - superseded by 1.3.50, which is the first archive offered for signature that
carries it.** Its lock work is the same; the correction it wrote as a count was one short, and
1.3.50 writes the names instead.

The lock tests use a lock of their own, so a suite run cannot take a table run's exclusion away,
and the two packer guards are in the table now instead of being argued for in a comment.

**A suite run could delete the file a table run's lock lives on.** Five tests unlinked the shared
lock path in the system temporary directory, and the harness holds its lock on that path for the
whole of a table run. A test that removes the name leaves the harness holding a lock on an inode
nothing can reach: its exclusion is gone for the rest of the run, a second process creates a fresh
file and is let in, and a pack started in that window takes a lock of its own and can copy a tree
the table is still mutating - the archive corruption 1.3.48 closed, arriving through the tests that
guard it. It also worked the other way: a suite run beside a table failed three tests, because the
packer and the harness copies were refused a lock the table held.

**Each test gets its own lock and marker, for itself and for the children it starts.** One fixture
points `mutation_marker.LOCK` and `MARKER` at a directory of the test's own, and hands the same
directory to every child through `TMPDIR`, `TEMP` and `TMP`, which is where `tempfile.gettempdir()`
looks. The children therefore create, hold and delete their own copies, and the production code
learns no override: there is no environment variable or flag that can point the real lock somewhere
else, which would be a bypass rather than a test seam. The harness copy in
`test_the_mutation_harness_fails_when_its_table_runs_and_catches_nothing` gets the same treatment.
Measured with a process holding the production lock throughout: the suite is 267 passed, 14
skipped, and a second process is still refused the lock after it finishes.

**Two small honesty fixes.** `write_note()` swallows the write error, so a reproduction test could
have asserted a refusal from a holder whose note never changed and passed as a test of itself; both
places that write the note now read it back and assert it changed. And `take_lock()` answered "no"
for two different reasons without saying which: a run holding the lock, and a lock file that cannot
be opened at all - a temporary directory that is not writable, or a file another user owns. The
second sent a person to wait for a run that does not exist. `refusal()` now carries the reason, the
harness and the packer print it, and a test drives the unopenable case.

**The two packer guards are table entries now, and the note that excused them is gone.** In 1.3.48
they could not be listed, for two different reasons: a test that asked for the harness's lock failed
whatever the mutation did, because the subprocess could not take a lock the harness held, and a test
that let the packer reach its marker passed whatever the mutation did, because the packer refused on
the lock first. Giving each test its own lock and marker removed both reasons, so the table now
names "the packer runs while a table is mid-entry" and "a refused marker is destroyed": 81 entries,
81 caught, 0 survived.

**A correction to the signed 1.3.48 entry, written as names because the count was wrong twice.** It
says that with the unconditional `forget()` put back "both marker tests go red". Three was written
here, and the reviewer measured four. On these bytes, with the unconditional `forget()` put back
and the file run, the four are `test_a_file_changed_since_is_left_alone_and_named`,
`test_the_packer_refuses_while_an_unresolved_marker_exists`,
`test_a_refused_marker_is_kept_and_clears_once_the_tree_matches` and
`test_a_record_with_no_mutated_text_is_left_alone`. The fourth joined in 1.3.49, which gave it the
assertion that the marker was kept, and a number carried forward cannot notice a test joining a
family; a list can, because the next person who adds the assertion adds a name. The 1.3.48 entry is
left as it was signed and corrected here rather than rewritten.

**The suite.** 267 passed, 14 skipped. 1.3.48 was 266 and 14: one test added, none removed.

## 1.3.48

The tests read the lock through the handle that holds it, and the packer holds that lock and keeps
the record it refuses on.

**The tests could not run where the lock matters.** Three places in `tests/test_mutation_marker.py`
read or wrote the lock file through a second handle while `take_lock` held `msvcrt.locking` on byte
0: the assertion in the dead-run test, the note check in the second-process test, and the note write
in the test that reproduces the CI failure. Windows byte-range locks are mandatory and enforced per
handle, so each of those raises `ERROR_LOCK_VIOLATION` there, and a text-mode open truncates before
it writes, so the write reaches a locked byte as surely as a read does. The file was green here and
could not be green on windows-latest - and the test described as the CI failure reproduced where
there is no Windows was the one that could not run on Windows. `mutation_marker` now has
`read_note()` and `write_note()`, which use the descriptor the lock is held on when this process
holds it and a plain open only when it does not. The production path already wrote its pid through
its own descriptor, so only the tests were wrong.

**The packer's window was worse than reported, in both directions.** First: a pack that starts while
a run is mid-entry is not merely a false NOT CAUGHT. The dirty-tree check runs before the copy loop,
so a mutation written after that check is never seen; an archive built that way carries bytes that
are in no commit while `PROVENANCE.json` says `"dirty": false`, and `sha256sum -c INVENTORY.sha256`
still passes, because the inventory is computed over the staged files. That is the one failure the
marker exists to prevent, arriving through the door beside it. Second: `restore()` forgot the marker
unconditionally, so the first pack to meet an unresolvable marker refused and then deleted the
record of what it refused for; with the mutated file committed afterwards, the next pack would see a
clean tree with no marker and ship it.

**Both are fixed at the source.** `pack.py` takes the harness's lock for its whole run and refuses
without it, which closes the window rather than narrowing it: no mutation run can be in flight while
a copy is being taken. `restore()` keeps the marker while it leaves anything alone, and clears it
once every file matches its original again, which is the state a person reaches by putting the tree
back; a person who resolves the tree another way can delete it. Two tests are added, the existing
refusal test now asserts the marker survived, and both guards were measured the only way they can
be: with the lock removed from `pack.py` the refusal test goes red, and with the unconditional
`forget()` put back both marker tests go red.

**The marker's new rule caught a leak in the suite within the hour.** Two tests leave a file alone
on purpose, so they now leave a marker on purpose, and the next table run refused to start on it.
That is the guard working, and a leak that had to be fixed rather than tolerated: both tests forget
the marker in a `finally`, and a full suite run now leaves none behind.

**The severity claim was too small, and the review was right.** 1.3.47 said the liveness check could
have killed a concurrent mutation run. Nothing in it checked that the pid in a stale file still
belonged to a mutation run, so pid reuse alone is enough to point the call at any process the user
owns. And `os.kill(pid, 0)` is not "terminate with exit code 0" either: `signal.CTRL_C_EVENT` is 0,
so that call is the console-event path, a request to interrupt the process group named by the
number, and every other value is the one that terminates. Removing `os.kill` removes both, and the
comment in `take_lock` now says what the call actually was rather than what it looked like.

**The table.** 79 entries, 79 caught, 0 survived. The two packer guards are not entries, and the
file says why: the harness holds the lock while it runs an entry's test, so a test that needs the
lock cannot run under it and would be caught by the lock rather than by the mutation, which is the
false green the table exists to refuse. Both were measured by removing each guard.

**The suite.** 266 passed, 14 skipped. 1.3.47 was 264 and 14: two tests added, one extended, none
removed. No windows-latest run is available from here, so what stands behind the Windows claim is
the mechanism and the documented per-handle rule, not a green run on that platform.

## 1.3.47

**Cut and not signed - superseded by 1.3.48, which is the first archive offered for signature that
carries it.** Its lock was right and its tests were not: three of them read the lock file through a
second handle, which a Windows byte-range lock refuses, so the file could not be green on
windows-latest. 1.3.48 fixes the tests and closes the packer hole the review found beside them.

The mutation harness's lock asks the operating system instead of asking a pid, because on Windows
the pid it asked was not a question about liveness and the answer it gave let a second run in.

**What failed, and why the test was right.** `tests/test_mutation_marker.py`'s
`test_a_second_run_cannot_take_the_lock` fails on windows-latest at `assert not
mutation_marker.take_lock()` with "a second run took the lock anyway". The test wrote `1` into the
lock file as a live holder and expected the next take to refuse. On Windows there is no process
with pid 1, so `os.kill(1, 0)` raised, `_alive` answered "dead", the takeover branch unlinked the
file, and the second run took the lock. Deterministic, and not a test to relax: the lock was wrong.

**The harmless half of the defect.** On Windows `os.kill(pid, 0)` is not a liveness question at
all. CPython's `os.kill` maps every signal except the two console events onto `TerminateProcess`,
so the check would have killed the first run, with exit code 0, before deciding whether it was
alive. A second mutation run would have taken the table from the first by killing it and then
refused. What CI caught is the case where the pid belongs to nothing.

**The lock is the operating system's now.** `take_lock` opens the file and takes
`msvcrt.locking(fd, LK_NBLCK, 1)` on Windows or `flock(LOCK_EX | LOCK_NB)` elsewhere: the same two
mechanisms, in the same shape, that `engine_link/state.py` already uses for the engine state, whose
own docstring says the file lock is released when the process ends "even if it crashes, which a
lock file with a pid in it is not". That sentence was true when it was written and the harness
beside it was the counterexample. Both calls are the kernel's advisory lock on the open handle:
another process's attempt fails immediately rather than waiting, and the lock is dropped when the
handle closes, including when the process is killed. `_alive` and the takeover branch are gone,
because there is no longer a decision to make: a killed run leaves the file with its pid in it and
no lock, so the next run takes it. The pid stays in the file as a note for a reader and no branch
reads it. The file is no longer unlinked on release, because a name removed while another process
is opening it is how two runs come to hold the same lock on two different files.

**The two answers, each a test rather than a sentence.** A holder killed without releasing: the
kernel has already released it, and `test_a_lock_held_by_a_process_that_is_killed_is_free_again`
holds the lock in a child, checks the parent is refused while the child lives, kills it, and takes
the lock. A second acquire from the holding process: it is the same lock and returns True, because
a holder that cannot re-enter its own lock deadlocks the first caller that tries, and
`test_the_holder_can_take_its_own_lock_again_and_one_release_frees_it` proves both halves -
re-entry succeeds, and one release frees the lock for another process.

**The test that asserted it politely now drives a second process, and the defect has a
reproduction that runs anywhere.** `test_a_second_run_cannot_take_the_lock` is replaced by
`test_a_second_process_cannot_take_the_lock`, which holds the lock and runs a real child that
reports whether it got it: the old test measured the pid branch, which is the branch that was
wrong, and it passed for the wrong reason on a platform whose lock happened to work.
`test_the_lock_excludes_even_when_the_note_names_a_dead_pid` is the CI failure reproduced where
there is no Windows: the holder keeps its lock while the note is overwritten with a pid no process
has, and a second process must still be refused. Run against 1.3.46's lock it fails on Linux with
"a stale pid in the note handed the lock to a second process: LOCKED", which is the same shape CI
reported. The dead-run test stays, and its docstring now says why it passes: the lock is gone
because the process is, not because anything decided the pid was dead.

**The table.** Its dead-run entry is rewritten against the new line (create the file with `O_EXCL`
so a stale one refuses for ever), and it gains the entry that takes the lock without asking the
operating system: 79 entries, 79 caught, 0 survived.

**The suite.** 264 passed, 14 skipped. 1.3.46 was 261 and 14: four tests added, one replaced, none
removed.

## 1.3.46

**Cut and not signed - superseded by 1.3.47, which is the first archive offered for signature
that carries it.** It was packed and handed over, and the CI run on windows-latest then failed on
the mutation harness's lock, which is fixed under 1.3.47.

The unit a row publishes beside a cost it could not measure is read, and the line that reads it is
held by a test that goes red without it.

**A row-level unit was invisible to the layer.** `normalize_cost` read the unit out of the `cost`
envelope and nowhere else, so an engine that publishes a state instead of a number - `"cost": null`
with `"unit": "s"` beside it at row level - arrived with an empty unit on every row. That shape is
not a preference of one engine, it is the only shape the formats engine can publish: gate 1.4.10
refuses an envelope carrying a null value, and neither way of putting the unit inside an envelope to
satisfy it works - a path one level inside an envelope is read as a field that does not apply
(c04), and a `cost` that is a dict is read as "this row carries a cost" (c06). A null cost with the
unit beside it at row level satisfies the gate, and the layer could not see the unit in it. So a
Windows runner whose FFmpeg differs from the one that measured the table ended up with an empty
unit on every row, and `tests/test_real_engines.py` failed on every run since: a row that claims a
measurement has to carry a unit, and that suite reads exactly that.

**A fallback, not a loosening.** The envelope's unit is read first and wins, so an engine that
publishes one behaves exactly as it did. The row is consulted only when the envelope states no unit
at all, which is absent, null and empty alike, because an empty string is not a unit. Nothing else
moved: a row with no unit in either place still yields an empty unit and still does not raise, a
row with a null cost is still unknown with `reason: "none"`, and the rule that a row claiming a
measurement carries a unit and its samples is unchanged. This is the reading a consumer needs for
an engine that publishes a state instead of a number, and it does not relax the other side of the
contract to make one engine's shape look normal.

**Five tests and two mutation entries, and the documents are built by hand.** A document built in
the test file rather than by an engine carries a row-level unit beside a null cost and must yield
it; one carrying the unit inside the envelope must behave as before, which is the regression guard
for every engine that already works; and one with no unit anywhere must yield an empty unit rather
than raise. The fourth drives the same document through `normalize_capability`, because the
real-engine suite asserts over `capability.costs` and a function-level test would not have covered
the shape that suite reads. The fifth is the only input where the fallback could quietly disagree
with the document: a row stating one unit while its envelope states another, where the envelope has
to win, asserted with both units and both numbers visible (`ms per page` 1353 for a page, not the
twenty-two minutes the row's `s` would make of it). Run against 1.3.45's own source, the tests that
assert the fallback fail with `assert '' == 's'` and the no-unit case passes, which is the pair that
makes them worth having. The mutation table gains two entries - the envelope-only read put back, and
the row's unit preferred to the envelope's - and each names the test that goes red, so neither the
fallback nor its precedence can return to being unproven: 78 entries, 78 caught, 0 survived.
`CONTRACT.md`'s fourth requirement now says a row's unit may sit beside the envelope and which one
wins: a sentence about where the field may be, not a change to what a cost means.

**The suite.** 261 passed, 14 skipped. 1.3.45 was 256 and 14, and the five new tests are the whole
difference: no test changed, none was removed, and the fourteen skips are the same ones, which are
the real-engine tests this machine has no engines for.

**Two documents that named the wrong cut now name this one.** `HANDOVER.md` told the app side to pin
1.3.41, four cuts stale, in the sentence that decides what gets pinned, and it printed `242 passed,
13 skipped` for the run a verifier is told to expect. Both are corrected here rather than left for
a later cut: a shipped document that names a version the archive is not is the same defect as a
build comment that promises two installer names and produces one, and the reader who acts on it is
the one who pins it.

## 1.3.45

The record says which cuts were signed, and the lock's takeover branch is held by a test.

**Two unsigned cuts are marked as such.** 1.3.43 and 1.3.44 were each cut and not signed, and
their entries now say so at the top. A cumulative changelog that lists them in the same voice
as a signed cut cannot tell a reader which versions ever existed outside this tree - and this
is the first archive offered for signature that carries both the preamble scan from 1.3.43 and
the mutation guard from 1.3.44.

**The takeover branch has a test and a mutation entry.** A lock whose pid is gone is taken
over, so a killed run does not block every later table for ever - and that branch had no test
at all: mutating the dead-pid case to "alive" left all eight tests green. It now has a test
that drives it with a pid no process has, and an entry in the table that goes red without it.
The lock is created with `O_EXCL` rather than decided on `exists()` and then written, which
closes the race where two runs both see no lock and both take it.

## 1.3.44

**Cut and not signed - superseded by 1.3.45, which is the first archive offered for
signature that carries it.**

The mutation guard now guards the failure that was observed, and the packer is what notices
it.

**What was wrong with 1.3.43's guard.** It put files back at the start of the next table run,
which does nothing for the path that nearly happened: `git add`, `commit`, `pack`. A
committed mutation is a clean tree, and a clean tree is exactly what the packer trusts - the
dirty-tree refusal cannot see it. A guard that does not guard the observed failure is worse
than no guard, because it buys confidence it has not earned.

**The record lands before the write.** 1.3.43 wrote the mutation and then recorded it, so the
window was narrowed rather than closed. The harness now records each file's original text
*before* changing it, and records again with the mutated text once the writes are done. A
test drives the real call order through the harness and asserts the file still held its
original when the record was taken.

**A restore never eats a person's work.** The marker carries two texts, and the restore
branches three ways: the file holds the mutated text, so put the original back; the file
already holds the original, so write nothing at all; the file holds neither, so leave it
alone and name it - that is a change the harness did not make, and undoing it would be a new
defect. A fourth case exists because the order creates it: a record with no mutated text at
all means the run died between recording and writing, and that file is left alone too. Each
case has its own test, driven through the restore rather than through a table run.

**The packer refuses, and resolves what it can.** `tools/pack.py` resolves the marker before
it reads anything - a marker it can resolve is undone and named - and refuses to pack when it
cannot, naming each file and pointing at `git diff`. That is the check that closes
`git add`/`commit`/`pack`, because it runs after the commit as well as before it. Tested by
running the packer with an unresolved marker: non-zero exit, the message, and no archive.

**One table at a time, enforced rather than assumed.** The marker is a single name, so two
overlapping runs would resolve each other's mutations and turn a caught entry into a silent
`NOT CAUGHT`. The harness takes a lock file holding its pid, created with `O_EXCL` so two runs that
both see no lock cannot both create one - deciding on `exists()` and then writing is the race
that closes it. It takes over a lock whose pid is gone and refuses to start while a live one
holds it; a `PermissionError` from the liveness check means alive and not ours, which the
first version got wrong and a test caught. The takeover branch has its own test and its own
mutation entry, because it is the branch that matters after a kill: a dead run's lock
blocking every later table would be worse than the mutation it guards. `tools/mutation_marker.py` holds the record, the restore and the lock, and both the
harness and the packer use it, so the two cannot drift about what a marker means.

**The gate fix described under 1.3.43 is carried here for the first time.** 1.3.43 was cut
and not signed, and so was this cut, so 1.3.45 is the first archive offered for signature that
carries the preamble scan. Both entries are marked, because a changelog that lists an unsigned
cut in the same voice as a signed one cannot tell a reader which versions ever existed outside
this tree. The marker
lives in the system temporary directory: outside the package, so a restore can find it while
the package is the thing being restored, and never shipped in an archive.

## 1.3.43

**Cut and not signed - superseded by 1.3.45, which is the first archive offered for
signature that carries this.**

One line in the gate, and a correction to what 1.3.42 said the gate does.

**The gate could not see the preamble, and the record said it could.** `_sections()` split
`CONTRACT.md` on `^## ` and iterated `parts[1:]`, so everything before the first heading was
dropped from both tests - and the preamble is the block a reader starts with. Measured on a
copy: adding an unexported `GhostType.field` inside a section went red, as it should, and the
same ghost put in the preamble went green, two passed. So 1.3.42's sentence, that the gate
asserts every type the contract dots into is importable, was false in the one way this gate
exists to prevent: a check reporting green on a contract that names a type nobody can import.

The dot scan now keeps the preamble under the heading "the preamble" and scans it with
everything else, and a new test drives that case directly - a ghost in the preamble is
reported, a fenced block there is still an example, and a marked line is still an example.
The names test still drops the preamble on purpose: a name mentioned only in the first five
lines counts as unmentioned, which errs strict, and that is the safe direction. The mutation
table gains the preamble case beside the section one, so the hole cannot reopen quietly: 75
entries, 75 caught, 0 survived.

**The mutation harness can no longer leave a mutated tree behind.** Running the table hit a
timeout and was killed, and the restore lives in a `finally`, which does not run when the
process is killed: `engine_link/router.py` was left holding `elif False:` in `match_cost`, one
`git add` away from being committed. The harness now writes the originals to a marker file
outside the package before it changes anything, and puts them back at startup if the marker is
still there - measured by leaving a marker and a changed file and watching the restore put the
file back and delete the marker. A table that can corrupt the tree it measures is the same
shape as the checks that reported their own footprint.

**And one thing the review withdrew before sending it, recorded here so it is not "fixed"
later:** `_one_worker_reason` was suspected of naming a row that does not apply, because
`two_worker` arrives unfiltered by frame region while `parallel` is filtered. Reading
`router.py:432-433`, `parallel = [...] or parallel`, shows the region is a preference rather
than a filter: when no usable row matches the region the layer uses any usable two-worker row,
so naming the band row's expiry for a full-frame job is the layer's own policy and the
sentence is right. Nothing changed, and this paragraph is why nothing will.

## 1.3.42

The app-side cut, corrected where the review measured it, and the contract made a gate
rather than a paragraph.

**The worker sentence now uses the whole reason vocabulary, not one engine state.** 1.3.41
keyed it on `not_measured_here` alone and then fell back to "no successful run has measured
it", which is false for a row that was measured and expired, and for one the engine's own
envelope contradicts. Measured on one row and one plan, that gave two sentences about the same
row: "one worker: no successful run has measured a two-worker cost for this job" beside "cost
unknown: the last measurement expired on 2026-11-26". The four states now have four sentences -
measured elsewhere, expired (with its date), undersampled (with its counts), and the engine
saying it is not current - and only a job with no two-worker row at all says nobody measured
one. This was the third state of that sentence, not the last: 1.3.34 fixed two consumers,
1.3.41 fixed one branch, and this fixes the vocabulary behind it.

**There is no contract-only route, so the contract names the types.** 1.3.41 offered the app
"two honest routes", and the first one does not exist: `EngineLink([], state_root)` raises
`TypeError` for the missing `brand`, and `route()` returns a `Plan` while `capability()`
returns a `Capability` - objects the app must hold to show anything. `CONTRACT.md` now has a
section, "The types the app holds", naming all twenty exported names with what the app is
promised for each. `DEFAULT_SENTENCES` is named there as **optional and not to be used**, with
the reason: presenting the layer's default prose as the app's own words is what the contract
already forbids. And the contract was wrong in the other direction too - it dotted into four
types that were not importable at all: `Output`, `ReportDoc`, `EngineInfo` and
`EngineErrorRow` are now exported, and the three accidental dots (`README.md`, a sentence
beginning "Read.", and the codec name `H.264`) are reworded or marked as examples.

**The contract is a gate now, not a promise in prose.** `tests/test_contract_names.py` reads
`CONTRACT.md` and asserts two things: every name in `engine_link.__all__` appears inside a
section that says what it promises (or inside a section headed as not part of the contract),
and every type the contract dots into is importable unless the dot sits on a line marked
`<!-- example -->`. Both have their own mutation entry: an exported name the contract never
mentions, and a dot into a type that does not exist. A bare inventory list satisfies "the name
appears" and promises nothing, so the check reads the headings and the failure message says
so.

**And its honest limit is in the file it lives in:** the gate proves the contract mentions what
the package exports, and that what it dots into exists. It cannot prove the sentence beside a
name is true, and it cannot see a false claim in prose that mentions no type at all - which is
the other half of what this record has been correcting.

## 1.3.41

The app-side cut: what the app pins, what it may read, and the last of the two-state cost
sentences.

**One more place said "nobody measured this" about a row measured elsewhere.** The worker
choice, when no two-worker row is usable, said "one worker: no successful run has measured a
two-worker cost for this job". A two-worker row measured on another build is not a row nobody
measured, so it now says the numbers were measured on another build and do not apply here, and
the old sentence is kept for the case where no two-worker row exists at all. The two are
asserted as a pair, and the branch has its own mutation entry.

**The handover now answers the app's two questions before it asks them.** It names the version
to pin and the contract version the app declares it reads (1.4, the version this layer
implements), and it prints, from `CONTRACT.md` itself, which of the sixteen exported names the
contract carries: nine do not - `Brand`, `DEFAULT_SENTENCES`, `RouteRefused`, `Plan`,
`Capability`, `Cost`, `Quantity`, `Decision`, `Alternative`. The app can read only what the
contract names, or read those knowing they are the layer's own types; the second is what
displaying a plan's cost needs today, and it is why the next revision should name `Plan`,
`Cost` and `Brand` rather than leaving the app to reach into types the contract is silent
about.

**Two edges, stated rather than implied.** The mutation table cannot cover the harness fix -
removing `invalidate_caches()` leaves the suite green about nine runs in ten, so an entry would
be a green that cannot fail, and an app-side entry claiming to cover that line would be
claiming something the table cannot do. And the `loader.py:430`/`:454` boundary rests on a
probe run outside this archive; that is evidence, and it is not table-covered.

## 1.3.40

The record from 1.3.39, corrected in four places, three of them by measurement. No code, no
test behaviour, no change to anything a consumer reads. The diff against 1.3.35 is six files -
`CHANGELOG.md`, `ENGINE-NOTES.md`, `INVENTORY.sha256`, `PROVENANCE.json`,
`engine_link/__init__.py` and `tests/conftest.py` - and that sentence is checkable with one
`diff -rq`.

**The cause is one, and it is the filesystem the suite writes to.** The suite writes under
`/tmp/pytest-of-sandbox`, not to the checkout, so the mount that matters is the one under
`/tmp`: on the review's machine that is ext4 and it has the coarse directory mtime tick -
eleven file and directory creations inside one directory produced **one** distinct directory
mtime, and a twelfth snapshot moved only after it slept 1.2 s first. Here `/tmp` is ext2/ext3
with the same tick: six rapid creates left `st_mtime` byte-identical in five of them. So both
machines show one symptom from one cause. The `/workspace` measurement is reported only
because it was made: on that `fuse.rclone` mount the same sequence moved the mtime on all
twelve creations, and two hundred creates spaced about 37 ms apart produced two hundred
different mtimes with no two consecutive equal. It says nothing about the flake, because the
suite never writes there; it is the control that shows the same sequence behaving differently
on a filesystem without the tick.

**The mechanism, measured where the suite would not show it.** Neither suite could make it
repeat at will - 0 in 20 here both ways, and on the review's machine an erratic 2 in 8, 2 in
20 and 1 in 10 without the line. So the mechanism was measured on its own: four packages
created and imported in one process, ten times over, gave 28 `ModuleNotFoundError` failures
without `invalidate_caches()` and none with it, 2.8 per run, which cannot be luck. That is the
strong measurement and it leads. The review's suite numbers are quoted second and are the
weaker evidence, and they come from two trees: 1 in 10 with the line removed from a copy of
the signed tree, single file `tests/test_router.py`, and 0 in 60 on an instrumented copy where
the diagnostic never fired.

**The layer boundary is filesystem-dependent and repeatable, not erratic.** At `loader.py` a
submodule of an already-loaded package goes through `importlib.import_module` and so through
the finder's cached listing. The review ran the three-case sequence twenty times on each
filesystem: **20 failures in 20 on `/tmp` (ext4), 0 in 20 on `/workspace`** - same code, same
sequence, same process shape - and at every failure the finder's cached mtime equalled the
current one with `late.py` present in the listing, which is the stale-listing state printed
rather than inferred. This machine imported the late submodule every time (0 in 20), which is
what a filesystem does when the directory mtime moves on every create.

**The remedy is two call sites, not one line.** `loader.py` imports submodules twice: `:430`,
the early return when the package is already imported from this directory, and `:454`, the
alias path. Measured on the extracted 1.3.39 archive, twenty iterations each on `/tmp`:
unpatched, 20 in 20 and 19 in 20 failures; `invalidate_caches()` above `:454` only, 1 in 20 in
each of three runs and always the first iteration, which is the one that takes the `:430`
early return; above `:430` and `:454`, 0 in 20 in each of three runs. So "the fix is that one
line" was false and left a live path - and it is the shape a real loader has, since the first
call in a fresh process takes the early return. The remedy is one helper both call sites use.
It is **not** in this cut: reaching that path needs a file written into an engine package after
its first import, and the layer's own fingerprint already reports that as `engine_changed`
before any second import could happen. If a future cut loads a run-time submodule, that helper
and its test are the change.

**And the suite's rate is not explained by any of it.** The same two calls in a plain process
failed 0 times in 20, the affected test alone failed 0 times in 40 with the line removed, and
the same test inside its file fails about 1 in 10. Nothing in the session calls
`invalidate_caches` - measured, zero calls. The mechanism is measured at the boundary, 20 in
20; the harness calls in a plain process do not reproduce it, 0 in 20; something about pytest's
session ordering turns it into a 1-in-10 and nobody has found what. Three separate facts,
stated as three.

`tests/test_real_engines.py` was not run ten times, and the reason belongs here rather than
looking like an omission. Twelve of its fifteen tests take the module-scoped `link` fixture
and skip when the three packages are not installed - counted from the file: 15 functions, 12
with `link` in the signature, and a run with no engines reports 3 passed, 12 skipped. Three
run without them: two build stubs through `make_engine` and so do reach the line
(`test_a_package_that_ships_under_the_harness_cache_name_is_still_a_finding`,
`test_the_cost_row_rule_rejects_a_measurement_it_does_not_have`), and the third
(`test_the_harness_writes_no_cache_into_the_package_it_judges`) is about pytest's cache
provider and touches neither. A fourth function calls `make_engine`
(`test_the_coverage_check_judges_what_arrived_and_not_what_a_tool_left_behind`) but also
takes `link`, so it skips with the rest. Ten runs of this file here would therefore
re-exercise the same two stub tests rather than the real-package path.

## 1.3.35

One line in the test harness, and it is the fix for an intermittent failure that was never
the layer's: `importlib.invalidate_caches()` before the import that loads a stub package.
`make_engine` writes each stub into a directory `sys.path` has already scanned, and the
finder caches that listing, so a package created afterwards is invisible until the cache
expires on a directory mtime change. Whether it expired decided whether the same test passed
or failed with `ModuleNotFoundError` naming the stub, which is why 1.3.33 and 1.3.34 were
each seen green and each seen red once.

The review measured 2 failures in 20 runs of the proving test without the line and 0 in 20
with it. The suite did not reproduce it here, so the mechanism was measured on its own: four
packages created and imported in one process, ten times over, gave 28 `ModuleNotFoundError`
failures without the line and none with it, on a filesystem whose directory mtime stayed
byte-identical across five of six rapid creates. The lesson is in the comment beside the
line: when a flake will not show at the level the suite tests, drop to the primitive it
depends on and hammer that.

`tests/test_real_engines.py` was not run ten times, and the reason belongs here rather than
looking like an omission: that file is not purely real-package. Four of its tests build
stubs through `make_engine` and do reach the line; the rest load the three signed packages
and never touch it. Ten runs would have re-exercised the same stub construction rather than
the real-package path, so the reachability was checked instead - `_load_stub` has two call
sites, both inside `make_engine`, and the layer loads packages by file location and never
touches `sys.path`.

The other half of this cut is a rule rather than a change: a suite is now reported as N of N
runs, not as one run's count. Ten full runs of this cut: 244 passed, 13 skipped, ten times.
A single green is a sample, and three separate instruments tonight reported a state that was
true for one moment.

## 1.3.34

The same two facts as 1.3.33, in the second place the sentence reaches a person: a format
choice for a row the engine measured on another build said "offered, but no successful run
has measured it", which is false for that row. It now says the numbers were measured on
another build and do not apply here. The engine's own note still wins where it has one - a
row with a note shows the note, attributed - so this is the fallback for a foreign row that
carries no note of its own.

Found by asking which other consumers take the same text rather than by waiting for a
report: the branch that tells the two kinds of unknown apart sits ahead of a mapping, and a
branch ahead of a mapping is where the next consumer bypasses it. One test now drives all
four lines a person can read - the plan's cost reason, the losing engine's rejection line,
the format choice's detail, and the estimate - on a single foreign row with no note, so a
branch that is bypassed turns it red.

The mutation table gains that second branch as an entry: 70 entries, 70 caught, 0 survived,
run end to end.

## 1.3.33

One sentence changed, and it is the one a person reads beside a cost they cannot see:
"cost unknown: no successful run has measured it yet" is now reserved for a row nothing
has measured, and a row the engine measured on another build says so instead - "the numbers
in the table were measured on another build and do not apply here". The old sentence was
false in that case: a run did measure it, on another machine, and the engine's own note in
the same row already said so, so the layer was contradicting its own payload one line apart.
The two states are asserted as a pair, because a test of the new sentence alone would pass
just as well if the old one came back on the other branch.

Measured on the signed formats r46 archive with every row of its table stamped to another
machine: 129 rows, all unknown, the engine's `not_measured_here` note carried beside each,
and the plan now says the numbers came from another build. With the same table stamped for
this machine: 129 current, and the number is shown.

Documentation in the same cut, and neither changes behaviour: the handover's engine table
now names the builds the suite actually runs (OCR `275b5a19`, TTS `925bad11`; formats
`0a2f12e1` was already current) and carries a status column - signed, signed but
unshippable, refused, no mutation row, superseded - because a reader seeing three versions
in a table was reading them as three engines ready to ship, and none of them is. The
paragraph beside it says a row names what was run, the status column names what could ship,
and they are different questions.

Also written down: the layer inherits the engine's build-identity comparison because it
asks the api entry rather than `contract.capabilities`, and reaching the contract path
directly would publish the same numbers as current - measured, not assumed.

## 1.3.32

The one name the coverage check and the fingerprint both skipped is gone, and the harness
stopped writing it instead: pytest runs with `-p no:cacheprovider`, so no run creates a
`.pytest_cache` inside the package it judges, and no check has to look away from one.

Measured on 1.3.31, a package shipping `.pytest_cache/payload.py` was invisible to both
checks that could see it: the snapshot listed the file, the coverage check reported nothing
for it, and adding a second file under the same name did not move the fingerprint. A test
that said the exception could not hide a real file asserted the exception's shape instead of
planting one. It now plants two, and asserts the file is in the snapshot, is a coverage
finding, and moves the fingerprint when a second file appears. A second test fails if a run
leaves a `.pytest_cache` at the package root at all, which is how the litter would come back.

`IGNORED_NAMES` is now `{"__pycache__", ".git"}`. The layer skips fewer names than the
contract table lists, and skipping less can never call a changed tree unchanged, so the
divergence errs in the safe direction. CONTRACT.md's table keeps its `.pytest_cache` entry
until the contract is revised: editing the contract to match a cut whose reason is something
else would be a bigger change than this one, and a reader who sees the divergence should find
it named here rather than assume one of the two is wrong. The strict direction has a cost, and
it is the same family of harm in the other direction: an application whose own tooling leaves
a `.pytest_cache` inside an engine directory now gets `engine_changed` - "the engine package
changed after it was loaded" - for a tree whose content did not change, which is a refusal
where the contract promises none. It is bounded, it is safe, and it is the price of a
fingerprint that cannot be made to look away from a file somebody shipped.

`match_cost` loses the branch the last borrow lived on: a named format that happens to equal
the input kind was allowed through to the input-kind narrowing, so with rows named for other
formats the answer was a neighbour's number. Unreachable through routing, because format
eligibility refuses that request first, and removed rather than left unreachable. A row
whose format is the input kind is still found by the format match itself, which is OCR's
convention, and a test holds both halves.

The mutation table gains five entries, one per rule added since 1.3.30 (job ids, the borrow,
the arrival snapshot, the cache name in the fingerprint, and the cost-row rule, which lives
in the harness and is mutated there): 68 entries, 68 caught, 0 survived.

## 1.3.31

The coverage check no longer faults a clean package for the checker's own footprint. A
consumer's first CI run would have read that as a defect in their build, which is the worst
thing a review instrument can do.

Coverage now reads `handle.files_at_load`, the snapshot taken when the package is loaded,
before any tool of the layer's can touch the tree: judge what arrived, not what a tool left
behind. Importing writes `__pycache__` and pytest writes `.pytest_cache`, so the old walk
saw files the check itself had created and reported them as undeclared. One named exception
remains, `.pytest_cache`, which belongs to the harness and to no package; a test proves the
exception cannot hide a real file, and `.cache` is deliberately not in the list, so an
engine that moves its corpus under `.cache/` is seen as the undeclared path it is.

`check_job_id`: a caller-supplied job id that is not a plain name is refused with the id in
the error rather than rewritten. OCR's signed cut accepted `../../escape` and wrote outside
its outputs directory; the layer had sanitised the name it uses for its own workspace and
passed the raw value to the engine, so its paths were safe and the engine's were not. The id
is how a caller correlates progress and cancellation, so it is refused, not silently
changed.

`match_cost`: a format with no row of its own no longer borrows another row's number. On a
formats document that has collapsed to one measured row, a request for a format whose row
had vanished was answered with the surviving row's number for a format that was never
measured - a fabricated measurement. Rows keyed by the input kind still match, which is
OCR's convention, so its cost display is unchanged.

Two fixtures follow the builder's capability sentence rather than an assumption: on a build
whose table was measured elsewhere, `costs` is one row per declared pair (129 over 94
formats), each carrying null cost, tolerance and samples with `cost_state`
`not_measured_here`, and a measured row carries its cost while the rest stay declared, so a
fixture must not assume one row per build. The cost-row rule is now a function driven by
stub documents as well as by real rows: a declared-but-unmeasured row passes, a row that
calls itself current and carries no number is not routed on and is reported unknown with
the reason naming what is missing, and a row that is not usable while carrying a number is
a failure. A rule that only ever sees this machine's measured rows cannot show that it
rejects the other kind.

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
