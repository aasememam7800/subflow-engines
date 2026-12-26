# Changes an engine has to make

## 1.1.0 — contract v1.1: one input shape, and a measured cost has to be measured

The contract moved to 1.1 and the gate moved with it. Nothing else in the
contract changed, and no existing check was loosened: every check that could
fail before can still fail, and each one still has a broken variant in the
archive that proves it.

**`contract_version` is `"1.1"`.** It is still compared as two integers, and it
is still compared against the version this gate enforces. An engine that still
declares `"1.0"` fails c02 by name. The version moved because two things an
engine declares changed shape and meaning: a job's inputs, and what a cost
envelope is allowed to claim.

**A job's `inputs` is a list of `{kind, path}`, and nothing else.** The harness
used to build a mapping for subtitle jobs (`{"subtitles": path}`) and a list for
everything else; the contract now declares one shape, so the gate sends one
shape. What an engine has to do:

- read `inputs` as a list of `{kind, path}` objects;
- refuse a mapping **by name** — a failed result whose `errors` name `inputs`,
  or an exception whose message does, saying inputs must be a list of
  `{kind, path}`. Do not guess which entry the caller meant. An engine that
  quietly accepts both shapes is how a harness and an engine drift apart without
  either of them noticing.

c14 asserts both halves: the shape the harness built, and the engine's refusal.

**A cost envelope that says `basis: "measured"` needs its samples.** An engine
declares `min_samples`; a measured cost envelope must have at least that many
samples behind it. A row carrying a single observation, a median of one and a
spread of zero passes the arithmetic in c06 — the median of one really is that
number — and fails c15 by name, with the field and both counts. A cost the
engine has not measured is fine, as long as the envelope does not claim it was:
`basis` other than `measured` (a policy number, a derived one, a row not yet
measured) is not asked for samples, because the defect is claiming measurement,
not lacking it.

**c11's cross-engine note is recorded as not applicable, with its reason.** The
three engines' surfaces are disjoint by design — dub takes text and produces
audio, transform takes media and produces a decision document, read takes image,
pdf and video and produces text — so no request can reach two of them. The note
now says that, with each engine's declared surface, instead of leaving it as an
open item. The check stays in place for the day an engine gains an overlapping
operation, input kind and format.


## 1.0.8 — `costs[].encodings` is now `costs[].codecs`

One name meant two things: `accepts[].encodings` is the character encodings a
text input may arrive in (a list of strings), and `costs[].encodings` was
whatever each engine thought it meant — a list of output encodings in one, a
per-stream codec object in the other. A field name that carries two meanings
across engines is a contract defect and gets renamed, never tolerated.

What to change in an engine:

- a cost row's `encodings` field is now `codecs`;
- `codecs` is an object of `video`, `audio` and `subtitle` to a codec name or
  null, describing the streams that row's conversion involves;
- where it does not apply, it is `null` with an entry in `not_applicable`
  (`{"field": "costs[0].codecs", "reason": "..."}`);
- a row still carrying `encodings` fails c02 by name, so nothing passes by
  keeping the old field.

`accepts[].encodings` is unchanged: a list of character-encoding names, or null
with a reason for an engine that reads no text.

## 1.0.7 — `accepts[].encodings` and `accepts[].codecs` are typed

`accepts[].encodings` is a list of character encodings. `accepts[].codecs` is an
object of `video`, `audio` and `subtitle` to a codec name or null. Neither is
inferred from the other, and one is not accepted in place of the other.

## 1.0.5 — the archive carries no bytecode

A stale `__pycache__` inside a tarball made an unpacked copy print an older
version than the source it shipped, so a report's header could not be trusted as
evidence of which build ran. `python -m conformance package` now excludes
bytecode, refuses an archive that carries any, and unpacks the result into a
clean directory to compare the printed header with the version it shipped.
Reports from the 1.0.3 and 1.0.4 tarballs carry a header that cannot be trusted.
