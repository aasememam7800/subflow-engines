# What must be true before a cut is released

Each line is a condition this repository has broken at least once, written with the check that
now holds it. A condition without a check is a note; a check nobody has seen fail is a comment.
Where a condition is not yet machine-checked, it says so rather than reading as covered.

## 1. The cut's own tests have run on Windows, against the cut's own bytes

Not against an older archive that happens to sit in `packages/`, and not against the dev tree.
The subject is the archive, and the archive must be the cut.

Broken for formats for the whole of 2026-12-27: `packages/formats-engine.tar.gz` was r48
(build 1.3.2+fde38766f0f2), so every formats Windows result that week was a result about r48,
while the signed cut moved on. The consequence is not bookkeeping: the engine has never had
its own tests exercised on Windows against anything it shipped.

Held by: the `packages are the cuts their record names` job, which fails when the archive's
digest or build is not the one `packages/signed/<engine>.json` records, or when
`EXPECTED.json` names an older cut than the signature. Closed the moment `packages/` carries
the signed archive and a Windows run on it goes green.

## 2. The signing commit carries `packages/` and the signed line

A cut branch whose `packages/` is stale tests stale bytes with a current gate, and nothing in
the workflow can tell that from outside: the version is right, the log prints the right
commit, and the archive under test is nine revisions old. So the commit that signs an engine
archive updates `packages/` and `packages/signed/<engine>.json` in the same commit, which is
the rule `GATE-ARCHIVE.txt` already applies to itself.

Held by: the same job as 1. Partly by discipline: nothing stops a signature being announced
before `packages/` moves, so the job catches the state rather than the act.

## 3. A gate archive is the tree it names

An archive built before the change it is committed beside is not the gate the commit
describes. Two 1.4.14 archives shipped a `free_text.json` with 68 tokens beside a tree with
70 because the archive predated the commit and was committed with it.

Held by: the `Gate archive is the tree it names` workflow on every push, which compares the
committed archive to the tree file for file, refuses a registry that names more than one
archive for a version, and rebuilds the archive's tar byte for byte. Both legs have been seen
red on the failure they exist for.

## 4. A record's numbers cover the whole record

The self-test record's header said "cases: 102" while the table beneath it carried 78 inline
assertions as well. A header that states one number where the table carries two understates
the record it heads.

Held by: the header now states both, and the pre-pack record check compares the case set.

The row-level version of the same rule: when a total moves between two runs, the record says
which row moved, from what, to what, and why - not only the new total. Worked example from
2026-12-27: the gate's total went 29 -> 28 for one package between two runs, because
`c28_contract_text` went FAIL -> N/A (a run given one package cannot do the fleet comparison),
with the row list identical at 30 rows and an empty diff. Two further rows moved inside the
total without changing it. A total that moves with no row named is a number a reader has to
take on trust.

## 5. A cut that knows it is ahead of its contract says so

The gate enforces the free-text list at 1.3 while `CONTRACT.md` section 3 cites 1.1. Nothing
reds that should be green, because the widening is one-way, but a reader shipping to the
contract is conforming to a document that no longer describes the gate. The contract text
moves to 1.3 in the same change as c30's flip, not after it.

Held by: c30's advisory note and R30 in `RULES.md`, and a self-test assertion that pins the
advisory stage to the list version it was introduced at. Not machine-checked against the
contract text itself: nothing in the repository compares the cited version to the enforced
one, and that is the gap this line admits.

## 6. A known defect in a signed cut is recorded beside its digest, never inside it

A signed cut that can be rebuilt to say something new stops being a digest of a cut and
becomes a digest of the last correction.

Held by: `conformance/gate-archive/NOTES-1.4.14.md`, outside every archive, and the same
pattern for any future cut. 1.4.14's `GATE-ARCHIVE.txt` carries a provenance block naming the
1.4.12 archive as the tree's source, measured false against the tree's members; it is removed
in 1.4.15 and recorded here meanwhile.

## 7. A number in a record carries the command that produced it

A count with no command beside it cannot be reconciled by anyone who was not there. The OCR
count was reconcilable this afternoon because its rows and totals came from a command someone
could re-run.

The worked example is an error of mine, recorded because it is the one that actually happened.
I reported that the silent-child assertion's bound of "3 x grace = 15" was really a thread-join
watchdog, and cited `formats-engine/tests/test_engine.py:3866` and `:3813/:3817` for it. Those
lines exist - in the repository's own `formats-engine/` folder, which is a dev tree at build
1.3.2+8293e07ada59, not any shipped cut. In r61's bytes (sha256 f7c2e588..., read by the
coordinator, not by me: I do not hold that archive) the silent-child test sets
`bound = contract.CANCEL_GRACE_SECONDS * 3` = 15.0 s at line 4451, joins the worker with
`timeout=bound * 2` = 30 s at 4462, and asserts `assertLess(elapsed, bound)` at 4478 with the
message naming three grace periods; the separate terminate test has `bound + 1.5` = 6.5 s at
4411. So the bound I called a watchdog was the bound, and the number I called the bound was
another test's.

