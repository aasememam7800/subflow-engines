# Engine notes

Findings that the next cut has to read before it is cut. Each one is a defect that
shipped, what made it invisible, and the rule that closes it.

## A signed cut the repository cannot rebuild is not reproducible

2026-12-27, while bringing ocr r68's suite to Windows.

`packages/ocr-engine.tar.gz` is ocr r68 (sha256 `b62f3f94...`, build `1.0.0+8322c2dc844c`,
106 shipped files). The repository's `ocr-engine/ocr_engine/` package was **r52's dev tree**,
landed by `b97beaa` with the dev tree's own digest `025b5b52...` over 33,658,260 B, and never
advanced afterwards. Compared byte for byte against the signed archive's package on 2026-12-27:
24 files, 17 identical, 7 differing, 1356 differing lines - `const.py`, `docs.py`,
`engine.py`, `measurements.json`, `measurements.py`, `pipeline.py`, `tesseract.py`. Sixteen
cuts of drift, and the repository could not produce the bytes that were signed.

The symptom was loud and misleading: `identity.py` was absent, the delivered test tree could
not import `ocr_engine.identity`, and collection stopped. Fixing only that file made the
ImportError go away while six other modules still disagreed with the archive - a tree that
could pass a suite having never run the code that was signed. **The missing module is the
symptom; the defect is that the cut was signed from a tree the repository did not hold.**

From the next cut, no archive is signed before its source is committed and the source folder
is proven equal to the archive.

Why no check saw it: `.github/scripts/assert_packages_are_the_signed_cuts.py` compares
`packages/` against `packages/signed/`. Nothing compares those archives against the source
folders the engine jobs execute, and the ocr job ran `working-directory: ocr-engine`, so its
suite never executed a signed cut's package code.

The cleanest statement of it is one gate against two trees, from the gate reviewer's re-runs
on 2026-12-27 with the repository's own gate, 1.4.17 sha256 `80b99233...`:

- against the repository's own archive, `packages/ocr-engine.tar.gz` at `b62f3f94...`,
  unpacked: **PASS**, 28 pass / 0 fail / 1 skip / 2 not applicable over 29 checks, identical
  to the signature;
- against the repository's `ocr-engine/` folder: **FAIL**, 22 pass / 7 fail / 1 skip /
  1 not applicable over 30 checks, with c25 reporting "7 of 7 rows judged as current,
  0 stamped, 0 compared: there is no printed host to compare against".

Same gate, same day, same engine named in both. The archive passes, the folder fails, and the
folder is what the Windows job was running.

What has to be true from the next cut on:

1. A signed cut lands in its engine folder in the same commit as its signature, and the folder
   is proved equal to the archive by a machine - `diff` against the extracted archive, zero
   differing lines - not by reading. `tests_digest.json` is packer metadata and exists only in
   the archive.
2. A check that the source folder each engine job executes equals the signed archive's package,
   not only `packages/` against `packages/signed/`. This is a 1.4.18 release condition.
3. Every engine job prints, next to the commit it tested, the path of the test tree it ran and
   whether that tree came from the archive or from the repository. Where both exist, the
   packages job compares them.
4. A job whose suite runs the repository's copy is testing the repository. Saying "this cut's
   suite passed on Windows" is only true of the bytes that job actually imported.

## The fleet ships three contract texts, and the current one is in this repository

2026-12-27, from the c28 finding in the conformance job on run 52120602182. The gate reads the
three packages, so this comparison is between archives and not between folders.

| what | contract_text | body | sections it carries |
| --- | --- | --- | --- |
| `packages/formats-engine.tar.gz`, r62 | `9c9a26d8e9a9` | 338 lines | 1-5 |
| `packages/ocr-engine.tar.gz`, r68 | `cb9d5dec5674` | 390 lines | 1-6, section 6 in its first draft |
| `packages/tts-engine.zip`, r75 | `ac94e9d540d9` | 423 lines | 1-6, plus R22-R25 restating section 6 |
| `formats-engine/CONTRACT.md` in this repository | `b9f937eb8a40` | 517 lines | 1-8 |

Each archive declares the digest of its own body, so each is internally consistent. They
disagree with each other.

