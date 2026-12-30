# The required gate context moves to 1.4.9

2026-12-30. This is a record of one decision and the numbers that decided it, so the
next person to ask "why does the required context run 1.4.9 when the archives go up to
1.4.9 and the old one is still here" has an answer that is not a shrug.

## What was wrong

The `conformance-gate-1.4.5` job ran the frozen 1.4.5 archive. Its own self-test has a
case, `c19d-timestamp-drifts-between-calls`, that reads a wall clock twice and expects
the two readings to differ. On a fast runner both readings land in the same 15.6 ms
tick, the case fires one finding instead of two, and the job exits 1 before it can
report - even though the gate's verdict in that same job is PASS.

It is not a rare edge. Across nine attempts on the branch that became #9 it failed six
times and landed three. The first push to `main` after that merge went red on it, with
every other job green.

## The two routes

**Route A, re-cut 1.4.5.** Edit the fixture so the timestamp drifts by call count
rather than by clock, rebuild `conformance/gate-1.4.5/conformance-gate-1.4.5.tar.gz`,
write the new sha256 into `conformance/GATE-1.4.5.txt`, prove it with repeated selftest
runs. About an hour. It leaves a new archive that is unsigned until someone signs it,
and `conformance/GATE-ARCHIVE.txt` says the signature, not the hash, is what establishes
authenticity.

**Route B, point the required context at 1.4.9.** The repository already carries signed
archives for 1.4.6 through 1.4.9 in `conformance/gate-archive/`. The tree in
`conformance/` is the 1.4.9 tree, and its fixture already increments a counter instead of
reading a clock, with a comment saying exactly why. So this route needs no fixture code:
the job unpacks the 1.4.9 archive, verifies it against the sha256 `GATE-ARCHIVE.txt`
already names, and the job is renamed so its name does not lie. Twenty to thirty minutes
of workflow edits, nothing left unsigned.

## The number that decided it

1.4.9 adds exactly three checks over 1.4.5: `c22_measurement_dates`,
`c23_refresh_window`, `c24_not_applicable_path`. Everything else is the same 21.

The engines pass all three. Run against the shipped archives the 1.4.9 tree reports
`verdict: PASS pass 66 fail 0 skip 3 absent 0 not applicable 3 (69 checks against the
engine, 3 not applicable)`, with c22, c23 and c24 each PASS and c24 judging 16
`not_applicable` entries with none naming a path that document publishes a value at. On
Windows the repository's own `conformance` job runs that same tree and was green on
`main`, so this is not only a local answer.

Route B was taken on that basis: no new reds, nothing unsigned, and the flake's cause is
already fixed upstream.

## What changed, and what deliberately did not

- The job is `conformance_gate_149`, named `conformance-gate-1.4.9 (required, offline)`,
  and unpacks `conformance/gate-archive/conformance-gate-1.4.9.tar-11c1ebde-d9cd1487.gz`
  after checking it against the sha256 in `GATE-ARCHIVE.txt`.
- `expected-steps.json` and the floor list in `check_expected_steps.py` name the new job.
- The branch protection rule's required context follows the job name.
- **`conformance/gate-1.4.5/` and `conformance/GATE-1.4.5.txt` stay in the tree.** This
  changed which gate the job runs, not what the repository keeps. The old cut is the
  evidence for every number recorded against it, and deleting it would erase that.

## Also measured, and worth keeping

The formats suite's own timing line, across four runs: 1871 s, 1988 s, 2268 s of test
time, and 38m14s wall on `main`. Its 30-minute cap was killing it with minutes to spare
on a good night and by eight minutes on a slow one. It is 60 now. That is not generosity;
it is the smallest round number that holds.