Two lessons, both in the rule: a line number without the file's build identity is not evidence,
and a reading from a folder in this repository is a reading of a dev tree.

Held by: nothing machine-checks this. It is a rule about how records are written, and it is
the reason every count in this repository's notes is followed by the command, the file and the
line it came from.

## 8. The engine folders in this repository are not the cut

`formats-engine/` here is a dev tree at build 1.3.2+8293e07ada59. r48 is
1.3.2+fde38766f0f2, r51 is 1.3.2+a1e606ed0666, r61 is 1.3.2+b9572a0c - three shipped builds,
none of them this folder. Reading it as "the current tree" is how a number from an old tree
entered a signed-cut discussion on 2026-12-27.

No job tests it: the formats job extracts `packages/formats-engine.tar.gz` into
`.shipped/formats-engine` and says in its own log that the suite runs there, not in the
repository's copy. That is the correct arrangement and it is worth stating, because the
failure mode is a job that compiles or tests the folder instead of the archive - a stale
subject wearing the repository's own name. If such a job is ever added, it belongs here as a
condition with a closing event.

Held by: inspection of the workflow, not by a check. The `packages are the cuts their record
names` job holds the archive side; nothing holds the folder side, and nothing needs to while
no job reads it.

## 9. The contract text is one document, and c28 compares the right part of it

Measured from the three copies in this repository: `tts-engine/CONTRACT.md` and
`ocr-engine/CONTRACT.md` are byte-identical (339 lines, c28 digest 9c9a26d8e9a9), and
`formats-engine/CONTRACT.md` carries the same document - same title, "CONTRACT 1.4 — the four
changes", same ten sections - with an extra paragraph on `contract_text` at character 466 and
three further sections (6, 7, 8) appended after the shared body. So they are one document, and
formats' copy is a superset of it.

Which makes c28's fleet leg measure the wrong thing. It compares full-body digests, so a fleet
run would report "the packages shipping different text: formats ..." - true about the bytes,
misleading about drift, because formats has not disagreed with the contract, it has extended
it. What the rule needs is the shared portion compared (or a canonical text shipped with the
gate, which is the shape already on the list), with an engine's extra sections reported and
not failed.

Held by: nothing yet. c28 has reported N/A on every run so far because every run was given one
package, so the fleet leg has never executed in anger; the first multi-package run will red
formats for extending the document. That is the gap this line admits, and it is why c28 is
advisory.

## 10. A check that guards a condition here can fail a cut

NOT HELD IN THE SIGNED 1.4.14. c28_contract_text was an advisory row, and advisory rows do not
reach the verdict: on a copy with a deliberately wrong `contract_text`, c28 printed FAIL and
the verdict line still read "PASS (27 pass, 0 fail, 1 advisory)". A check whose FAIL leaves the
verdict at PASS is worse than no check, because the report shows a FAIL the verdict has already
forgiven. The check that guards conditions 5 and 9 was structurally unable to fail a cut.

Fixed in the working tree after 1.4.14: c28 is no longer in the ADVISORY set. Not yet in a
signed cut, so this line stays NOT HELD until the cut that carries it is signed.

## 11. A shipped declaration is compared to something

NOT HELD IN THE SIGNED 1.4.14. c21 compared the manifest the engine ANSWERS to the gate's own
recomputation of the tree. Two engines answer `manifest()` by recomputing (ocr `docs.py:213`,
formats `contract.py:694`), so both sides were the code's opinion and the shipped
`manifest.json`'s `build` was compared to nothing: with the shipped build changed to
`1.0.0+deadbeefcafe` and the tree untouched, c21 passed and the verdict passed; with a comment
appended to `ocr_engine/const.py` and the manifest untouched, c21 passed while the tree hashed
to `0e6366140e72` against a declared `212896dde409`. Neither cut's build is wrong - both
recompute correctly by hand - but a green c21 was never what proved it.

Fixed in the working tree after 1.4.14, in three parts: c21 reads the shipped `manifest.json`
and compares its `build` to the value the tree produces; `c31_shipped_manifest` compares every
declared field of the shipped manifest against what the engine answers, so the family the
reviewer implied has a check and not only the member that was found; and a package that ships
no manifest at its root is a skip in c21 and not-applicable in c31, with both rows saying what
is not covered rather than leaving a green where nothing was compared. Not yet in a signed cut.

## 12. A green engine is one an application calls

NOT HELD. The app at commit 668bdb5d references `formats_engine` nowhere. A green formats
verdict is a statement about a package, and nothing has exercised that package from the surface
it exists for. A green engine nobody calls is not a shipped feature.

Closing event: the app names the engine, calls one of its operations in a test, and that test
passes against the archive in `packages/`.

## Advisory checks that are still unfired, stated so nobody assumes they bite

