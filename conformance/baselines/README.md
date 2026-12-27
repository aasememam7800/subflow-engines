# Baselines the gate compares a cut against

Each file here is a number a check compares a cut against, with the tool that made it and
the digest of that tool. The digest is part of the baseline: a number is only comparable
with a number the same tool produced, so a tool whose bytes changed needs a new baseline
rather than a new reading of the old one.

## handlers.json

The handler sweep, pinned on formats r48: surface 43, narrow 30, gap 13, from
swallow_sweep-1210430f.py at sha256 f2ce4fff...

The rule, and it is the whole reason all three numbers are pinned rather than one:

  a rise in surface or in gap is a finding; a change in narrow alone is not.

The narrow count is the handlers that return or pass on a caught error. The gap set is the
handlers that can complete without raising and are not narrow - and that is where the
handlers that hurt actually live on formats: api.py:115 resets the measurements table and
falls through to Assign, audit.py:811 digests the literal b"unreadable" as an Expr,
ffmpeg.py:70 falls back to stat:size:mtime inside a Try, api.py:1256 returns a lock claim
with no file through an If. A gate that watched only the narrow number could see it fall
while a handler moved from narrow into gap: worse, and it would read as an improvement.

c27_swallow_handlers is advisory and says "the handler sweep tool is not wired" by name
until the tool is in this directory with its digest pinned. When it lands, the check runs
it, refuses a tool whose digest differs from the pin, and gates on surface and gap.
