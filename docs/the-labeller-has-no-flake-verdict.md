# The labeller has no flake verdict

2026-12-30. `selftest_label.py` could call a red self-test `FLAKED` when the only failing
case was `c19d`, and print that it was "a flake in the frozen 1.4.5 cut, not a gate
finding". That verdict is gone.

## Why

It was written for a real defect. The frozen 1.4.5 cut's `c19d` case read a wall clock
twice and expected the two readings to differ; on a fast runner both landed in the same
15.6 ms tick, and the case failed about two runs in three (`docs/gate-context-moves-to-
1.4.9.md` has the tally). The required context now runs 1.4.9, whose `c19d` variant steps
a counter instead of reading a clock - checked in the archive, not assumed:
`conformance/fixtures/reference/fixture_engine/engine.py` increments `self._stamp`.

So on the gate this job runs, a `c19d`-only failure is a finding. A verdict that names a
cause the labeller cannot see is the program deciding "this one does not count" on
evidence it does not have, which is the same defect as a row that states a measurement it
never made. The job did still exit 1 on that verdict - nothing passed silently - but the
sentence next to it said the opposite of what the red meant.

## What changed

- `selftest_label.py`: the `FLAKED` branch and the `FLAKY_CASE` constant are gone.
  `FAILED` now names every case whose `ok` column says `NO`, whatever the case is.
- `test_selftest_label.py`: the test that asserted `FLAKED` now asserts `FAILED`, names
  `c19d`, and asserts the sentence never says "flake"; the two-case test now expects both
  cases named; a new test drives every fixture through the labeller and asserts no outcome
  is ever labelled a flake.
- `windows.yml`, step "Say what the self-test result means": the `if ($verdict -eq
  'FLAKED')` warning path is removed. Every non-zero self-test now reaches the same
  `Write-Error` and `exit 1`.
- `windows.yml`, step "Drive the self-test labeller with synthetic outcomes": it now also
  runs the program itself on two synthetic tables - a green one and a `c19d`-only one - and
  fails if the `c19d` one is not `FAILED`, or if either output says "flake". The run's log
  then shows the behaviour rather than only the test's assertion about it.
- `windows.yml`, "Print each package's build identity": its `always()` was justified
  partly by the `c19d` wall clock having been seen both red and green. That clause is
  gone; the rest of the reason (a measured identity is worth having even when the step
  above is green) stands.

## What else consumed the verdict

Grepped `FLAKED`, `FLAKY_CASE` and `c19d` across every `.py`, `.yml`, `.json` and `.md`
outside `conformance/`. The code consumers were the labeller, its test, one workflow
condition, and three comments in `windows.yml` - all above. The only other place was
`README.md`'s evidence table, in two rows:

- "gate 1.4.5 self-test" said, in the present tense, that the step prints `selftest
  verdict: FLAKED` and a `##[warning]`. It now says the label was there for a while and is
  gone, and points here. The row's evidence - the run ids, the red/green tally - is
  untouched.
- "the labeller's four labels, on the runner" recorded PASSED and FLAKED seen, FAILED and
  UNREADABLE never, against labeller `911842b`. That observation stays true of that build,
  and the row now says `FLAKED` no longer exists, so there are three labels.

No workflow condition other than the one above, no summary line, no other test.

## If it flakes on 1.4.9

That would be a real fact, and it gets a row with the run ids and the frequency, and then
the flake gets fixed. Which is what should have happened to 1.4.5, rather than a label
saying the failure did not count.