After 1.4.14's review found three checks that printed FAIL without moving a verdict, the
ADVISORY set holds only c23_refresh_window and c27_swallow_handlers. c28_contract_text and
c30_free_text_copy are hard from the next cut. c30's flip has a live consequence: the four
in-repo copies are still at free-text list 1.1 while the gate enforces 1.3, so every package
reds c30 until its builder ships the 1.3 copy. That is the condition going live, not a
surprise.

## 13. A verdict that reports repository state names the ref it read

Two true statements about one file, one afternoon: `packages/EXPECTED.json` named formats r61,
tts r58 and ocr r62 at 82681bd, and named formats r48, tts r45 and ocr r38 at main f9b89247.
Neither reader was wrong; the repository had two states and neither sentence carried its ref.

Held by: nothing machine-checks this. The rule is that a statement about the repository says
which commit it is a statement about, and that a verdict reporting repository state quotes both
readings side by side when they differ rather than picking one.

## 14. A required job names the version of the thing it judges, and what would make it green

A job that is required but can never be green is worse than no job: it colours every run red,
and a board that is always red teaches its readers to ignore red. The `conformance-gate-1.4.5`
job was required for as long as it has existed and red for as long as the packages have declared
contract 1.4: it unpacks the 1.4.5 cut of the gate, digest-pinned from `conformance/GATE-1.4.5.txt`,
and judges packages cut for gate 1.4.17. It is not a membership refusal - c02 passes, so the gate
accepts contract 1.4 - it is five checks (c04, c05, c06, c20) whose rules later releases changed.
Two runs in a row, all three engines red, nobody able to say why: that is what the condition is
for.

Held by: the job is advisory from 2026-12-27, its row in the report says it is advisory and why,
and the workflow comment states the release gap. Not machine-checked: nothing yet refuses a new
required job that does not say which version of its subject it judges.

## 15. A required job's failure message names the subject, not just the component

`engine-link` failed twice with `AssertionError: formats-engine` and nothing else, and the
Capability repr in the log is truncated, so the failing row was invisible. It cost two
investigations and produced two wrong guesses before the row could be named by hand. A test whose
whole complaint is the component's name sends the next reader to the engine, the layer and the
runner at once.

Held by: `tests/test_real_engines.py::test_each_engine_answers_the_capability_question` now
asserts on the rows it found missing, printing each row's format/intent, its state, its unit and
its reason, with the engine id, the engine version and the platform. Not machine-checked
generally: nothing yet refuses a required job whose failure message is only a name.

## 16. A ceiling sits a fifth above the measured need, and hitting it is a named red

Measured on the ocr engine's suite: 215 tests, and the run of 2026-12-27 reached 171 of them in
1199.87 seconds before the step's own 20-minute ceiling killed it. The job reported "36 failed,
124 passed, 11 skipped, 31 errors" and a KeyboardInterrupt, which is not a suite result and
reads like an engine defect. The ceilings were raised the same day to 90 minutes for the job and
85 for the line. 80 per cent of 90 is 72 minutes, and a suite that reaches 85 of 90 sits at 94
per cent, so this condition fails on our own numbers at the point the last partial run points
at.

The rule is the general one and not the two numbers: a ceiling set below the measured need is a
truncation wearing a limit's clothes, and a run that hits it has to be a red that names the
ceiling rather than a suite result nobody can read. Three things are asked, and they are asked
of the ceiling rather than of the suite: the need sits at or below 80 per cent of it, the job's
own duration is recorded on every run, and a run that hits the ceiling says so in its own words.

Held by: nothing yet, and the gap is a measurement rather than a mechanism. The ceilings are
`timeout-minutes` in `.github/workflows/windows.yml` - 90 at the job, 85 at the step - and the
last number either of them was set against is the partial run above. No run has measured the
full suite since they moved, so the first clause is unmet until one does; that run is a single
dispatch of the ocr job at these ceilings, and the seconds it prints are the number this
condition is judged on.

## 17. The self-test leaves nothing behind, and a dead box is not a verdict

The gate's self-test creates its fixture and evidence directories under the system temp
directory and never removes them. Measured on 2026-12-27: two full runs in one day left
64,999 subdirectories in `/tmp`; the ext4 limit is 65,000 per directory; the next `mkdir`
anywhere on that box failed, and the box stopped accepting commands at 18:11 EET - mid-task,
not mid-verdict, and not because anything it was testing was wrong.

Two closing events, both testable:

- a teardown that removes what the self-test created, under the same path it created it, so a
  run leaves the machine as it found it; and
- a check that counts the temp entries before and after a run and fails when the count grew,
  naming the directories it left behind.

And the second half, which is the reason this is a condition rather than a chore: a box that
dies is not a red and not a green. It is the absence of a result. A log that cannot
distinguish "the suite failed" from "the machine went away" will be read as the first, and a
red that was really an outage teaches the reader to discount the job. This is the same class
as the truncated-suite ceiling and gets the same treatment: a run that produced no suite
result says so in its own words, and no verdict is quoted from it.

