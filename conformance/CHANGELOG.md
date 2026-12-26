# Changes an engine has to make

## 1.2.1 — an alternate is a second format, not a second copy

The contract stays 1.2: the slot rule already said an alternate is a second
format of the same file, and this build states the consequence it always had.

**No two alternates in one slot may share a format.** Primary `wav`, alternate
`mp3`, alternate `mp3` again is the original defect wearing a primary: the app
still has two files it cannot choose between. If you ship more than one
alternate, each one is a different format — `wav` primary with `mp3` and `flac`
alternates is fine and is a self-test case, because the rule is not a rule
against convenience.

Nothing else changes for an engine in 1.2.1. The rest of this entry list is the
1.2.0 change, which is still what an engine has to do.


## 1.2.0 — contract v1.2: an output slot, and which file in it to read

The contract moved to 1.2 because `outputs[]` was ambiguous. An engine may ship
the same audio or the same report in more than one format, and that is a
convenience worth keeping; what it may not do is leave an app to guess which file
to read. So a slot is the pair `(kind, language)`, exactly one file in a slot is
marked primary, and any other file there is an alternate format of it.

What an engine has to change:

- **`contract_version` is `"1.2"`.** Still compared as two integers, still
  compared against the version this gate enforces. An engine still declaring
  `"1.1"` — the contract it is coming from — fails c02 by name, and so does one
  still on `"1.0"`.
- **Every output carries `primary`.** A boolean. Exactly one output per
  `(kind, language)` slot is `true`; a slot with none, or with two, fails c16.
- **A second file in a slot is an alternate format.** `primary: false`, and its
  `format` must differ from the primary's. `dub_en.wav` primary plus
  `dub_en.mp3` alternate is exactly what the rule is for; two files that both
  claim to be the slot's audio are not.
- **Every output's kind is one the operation declares** in its `produces`, and it
  is one of the contract's file kinds: text, structured, audio, video,
  subtitles, image.
- **Every output's path is a regular file inside the job's `outputs_dir`**, after
  `realpath` and a case fold, and `size_bytes` is its real size. This is the
  integration layer's own rule in the layer's own order: a file the gate accepts
  and the layer rejects was the disagreement the gate exists to prevent.

### `report` is not a file kind

A file output declared `kind: "report"` is off-contract however the manifest
declares it. `report` is not a file kind, so the app has no renderer for it; the
decision document belongs in the run result's `report`, and the file, if there is
one, is `text` or `structured`. c17 asserts this on its own, because it is not a
slot question: it is an app being handed a file it cannot render.

TTS was off-contract twice on the same run: once for two files in one slot
(`report_en.md` and `report_en.json`, both `kind: report`, nothing marking which
the app should read), and once for calling a file a report at all. The second one
is the one that would have reached a user, because an app rendering a report kind
gets a file it cannot render. Both are now named failures: c16 for the slot, c17
for the kind.

The two pass cases that keep the rule honest: `text` and `structured` from the
same content, and audio in two languages. And `primary_and_alternate`, the case
the rule must not be a rule against: one file primary, a second format beside it.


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