Subject and counts, so this is not a number without one. The repository's conformance job on
run 52120602182 judged the three signed archives - formats r62 `9a1b8117...` (43 files), tts r75
`628bb450...` (92 files), ocr r68 `b62f3f94...` (107 files), each digest checked against
`packages/EXPECTED.json` before it was unpacked - with the repository's own gate: version 1.4.17,
archive sha256 `80b99233...`, the same gate archive the signature names. Its verdict line, as
printed, was:

    verdict: FAIL   pass 72  fail 6  skip 7  absent 0  not applicable 7   advisory 1   (86 checks against the engine, 7 not applicable)

That line closes once its parts are named: the gate computes the total as pass + fail + skip +
advisory (model.py, `engine_checks`), so 72 + 6 + 7 + 0 + 1 = 86 exactly. The defect is wording,
not counting - the advisory count prints last without being named as one of the terms, and the
"absent" and "not applicable" terms print between the parts without saying they are outside the
total, so a reader who adds the visible numbers gets 85. It is a 1.4.18 condition with its own
closing event: the line names its parts and a self-test asserts that they sum.

The six, by check and package: c28 on formats-engine, c28 on tts, and on ocr
c04_not_applicable, c20_free_text, c26_foreign_table and c28. c23_refresh_window failed on ocr
too and is advisory, so it does not move the verdict.

A reviewer's own fleet run on the same three archive digests printed a different verdict: 83
pass / 3 fail / 4 skip / 3 not applicable, with only c28 failing on each engine, and ocr alone
PASS 28/0/1/2 with c04, c20 and c26 all passing.

The difference is the environment, and the job's own log says which part of it. Its c26 finding
reads: "expected a cost for a row this machine measured; found the table row is stamped with
this machine's identity (ce84958725544347766c38b83e389b13bc5c238bc40cd47253fdd9c992545eaa) and
the answer publishes it as not_measured_here (constructed from the engine's own pointer at
'ocr_engine/measurements.json')". That stamp is r68's own identity, so the gate read r68's
table. What differed is the ANSWERED document: the manifest the engine answered declares
`binary_missing` at `measurement_table.build_identity_reason` where the shipped one has
`<absent>`, and that one change rewrites the answered `expires_at` (2026-12-27 against a shipped
2027-03-27), adds the `measured_on_note` sentence the shipped document does not carry, and turns
the costs into `not_measured_here`. The path is deliberate in the gate: c31's own docstring says
"To exercise the foreign-machine path, run the engine with its measured binary off PATH (for
ocr, run the gate with PATH stripped of tesseract): the engine then answers for a foreign row".

So the six are the runner's environment rather than the bytes. c28 is the fleet's three texts
and is real on any machine; the four ocr failures follow from an answered document produced
with the engine's measured binary off PATH, and they do not say anything about r68's archive.

What that leaves open is a contract question rather than a runner one, and the next cut has to
answer it: 6.2 says an engine that cannot name the machine must publish no cost row as
`current`, which is what ocr did, and c26 fails it for not publishing a cost for a row stamped
as its own. When the table is stamped and the binary is missing, the two rules point opposite
ways, and the body has to say which wins - otherwise no ocr run can be green on a machine where
the engine cannot identify its tesseract.

A run handed one package cannot compare a fleet, and the check says so instead of passing: that
is why the signature's PASS (28 pass / 0 fail / 1 skip / 2 not applicable over 29 checks
against r68 alone) does not contradict this, and why the fleet defect needs a run that holds
all three.

The most complete text is the fourth row, and it is in this repository rather than in any archive:

- It carries sections 1-6, and its section 6 is the later draft of the section ocr ships: 78
  differing lines, every one of them an addition. 6.3 gains "a row may only exist for a target
  the entry point accepts" and "a published cost must cite the row it came from, and the
  citation is what makes it attributable" - the correction commit `e2fdab5` records as "the
  sentence I added was wrong". It also carries 6.5, which names its own checker.
- It adds 7, "an archive carries what its claims need, or the record does not make the claim" -
  the rule this repository's drift violated - and 8, "what a green run establishes, and what it
  does not", which is the rule a suite run on a dev tree violates.
- The tts text's extra section restates section 6 as R22-R25, and its R25 example is a fact
  about tts ("c26 reached six artefacts on tts"). That makes it commentary, not fleet text.

The gate reviewer has since refused `b9f937eb8a40` as it stands, on four grounds with five
named amendments. So no text is adopted: the most complete one is not yet acceptable, and none
of the three shipped ones is complete. Nothing is edited toward any of them until the
amendments land and the reviewer rules again. What the fleet needs is one text shipped verbatim
by all three; what it has is three, and a fourth that is the best candidate and is not yet
good enough.