## Open items the first full suite run named, recorded here so they are not lost

The 2026-12-28 run of the ocr suite on Windows (`52255858245`, cut `f3d3a43`) reported five
failures. One was a check that had never run at all - the corpus face guard imported three names
that did not exist, and it raised before the cache check that would have skipped it - and it is
fixed in the commit beside this one. The other four are defects in the shipped cut, recorded here
rather than fixed inside the suite-bounds change, so that a red run stays one subject.

- **The generated manifest carries free text in fields the contract does not name.** `manifest()`
  writes a `measured_on_note` sentence into `resources.ram_mb` and into each
  `frame_region.values.cost`, and `docs/contract-free-text.json` does not list that field, so the
  closed-list check finds three offenders in a manifest the engine generates itself.
- **`measured_by_this_engine` returns false for a row this engine version measured.** The
  predicate is `state_of(rec) == "current"`, and `state_of` checks the installation stamp first
  and `engine_version` second: a row stamped `1.0.0` on engine `1.0.0` still reads unverified or
  foreign, so the version half of the expiry rule is unreachable for it.
- **`expired` is still a field that is read, not a judgment that is computed.** A cost row whose
  `expires_at` is `2020-01-01` reports `expired` false. This is the first live instance of the
  clock rule - a judgment about time is a function of the clock - which is condition 18 below,
  and it is what makes that rule a condition rather than a theory.
- **The shipped `manifest.json` is stale against the code that generates it.** It differs from
  `tools/build_manifest.py` in `resources` (`cpu_cores`, `ram_mb`, `disk_mb_per_minute`,
  `network`), so the shipped-equals-generated check reports it stale and names the command that
  rebuilds it.
- **`test_w01_a_scratch_directory_that_cannot_be_made_is_a_named_refusal` hangs on Windows for
  more than 60 seconds inside `os.path.*`.** The test is killed at its bound and the cause is not
  yet known: the bound stops one hang from eating the suite, it does not fix the hang.

## 18. A judgment about time is computed when it is read, and its test moves the clock

Any verdict that depends on the clock is computed at read time and nobody stores it. Any test for
such a verdict moves the clock rather than waiting for it.

Two fields in this engine are that family, and the 2026-12-28 run found both rather than anyone
reasoning them out. `expired` was a constant `False` once: a cost row whose `expires_at` is
`2020-01-01` still reported `expired` false, the test that demands otherwise had existed for a
long time, and the gate read the field as a fact. `measured_by_this_engine` returned false for a
row whose `engine_version` is the running version's, so the version half of the expiry rule could
not be exercised at all.

The rule reaches any field whose name suggests a state in time - `expired`, `stale`, `current`,
`age`, `fresh`, `last_seen` - and it reaches it before a reader has quoted the field, because once
a flag is written down there is nothing left in it that distinguishes a measurement from a guess.

Held by: nothing yet. Both instances are open items above, and the `expired` test fails against
the shipped cut - which is the condition being live rather than covered.


## 19. A test that measures the machine proves nothing about the package

Four assertions in the ocr engine's own suite are computed on the machine the suite runs on
rather than on the bytes it was handed: the `measured_on_note` sentences an engine writes when
its measured binary is absent, `measured_by_this_engine` judging a row recorded on another
installation, an envelope's `expired` state read against today's date, and the generated
manifest compared with the shipped one, whose `measured_at` leaves carry the day the machine
that measured wrote them.

Measured on 2026-12-28. On windows-latest (run 52274679956, job 161659915319) those rows
failed: `test_free_text_lives_only_in_the_fields_the_contract_names` on `measured_on_note`
sentences, `test_a_version_change_expires_the_measurements` on a row recorded 2026-12-27 by
machine `ce849587...` that the runner judged not its own, `test_an_expired_envelope_says_so`,
and `test_the_shipped_manifest_equals_the_generated_one` on `measured_at` leaves. Against the
same extracted package (`b62f3f94`), with the same tests, corpus and tools, on Linux, those
four passed. That pair is what makes this condition measured rather than described: the same
bytes, the same tests, two machines, opposite outcomes.

This is a defect in the tests and it is a real one: a test that passes on one machine and
fails on another has not shown anything about the package, and a Windows run that reds a
signed cut for being on Windows teaches its reader to discount the job. It is the ruling
`NOTES-1.4.17.md` already made for the gate's own checks, arriving inside the engine's suite,
where nothing partitions it.

The fix is the one the gate already carries, not an engine repair: partition by machine, the
way `c31_shipped_manifest` does for the leaves a foreign installation writes and
`c26_foreign_table` does for a table the engine did not measure here. The leaves that describe
the installation are compared only where the installation is the one that measured; every other
leaf is still compared, and the note says which leaves were left out and why. The engine is
right on both machines - the sentence it writes on a foreign one says so - so there is nothing
in it to repair.

