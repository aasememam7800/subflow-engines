# Changelog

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
  this build's table only when every row in it was measured here.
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