For completeness, the repository's own `ocr-engine/CONTRACT.md` carries `contract_version: 1.4`
and no `contract_text` line at all - it would fail c28 on that ground alone if it were ever the
document a package shipped.

## An instrument that can be silenced by the thing it diagnoses is not an instrument

2026-12-28, measuring the twelve Windows questions against the ocr r70 package.

Three attempts to find out where w01 hangs each reported that something happened and never said
what. `Start-Process -ArgumentList @('-c', $code, ...)` re-tokenises its list, so python received
`-c import` and raised SyntaxError in 0 s. `pytest --faulthandler-timeout=300` exits 4 on pytest 8,
which removed the option, and the step's only output was its own elapsed line. And
`faulthandler.dump_traceback_later(..., exit=True)` writes to sys.stderr, which pytest captures, so
a 300-second run that did fire its bound produced a log with an elapsed time and no stack.

One shape, three times: the instrument was silenced by the thing it was diagnosing, and each time
the absence read like a result. The rule is two lines:

- Before trusting any negative, an absence, or a silence from an instrument, run it against a case
  known to be positive. An instrument that has never been shown to speak is a comment.
- Prefer an artifact that exists on disk to anything that must survive a stream. A bound that fires
  and leaves no evidence is worse than no bound, because it looks like a result: the driver now
  opens the stack file itself and the step prints that file whatever the exit code is.

The same shape was found the same day outside this repository, where a fetch tool that strips HTML
comments reported "nothing found" across forty-six records; the fix there was to fetch one known
positive through the same channel before believing any of the forty-six negatives.

Same family, one step further: an instrument that reports nothing because it never returned. w01
drives a scratch directory that cannot be made with a deny-write ACE on the folder, and on
windows-latest the OS's own existence check of that folder does not fail, it never returns - the
stack at a 180-second bound was `genericpath.isdir` line 145, called from `tempfile.mkdtemp` line
391, from `workdir.py:21` in `work_directory`. The question therefore could not be answered by any
engine on that runner, correct or not, and the engine's `StateUnwritableError` handler was never
reached: a handler cannot catch a syscall that does not come back. The drive was abandoned and
replaced by a file where the parent directory would be, which fails fast and deterministically on
every machine. The ACE knowledge is kept in w01's docstring with the frames, because a condition
that was measured and abandoned should not have to be rediscovered.

## A run that ended failure, and a row that said it was still open

r74's row in `packages/EXPECTED.json` carries this sentence, written at 20:26 on 2026-12-28 and
signed by the reviewer at 20:28:

> The run is still open on formats-engine (job 161935168832), which is a different engine and the
> hang recorded as issue #6: the ocr measurement is concluded and the run's remaining openness is
> formats, not this engine.

That sentence was true when it was written and it is not true now. Run 52354950506 ended at
19:06:16Z, which is 21:06 in Egypt, with conclusion **failure**. The formats-engine job
161935168832 completed **success** at 19:05:55Z after 50 minutes 39 seconds, so the hang in #6 did
not recur on this run: what looked like a hang at 20:26 was a job that had another 40 minutes to
go. The failures are:

- `engine-link` (required), job 161935168487: the formats cost-row assertion in issue #7.
- `report` (required), job 161965662213: `check_expected_steps.py`, because six steps the workflow
  defines are in no `expected-steps.json` list. Two of the six are the steps added to the
  conformance job that same evening - the tesseract install and the permanent diagnostic - so the
  run was red partly because of the two changes that made the row worth writing.
- `conformance-gate-1.4.5` (advisory): red by construction while the packages are cut for 1.4,
  which the report row itself says.

The row is not edited, and that is deliberate. A signed entry whose sentence changes afterwards
makes every other sentence in it open to the same question, and the signature is worth something
because what it covered cannot change. So the row stays as it was, wrong about the run's ending and
right about everything the measurement itself rests on, and this note is the correction that points
at it: the ocr job succeeded, the gate's verdict stands, and the run's colour is two other jobs.

The lesson is the one already written above, in a new place: "still open" is a statement about the
present tense, and a report that makes one is making a measurement with a timestamp. What the row
should have said is what it could have known - the ocr job finished at 18:24:53Z, and whether
formats finishes is a fact about a run, not about these bytes.