Closing events, both testable:

- each of the four compares only leaves that are stable across machines, and prints the leaves
  it excluded with the reason, so a green is a weaker statement and says so; and
- a run on windows-latest over the same package is green on those four, while a package whose
  shipped value is genuinely stale still reds on the same check - the pair of cases the gate's
  own self-test carries.

Until it lands, any Windows run of the ocr package is red on four problems that do not exist,
and every other row in that log is read by someone who has to know it.

## 20. w07 is red on Windows and its cause is not measured

`test_w07_an_atomic_write_against_an_open_handle_still_completes` fails on windows-latest with
`PermissionError: [Errno 13]` on a pytest temporary state file. It is Windows-only, and it could
not be run on the other side, so we do not know whether it is the same class as condition 19 or
something else entirely.

It closes when it has been measured on two machines - not when it has been explained. Until
then the honest record is that one Windows row is red for a reason nobody has established, and a
reader should not fold it into the four that are measured, nor into a package defect.


## 21. There are two lineages for `packages/`, and neither of them is right

main (`c38f711`) carries the signed cuts r63, r69 and r76 with no `packages/signed/` at all.
`cut/ocr-r67` carries `packages/signed/formats-engine.json`, `signed/ocr-engine.json` and
`signed/tts-engine.json` - the per-engine records with the gate block, `contract_text`,
`tests_digest` and `supersedes` - over the older cuts r62, r75 and r68. The two branches
diverged at `841d9f9`, so `c38f711` cannot be cherry-picked onto the branch: its base is a
`packages/` directory that does not exist there.

The missing records are the smaller half of it. `tts-engine.zip` differs between the two
lineages - 446,634 bytes on the branch against 367,605 on main - so these are not the same
file with different content, they are two different archives for the same engine.

It closes when one convention is decided - either signed cuts alone, or signed cuts with their
signed records beside them - and both lineages carry it in the same bytes. Deciding which
convention is right is not this repository's call: this condition names the conflict and does
not resolve it.
## 22. `tests_digest` is declared nowhere, one engine fills it, and its value is wrong

The field appears in no document. It occurs zero times in the shipped `CONTRACT.md`
(sha256 713a3c61, contract_text 0c095055a1ce), and zero times in the gate at 1.4.18 -
`checks.py`, `spec.py` and `RULES.md` all never mention it. So nothing requires it, nothing
reads it, and nothing compares it to the bytes it claims to name.

OCR declares it anyway, and numbers it wrongly. The manifest of r69 (38c9e83b) and
`ocr_engine/tests_digest.json` both carry `fbac94dbc1459bf8a15659faa85edf7d079f3499e8510b62628f1ba73854d08c`
over 25 files. The archive ships 26 files under `tests/`, and the package's own
`tools/build_tests_digest.py`, run inside an extraction of those bytes, writes
`961afca399e620b02ddd1c8aa61df8365581b1def2c0b784e9572b3fde3bbd21`. `tests/test_suite_artefacts.py`
ships and is absent from the record; `tests/conftest.py` and `tests/test_machine_faults.py` ship
with different bytes than the record's hashes for them. The record's own note still says the tests
are not in the archive, which is false for a cut that ships them and that a holder can run.

The stale value survives in two places inside the signed bytes - `ocr_engine/tests_digest.json` and
the manifest - where only a re-cut can remove it. The record in this repository,
`packages/signed/ocr-engine.json`, was corrected to the measured `961afca3` over 26 files at
`c8b8cd3` and names the stale value it replaced, so the repository no longer repeats it. The
distinction matters to a reader: one of the two places is fixed and one is not, and the one that is
not can only be fixed by shipping different bytes.

formats r63 and tts r76 do not carry the field at all. Neither of them claims a number, so neither
is stale - and neither carries anything that says which tests these are or that they are the ones
that ran. formats ships a single test file, `tests/test_engine.py` (274,266 bytes); tts ships 21
files. A reader of either archive cannot tell what was measured from what was shipped.

The decision is the contract's, not a cut's: either the field is declared required, and all three
populate it from the tests they ship, with OCR's own builder as the reference implementation; or it
is dropped from OCR and tests are identified by the archive's own bytes. Either way, if it enters
the contract, `contract_text` changes and all three engines are re-cut - so this is one decision
made once, not three repairs.

One number in this condition needs a note before anyone compares records: the gate block in
`packages/signed/ocr-engine.json` says 28 pass, 1 skip and 2 not applicable, and a three-package
fleet run of the same bytes says 29 pass, 1 skip and 1 not applicable. Both are right. The signed
record is a solo run, where `c28_contract_text` is not applicable because it compares packages to
each other; the fleet run makes c28 a pass and leaves c11_routing as the only not-applicable row.
A reader who meets the two rows apart should read the difference as solo against fleet, not as a
contradiction between records.

