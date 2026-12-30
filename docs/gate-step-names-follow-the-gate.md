# The gate steps are named for the gate they run

2026-12-30. Two step names in the gate job still said 1.4.5 after the required context
moved to 1.4.9, while both steps ran 1.4.9. This is the record of the rename, and of what
it deliberately left alone.

## What was wrong

The rename that moved the job to 1.4.9 (`docs/gate-context-moves-to-1.4.9.md`) changed
the job's own name, its archive and its unpack step. Two steps inside it kept the old
version in their names:

- `Give gate 1.4.5 the shipped artefacts, not the trees`
- `Run gate 1.4.5 against the engines in this repository`

Both run 1.4.9 now. A person reading a red run would look at the wrong gate version, and
would go looking for an archive the job never opens. Worse, the `always()` comment above
the first of them said the self-test "is a flaky check on the frozen 1.4.5 cut", which
would teach a reader to excuse a red self-test that is now a real one.

## What changed

- The two step names say 1.4.9.
- Their entries in `.github/scripts/expected-steps.json` are renamed with them. The guard
  compares workflow steps to the list by name, so a rename that moves one and not the
  other turns the guard red for a step it no longer finds.
- The `always()` comment now records what that coin flip was, and that the self-test this
  job runs is 1.4.9's, whose `c19d` variant steps a counter instead of reading a clock.
  Verified in the archive rather than assumed: the 1.4.9 tarball's
  `conformance/fixtures/reference/fixture_engine/engine.py` increments `self._stamp` and
  says in a comment that a clock cannot promise a change on `nt`.

## What did not change

No step added or removed, no condition changed, no path, argument or command changed.
`always()` on the first step stays, so the measurement still runs when a step above goes
red. The internal names `g145-subjects` and `g145-stage` keep their old spelling on
purpose: they are directories the job creates, and renaming them would be a change to
what the job does rather than to what it is called.

## What was checked

- All 113 step names across the 15 jobs against `expected-steps.json`. Every
  `Set up Python 3.11 (64-bit)` step is `python-version: '3.11'`, and no other step name
  carries a version at all.
- Every remaining `1.4.5` in the tree is historical prose that stays true: the unpack
  step's note on why the context moved, the ocr-remeasure comments on what 1.4.5's `c06`
  found, the layer-flag note, and the `FLAKED` message in `selftest_label.py`.

## Left alone here, and decided the same day

`selftest_label.py` still classified a `c19d`-only self-test failure as `FLAKED` when
this rename landed, and printed "that is a flake in the frozen 1.4.5 cut". That was a
decision about what the labeller should say for this cut, not a rename, so it was left
alone here. It was decided the same day and is recorded in
`docs/the-labeller-has-no-flake-verdict.md`: the verdict is gone, and a `c19d`-only
failure is a finding.