A note on that fleet figure before it is quoted as a measurement: the 29-pass row is not one this
repository measured. What was reported here was the fleet's totals - 86 pass, 0 fail, 4 skip, 0
absent, 3 not applicable "over 90 checks" - and those totals do not add to 90 (86 + 4 + 3 = 93),
so the per-package reading of 29 pass, 1 skip, 1 not applicable is an interpretation of a reported
run rather than a number anyone here computed. The solo row in the signed record is the measured
one. If the fleet figure is to stand in this condition, it needs a run of its own with its rows
printed.

It closes when that decision is recorded. It does not close by fixing OCR's number: the number was
the symptom, and the field is the defect. An undeclared field passes review because nobody asks
about it, and it is counted in a record because it looks official.


## 23. A run that names its subject wrongly produces a red that looks like a suite failure

The workflow's own comment on the `ref` input says: "Use this to test a cut rather than whatever
main carries: a Windows row is only a statement about the bytes when the job checked out the
bytes." The job does not check that it got the bytes it was asked for before it starts judging.
On 2026-12-28 a dispatch whose `ref` was a short sha failed in 11.7 seconds - `actions/checkout`
resolves a ref as a branch or a tag, and a short sha is neither - and the log then printed "the
directory name is invalid" and "this tree carries the code the twelve questions are about, and at
least one of them has no test". Both sentences read as judgments on a tree and were the absence
of one.

The same class, one step further in: the first Windows run of r69 (38c9e83b, run 52282321967)
collected 419 tests because the extraction step's premise - "the archive ships no tools/", true of
r68 - was false of r69, which ships its own tests/ and tools/. `Copy-Item -Recurse` merges into an
existing directory rather than replacing it, so the repository's suite landed at `tests/tests/`
and both suites ran: 419 collected, 373 passed, 45 failed, against 215 and one suite on r68. The
step was right about the archive it was written for and never asked the archive in front of it.

It closes when the job prints, before it judges anything, the ref it checked out and the digest of
the archive it is about to extract - and fails with a distinct reason, naming what it asked for
and what it got, when it cannot. And when a step copies from the repository into an extracted
package, it copies what the archive lacks, decided from the extraction in front of it and printed
in the log, rather than laying files over a directory whose contents it assumed.

A red that is the absence of a measurement is not evidence that the thing failed. This is
condition 17's family: the truncated suite, the dead box, and the run that never checked out the
bytes it names are one defect wearing three costumes.


## 24. The signed cut does not carry the twelve Windows contract questions

r69's own suite is 26 files under `tests/`, and none of them is `test_windows_contract.py`. So a
Windows run against the signed cut does not run `w01`-`w12` at all. What ran them was the
repository's suite, in the days when it was laid over the archive's - and when that copy was
corrected (condition 23), they went with it: run 52286042620 on 881dc4eb collected 204 tests and
the twelve-question probe reported "the checklist file: .shipped/ocr-engine\tests\test_windows_contract.py
(absent)", "12 items, 0 test(s) named for them", and then, correctly, degraded to a stated absence
instead of an accusation.

The live evidence that this is not a paperwork point is `w07`, condition 20's row. It was red
because it lived in the repository's suite; with the cut's own suite there is no w07 row to be red
at all. A condition cannot be tracked through a row that the subject never runs.

So a Windows verdict on this cut measures what the cut carries, not what the repository asks. That
is the right way round for judging a package and the wrong way round for claiming the twelve
questions are answered.

It closes when the twelve questions are part of the cut's own suite - then a Windows run of the
package can say something about them - or when the repository states, in the job's own output, that
they are asked somewhere else and names where.

We believed the twelve were being checked, and they were being checked somewhere else entirely: in
the repository's suite, against a doubled tree. Correcting the doubling is what made the fact
visible.


## 25. After the merge, the formats and tts packages are main's bytes, and the job says so

This is the checkable half of condition 21, and it settles only that half. 21's own closing
sentence, kept here so the link lives in the file rather than in a reader's memory: "It closes
when one convention is decided - either signed cuts alone, or signed cuts with their signed
records beside them - and both lineages carry it in the same bytes. Deciding which convention is
right is not this repository's call: this condition names the conflict and does not resolve it."
The convention question stays open, and stays not this repository's call.

The OCR cut has no business deciding the other two engines' lineage, so the requirement is
narrower and it can be measured: after `cut/ocr-r67` is merged with main, the bytes at
`packages/formats-engine.tar.gz` and `packages/tts-engine.zip` are identical to main's bytes at
those paths - formats r63 `1ffed3633cce34520ec938968d044604056522ca8f7d81fcda691d94f75fae45`,
tts r76 `81075726e48f0ad738940b77fa8b121eda510bcfae6d6faed6bbdfa5f845af2c` - and the job's own
output names both paths and both versions. If the branch carries r62 and r75, the merge takes
main's side for those two paths, and the log says so by name rather than leaving a reader to diff.

It closes when that is true and printed. It does not close when one side is edited to look like
the other: a file copied to make two trees agree is a third lineage, not a resolved one.

What this condition does not do: it does not say whether `packages/` should also carry the
`packages/signed/*.json` records, it does not say which lineage is authoritative beyond those two
paths, and it does not amend condition 21.


## Closing evidence, recorded 2026-12-28

Each entry names the run or the artifact it rests on, because a condition closed by a sentence
nobody can follow is worse than an open one.

### 19 - closed, and by the pair of runs the condition asked for

The four rows were red on windows-latest at `b62f3f94` (run 52274679956) and green on Linux. They are
green on windows-latest at r71: run 52313014934 (head `c672920b`, the repository's `ocr-engine/`
measured in place) prints, by name and with their own seconds,
`test_free_text_lives_only_in_the_fields_the_contract_names` 0.7 s,
`test_a_version_change_expires_the_measurements` 0.6 s, `test_an_expired_envelope_says_so` 0.7 s and
`test_the_shipped_manifest_equals_the_generated_one` 0.7 s, all passed, with 0 failed in the suite.
The rows did not get an exemption; their subject changed, so a row that judged the runner now judges
a record that names its own installation. Red on one machine and green on both is the measurement
this condition asked for.

### 20 - the cause is measured; by its own words it does not close

`PermissionError [Errno 13]` on `<tmp>/state/state.json` was not a locked file. `StateStore.__init__`
treats a path that does not exist as a directory, deliberately, so that path IS a directory and
`open(state, "rb")` was opening a directory: `IsADirectoryError` on POSIX, reproduced here, and
`PermissionError [Errno 13]` on Windows - the same mistake reported differently by two filesystems.
The question was corrected on 2026-12-28 (it opens the store's job log and holds it open across a
second job) and passes on windows-latest: 2.85 s in run 52306509390 and 1.64 s in run 52313014934.
On POSIX the corrected question skips, because a POSIX filesystem replaces a file another handle
holds open and the fault cannot be exhibited there.

So the condition's own test - measured on two machines - is not met and cannot be: the fault is
Windows-only by nature, and no second machine can run the question that exhibits it. What is measured
is the cause, on both machines, and a pass where the fault exists. Amending the condition is not
this file's call, and leaving it open while saying why is the honest record until it is decided.

### 22 - half closed

The wrong-value half is closed: `manifest.json` declares `tests_digest`
`4b15e163d1feed47fc24a50d179696f94e7dd4ed30984df2e9505a3b93c1f276` over 27 files, recomputed by
running the archive's own `tools/build_tests_digest.py` inside the extracted r71 tree, and the
regenerated file is byte-identical to the shipped one (`4b3b1e2f`), so the number describes the tree
rather than a value that happened to be written down.

The other half - that the field is declared nowhere - is unchanged: it still occurs zero times in
`CONTRACT.md` and in the gate at 1.4.18. A manifest field nothing requires is a field the next
builder can fill differently and still be right; closing that half is a contract decision and not
this repository's to make.

### 24 - closed

The twelve are part of the cut's own suite. r71's archive carries `tests/test_windows_contract.py`,
sha256 `9c7ea07ea0854bf2ff3b9245a714942cd7dc97a4effe8ef9c064140693c92033`; running the probe against
the extracted archive prints "12 items, 13 test(s) named for them (12 item(s) with a test, 0
without)" and exits 0; and the thirteen passed on windows-latest in runs 52306509390 and 52313014934,
w01 at 0.09 s and w07 at 1.64 s in the second. The condition closes when the twelve are part of the
cut's own suite, which is true of r71 and was not true of any cut before it.


## 26. A gate row is a self-identification pass unless it says where it ran

Measured on 2026-12-28, the first time gate 1.4.18 was pointed at the ocr package on a machine that
is not the installation the package's manifest names.

The same gate, the same bytes, two machines, opposite verdicts. On the Linux box whose identity is
`ce84958725544347766c38b83e389b13bc5c238bc40cd47253fdd9c992545eaa` - the identity the rows in
`ocr_engine/measurements.json` were measured on - it returns PASS: 28 pass, 0 fail, 1 skip, 2 not
applicable, 29 checks. On windows-latest (run 52321907646, conformance job 161818553655, gate 1.4.18
from `conformance/spec.py` and the signed archive in the registry) it returns FAIL: 20 pass, 4 fail,
2 skip, 4 not applicable, 27 checks, with c04_not_applicable, c20_free_text, c26_foreign_table and
c31_shipped_manifest failing and c23_refresh_window failing advisory. Every one of the five names the
same thing: the engine answers differently on a machine that did not measure the rows, and the gate
reads that answer as a violation.

So a gate row in this repository is evidence of conformance only if it also says which machine it was
measured on. `packages/signed/ocr-engine.json` records "these bytes, extracted clean before the run"
and no platform, and nothing in the record says where r69's 28 pass / 0 fail was taken. A row taken on
the measuring installation compares the manifest with the machine that wrote the manifest; a row
taken anywhere else compares it with a reader. Those are different claims and both are worth having,
but a record that does not say which one it holds is a record a reader cannot weigh.

It closes when every gate row names its machine and its scope - one package or the fleet - and no
row is quoted as evidence of conformance without them. Rows already written are not withdrawn: they
are what they are, and each needs the platform added or a note saying it is not recorded.

What this condition does not decide: whether the divergence it found is a gate defect or an engine
defect. c20 and c04 are the contract's own words - CONTRACT.md section 3 closes the free-text list for
the manifest and the capability answer, and c04 requires a null that does not apply to carry a
`not_applicable` entry - so those two are engine defects on any machine. c23 is advisory because the
contract has no paragraph for `expires_at`. c31 is a gate rule with no contract paragraph behind it,
and on this evidence an unmodelled case. That split is recorded in the finding, not resolved here.


## 27. r71 is not contract-conformant on a machine that did not measure it

Recorded 2026-12-28, from run 52321907646 (conformance job 161818553655, gate 1.4.18, the ocr package
alone, windows-latest): 20 pass, 4 fail, 2 skip, 4 not applicable, 27 checks, verdict FAIL.

Amended the same day, because the brief this condition was first written from was corrected. The
first version said the nulls needed `not_applicable` entries and cited section 3 for them. That came
from a single read of the contract, passed on as the fix; a second, independent read put section 6.2
in front of us and it says something larger. So the error belongs to the brief and not to this
condition: what was written was a faithful reading of an instruction that had not been checked twice.
The record names `ce849587...`, and CONTRACT.md section 6.2 says a process that cannot identify its
own binary "has not thereby lost the record's identity", that the rows still carry that installation's
stamp, and that such a process "must not ... write its own inability into the fields that describe
the record". What it may not do is withhold the record's own values or rewrite its expiry; what it
must do is say what it could not establish about itself in the answer's own identity field, as a
token.

The practice that produced the correction, recorded here because it is the reason the condition is
right now and it will be needed again: one reader, one document, produced a confident answer that was
wrong in the direction of the convenient fix, and the only thing that caught it was reading the same
document a second time without telling the second reader what the first had concluded. A second read
that knows the first conclusion checks it; a second read that does not know it checks the document.

Two of the four failures are the contract's own words and are therefore defects in the package, not
in the gate:

- **c20_free_text.** CONTRACT.md section 3, "The free-text list is closed": "Every string in the
  manifest, the capability answer and the run result outside those fields must be a record", and its
  machine-checkable line, "No string of three or more words outside the closed list". On the runner
  the engine answers `manifest.frame_region.values[*].cost.measured_on_note` and the same field on
  every measured row with the sentence "this number was measured on the installation named here, not
  on the one reading this". That is prose outside the list, on any machine.
- **c04_not_applicable, and the deeper finding behind it.** CONTRACT.md section 6.2: the record names
  its machine, so its own values may not be withheld on a foreign host - they are statements about
  that installation and not about this one - and the run's own inability belongs in the answer's
  identity field as a token, not in the record's fields. On the runner
  `capabilities.languages[*].costs[*].cost`, `.tolerance` and `.samples` are null with no entry, and
  the record's expiry is rewritten to the run day. Under 6.2 those values were never licensed to be
  null at all, with or without a `not_applicable` entry; c04 is still right that a null must carry an
  entry, and it is the smaller half of this one.

Both are one fix wearing two names, and the fix is: annotate the run, not the record. CONTRACT.md
section 3 already names the prose half as what a cut does next - "It removes any prose outside the
list in its next cut. OCR's `frame_region` purposes are the known case: they become codes or values."

The other two failures are not defects of the package on this evidence and are not countable in any
row:

- **c23_refresh_window** is in the gate's `ADVISORY` set, and its own docstring says the paragraph
  that would define `refresh_after` "lands with the next contract version, and a red on a rule the
  contract has not written down is a red nobody can act on". It reports and cannot move a verdict.
- **c31_shipped_manifest** is a gate rule with no contract paragraph behind it - CONTRACT.md line 64
  says c31 "is not a clause of it" - and its exclusion list is keyed on a `build_identity_reason` the
  document must declare itself, which is why the foreign case fell through as real differences
  instead of being partitioned out. A partition that depends on the subject declaring its own state
  is worth stating even where it is not a defect in these bytes: it is the gate trusting the engine
  to tell it how to read the engine.

r71 is therefore a cut that is conformant on the installation it was measured on and not conformant
on a machine that reads it. It is not the cut that gets signed. The fix is a new cut that publishes
the record's values unchanged on a foreign host, says what it could not establish about itself as a
token in the answer's identity field, and removes the prose; the machine that proves it is a Windows
run of the gate against that cut, reported check by check.
