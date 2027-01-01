contract_version: 1.5

# CONTRACT 1.5 — the four changes, and the two refusals

## What 1.5 adds

Two refusals, and they are the reason this version exists. An engine refuses a dub
job that names no provider, and answers `provider_not_specified`. It refuses to send
subtitle text to an online service without a recorded consent, and answers
`privacy_consent_required`. A job that names its provider and affirms consent runs
exactly as it did under 1.4.

`tts-engine` is the only engine in the fleet with an online provider, and it marks
that provider `"network": true`. `formats-engine` and `ocr-engine` declare no
network surface - tesseract, ffmpeg and pdfium on one side, no provider at all on the
other - so for them 1.5 is a version bump and a re-sign rather than a behaviour
change.

Conformance gate 1.5.0 judges 1.5: its harness names the provider a manifest marks
`"network": true` and affirms consent on every capability call whose signature takes
it, so the gate exercises the path the app takes rather than one the app cannot.

## The version, in one line

**Every engine declares `contract_version` `"1.5"` in its manifest and in every run
result.** That is the only contract version this document puts into force, and it is
the value a consumer reads for compatibility. There is no separate document version.

**And the package ships this document.** At the package root, named `CONTRACT.md`,
this text verbatim, with `contract_version: 1.5` as its first line. The manifest's
`contract_version` and that line are one fact stated twice, and a package whose two
disagree is a finding, because a reader who opens the document must not be told a
shape the manifest does not claim. A fixed name rather than a manifest field: the
field would let a package point at any file, and the check reads the version line
inside the file either way, so the field would cost three engines a fifth required
field and buy no strength.

The number moves forward, never back: contract 1.3 is what the manifest carries
today, and a package that satisfies more must not tell a consumer it is compatible
with less. The reason is the one already on record for 1.2 to 1.3: a reader that
only knows 1.3 would not know that `name` is an identifier, that `live_volatile` and
`build` exist, or that the free-text list is closed, so a 1.4 package that called
itself 1.3 would be claiming a shape it does not have.

**What that means for the gate.** Conformance gate 1.3.6 judges contract 1.3 and
refuses anything outside the set it was given. A package declaring 1.4, run through
1.3.6 with `--contract-versions 1.3`, fails c02 on membership: the finding reads
"a version told by --contract-versions ... reads (1.3)". That refusal is correct: the gate does not judge a contract it does
not describe. So the version bump and a gate release that judges 1.4 are one change,
and the packages carrying this document are signed by that gate, not by 1.3.6. The
three packages can still be judged by 1.3.6 today, as contract-1.3 packages, and
that run says nothing about this document.

Status: proposed, ruled, ready for the three builders. Nothing in this document is
judged by conformance gate 1.3.6. A green 1.3.6 run means the package satisfies
contract 1.3 as 1.3.6 reads it; it does not mean the package satisfies this
document. The gate cut that carries items 1 and 3 (name and the free-text list) and
item 2 (live) comes after this document lands, and item 4 (build identity) has no
check today: this document proposes the layer's manifest test carry it, and a gate
check later.

This document is the contract text. Where it references another file, that file is
the definition and is not restated here; the hash next to the reference is the
version this document was written against, so the two cannot drift silently.

---

## 1. `name` is an identifier, and the app owns the words

**What changes.** `name` keeps its key and stops being a human-readable label. Its
value becomes an identifier. The words a person reads are the app's, in the app's
language, keyed by that identifier.

**Why.** A contract that forbids engines from carrying words a person reads and then
requires one is not a rule with an exception; it is a rule that is not true. Today
every engine must publish a display name in the language it was written in, and the
app's interface is Arabic.

**The specification.**

| property | rule |
| --- | --- |
| grammar | `^[a-z][a-z0-9]*(-[a-z0-9]+)*$` |
| length | 2 to 40 characters inclusive |
| case | lowercase ASCII only; compared byte-exact, never case-folded, so `tts` and `TTS` are two different strings and the second is refused |
| leading digit | refused: the first character is a lowercase letter |
| separators | single hyphens between segments; no leading, trailing or doubled hyphen; no spaces, underscores, dots or slashes |
| reserved words | refused, because they read as a state or as a gate artefact rather than as an engine: `engine`, `unknown`, `none`, `null`, `true`, `false`, `default`, `conformance`, `fixture` |
| uniqueness | unique within the fleet, which is the set of engines one app build ships (the packages the layer loads for that build), not every engine that exists anywhere. The layer refuses two packages that call themselves the same engine id today; the same refusal must cover `name`, and until it does, a collision inside one app build is invisible to both the gate and the app |
| stability | it is an identity: changing it changes the app's label lookup, so a change is a breaking change and gets a new label entry, not a rename in place |

**What the app does with an identifier it has no label for.** The app keeps a label
table keyed by `name`; this document requires it, and the app is being built against
it. A missing entry renders one app-owned word in the app's
language (the Arabic UI renders «محرك»), never the identifier. The identifier appears
only in diagnostics and reports, never in the interface.

That answer is deliberately chosen so it does not constrain the identifier: because
the fallback never shows the id, the id does not have to be readable, only
unambiguous. Adding a label needs no engine release.

**What an engine that already ships does.** It changes the value in its next cut:
`"TTS Engine"` becomes `tts`, `"Reference fixture engine"` becomes
`reference-fixture-engine`. Until then the app treats the current string as an
opaque key and must not fail on a value that does not match the grammar.

**Machine-checkable.** `name` matches the grammar, is not reserved, and is unique in
the fleet.

---

## 2. `live_volatile` is required, and an empty list is a claim

**What changes.** The manifest carries a required field `live_volatile`: the list of
field paths whose values may differ between `capabilities(live=False)` and
`capabilities(live=True)`. It may be empty, and an empty list is the engine's claim
that `live` changes nothing.

There is no separate `live_effect` field. One mechanism, and an empty set is a claim
that can be tested.

**The definition.** `live-rule.md`, sha256
`0f90db3e74cc00c66dda9180aef0ba091640696be01342ef6865c5f83d993ab6`. That file is
the definition of what `live` is, what may differ, what must not, what counts as
evidence of a live path, and why the check needs a separate network-allowed pass.
It is carried here by reference so there is one text.

**The path syntax.** A path is rooted at `$`, with dots between names and `[n]` for
list positions: `$.providers`, `$.limits.max_parallel`, `$.languages[0]`. A path may
name a subtree, and naming the envelope (`$.limits.max_parallel`) is the recommended
form for a measured value, because it covers the value and its provenance together.

**What the contract states about the check.** The check runs in both directions and
both are findings: a difference outside the declared set, and a path declared
volatile that does not differ between the two answers. A missing or unreadable
`live_volatile` is a finding. A changed number whose provenance did not move with it
is a finding. With the network blocked, `live=True` either fails with a named code or
answers `live: false`; it must not return the snapshot while claiming `live: true`.
`live=False` never touches the network.

**What an engine that already ships does.** It adds the field in its next cut. If it
has no live path, it adds `"live_volatile": []` and thereby claims that live changes
nothing. Absent is not the same as empty: an absent field means the engine has not
declared, and the app must treat it as unknown rather than as "changes nothing".

**Machine-checkable.** The field is present and is a list; every entry is a
`$.`-rooted path that exists in the capability answer; `live` is not listed; the two
answers differ only inside the declared set; every declared path differs.

---

## 3. The free-text list is closed

**What changes.** The fields that may carry free text are a closed list:
`contract-free-text.json`, version 1.1, sha256
`9ade02b8699c41894b734c004cc6dd855c54a412cc14d7dd6bacd25423e868bc`. Every string in
the manifest, the capability answer and the run result outside those fields must be a
record: an identifier, a number, a path, a code or a value from a closed vocabulary.

**Why the list is closed.** An engine that carries a sentence carries copy, and copy
arriving from an engine is in the wrong language for an Arabic interface and outside
the app's control; a list that can grow without a contract change is not a rule, so
the list grows only by changing this contract, with a stated reason per line.

**What a finding means.** The scan flags any string of three or more words outside
the list, unless every token is a unit, a code or a record qualifier. A finding is a
work item, not a verdict, and it is resolved one of two ways before a package is
signed: the string becomes a code or a value, or the field joins the list with a
stated reason, which is a contract change and is reviewed as one.

**What an engine that already ships does.** It removes any prose outside the list in
its next cut. OCR's `frame_region` purposes are the known case: they become codes or
values. The list carries two fields that cannot become codes because shortening them
changes what they assert: `copyright`, a legal statement reproduced verbatim, and
`licence`, the per-model licence attached to a bundled voice or model, which varies
per model and so cannot be a fixed enum in the app.

**How the list grows.** The list is a separately versioned artefact, not part of the
contract version. It carries its own `version` (1.1 today), the contract cites that
version and the file's hash, and the gate carries the list at the version it enforces. An addition bumps the list's version and never the
contract's, for one reason: an addition only permits, so it cannot make an existing
package non-conformant, and tying it to the contract version would force three engine
version bumps and a gate release for a line of data, which is how lists stop being
maintained and prose starts hiding in fields that are already open.

**Machine-checkable.** No string of three or more words outside the closed list,
except strings whose every token is a unit, code or qualifier.

---

## 4. A build identity, derived from the tree

**What changes.** The manifest carries a required field `build`, alongside `version`
and not replacing it, derived at pack time from the tree it packs.

**Why.** `version` is the author's release label and is not an identity. TTS is
`0.4.0` in both r10 and r15; formats is `1.3.2` in both r26 and r28. A consumer
cannot tell two different packages apart from the field it has.

**The specification.**

- `build` is a string of the form `<version>+<12 hex characters>`, for example
  `0.4.0+9f2c1ab73d05`.
- The 12 hex characters are the first 12 of the sha256 over the package's content
  manifest: one line per file, sorted by POSIX path, each line `<sha256>  <path>`,
  over the files the package ships, excluding `__pycache__`, `*.pyc` and `.git`, and
  excluding the manifest file itself, so the value can be computed before the
  manifest is written.
- **Each line ends with a single `\n`, including the last line, and the sha256 is
  over the UTF-8 bytes of that text.** This half of the rule was left implicit once
  and two implementations of it disagreed: one joined with a newline and stopped, the
  other ended every line with one, and the same tree produced two `build` values. The
  sort key is the POSIX path, never the rendered line: sorting the rendered line sorts
  by digest.

**The shipped set, declared.** `shipped_paths` is a required manifest field: a list of
strings, each a path relative to the package root with POSIX separators, sorted
ascending, no duplicates, no leading `./`, no trailing `/`. A directory entry names
every file in the subtree under it; a file entry names that file. `build` is computed
over exactly the files those entries name, and over nothing else.

Two checks follow from that, and both are the check rather than a note:

- a declared path that does not exist in the package is a defect;
- a file in the package that no declared path covers is a defect.

The manifest file itself, `__pycache__`, `*.pyc` and `.git` are not part of the set:
they are excluded from the hash, so they are neither declared nor required to be
covered.

**Why it is required and not optional.** Without the declaration a consumer cannot
verify the identity at all: `build` becomes a number the producer asserts and nobody
recomputes, and item 4 exists so that a consumer can recompute it. A set the consumer
has to guess is a set that differs per consumer, which is how two implementations of
this rule came to disagree about a shipped engine.

**A test vector.** Two files: `a.txt` containing exactly the three bytes `61 0a`, and
`b/c.txt` containing exactly the bytes `62 0a`. Their sha256 values are:

```
87428fc522803d31065e7bce3cf03fe475096631e5e07bbd7a0fde60c4cf25c7  a.txt
0263829989b6fd954f72baaf2fc64bc2e2f01d692d4de72986ea808f6e99813f  b/c.txt
```

The manifest text is those two lines in that order, each ending in `\n` including the
last, so it is 146 bytes and its sha256 is
`3637ddbd6c3126b79c447d967b07e976783abea037e14e545bc9e1d10cf5a9b2`. A package that
ships those two files and calls itself `1.0.0` therefore carries
`build: "1.0.0+3637ddbd6c31"`. An implementation that omits the final `\n` gets
`1.0.0+ab6632ae2867` from the same tree.

The vector exists because two implementations of this rule were measured against each
other and disagreed on a shipped engine. One sorted the rendered lines, which sorts by
digest rather than by path, and omitted the final newline: it fails the vector on both
counts at once. The other got the bytes right and failed on the set, because it walks
the installed directory with a few exclusions instead of the files the package ships,
so anything else in that directory changes its answer. One vector, two failures, two
different causes, and no sentence in the old text that could have settled either.
- No timestamps, no absolute paths, no host names, no build counters: the same tree
  packed twice gives the same `build`, and two different trees never share one.
- The hash is over paths as well as contents, so two packages that ship the same
  files under different paths have different `build` values, and a file moved from
  one path to another is a different build even when nothing inside it changed.
- `version` stays as it is, and stays the release label.

**Which one a consumer reads.** To decide what it has, a consumer reads `build`. To
decide compatibility, it reads `contract_version`. `version` is for people. The app's
record and any cache key use `build`, which is why this exists.

**What an engine that already ships does.** It adds the field at its next pack. Until
then the app records `build: null` and must not use `version` as a cache key.

**Machine-checkable.** `build` is present and matches `<version>+[0-9a-f]{12}`;
`shipped_paths` is present, in the stated form, and every entry exists; every file in
the package is covered by an entry; `build` recomputed over exactly the declared set
equals the value in the manifest; the value differs between two different trees that
carry the same `version`; and the implementation reproduces the test vector above: a
tree holding those two files and nothing else gives `3637ddbd6c31`.

---

## 5. A record an instrument writes is a shipped record

**The rule.** A shipped record may name only what is true everywhere it will be read. A
record produced by an instrument that runs against a package is a shipped record: no
absolute path, no home directory, no hostname, no pid, no run time, no temporary
directory. Where a reader needs to know where something ran, it is printed to the
console and not written into the record.

**Why.** A package that carries such a record refuses its own manifest in the hands of
the reader who runs the check the record tells them to run. That refusal is correct and
avoidable: the bytes changed because the directory changed, and nothing about the package
did. Three components shipped this defect on one day: a mutation record that carried the
tree it ran in, audit and capability tables that carried an absolute binary path, and a
gate record reported as carrying its extraction path. A fourth is what the rule prevents.

**What it means in practice.** The path is a constant such as `<package>`, written where
the path would have gone, and the absolute value goes to the console. Re-running the
instrument in another directory then produces the same bytes, which is the property the
record exists to provide.

**What a run time is, and what it is not.** A run time is the instrument's own clock: the
moment the record was produced, which is the field that makes a record irreproducible. A
timestamp recording when a number was measured is not a run time. It is the provenance of
that number, the contract asks for it in a cost envelope, and a re-run elsewhere produces
a different one because the measurement is different rather than because the record is.
So a `generated_at` at the top level of a shipped record is a run time and goes to the
console; `measured_at` and `recorded_at` beside a number stay.

**Machine-checkable.** A record shipped inside a package contains no absolute path, no
home directory and no temporary directory; the same run from two different directories
produces identical record bytes.

---

## Breaking, and what an engine does in the meantime

| item | breaking? | interim |
| --- | --- | --- |
| 1. `name` as an identifier | yes: every engine changes the value | the app treats any string as an opaque label key and must not fail on a non-conforming value; the finding is known and ruled, not a defect in the signed bytes |
| 2. `live_volatile` | yes: a new required field | absent means not declared; the app treats it as unknown, never as "changes nothing" |
| 3. free-text list closed | breaking for an engine that carries prose; additive otherwise | findings are work items; the app must not render any engine string as copy |
| 4. `build` | yes: a new required field | absent means unidentifiable; the app records `build: null` and does not key a cache on `version` |

None of the four is a reason to unsign a package that is already signed. Each lands
in the engine's next cut, and all four land in the three engines together, because a
contract edit that lands in one engine and not the other two is three meanings again.

## What this document does not change

- The inputs shape, `state.files`, and the `min_samples` floor: the gate already
  carries them (c14, c08, c15), and they are unchanged here.
- Whether a package ships `manifest.json`: that is the layer's test, not this
  document's, and it is where `build` must also appear so the file and the served
  manifest cannot disagree.

## One line per item, for each builder

0. `contract_version` becomes `"1.5"` in the manifest and in every run result.
1. `name` is an identifier: `^[a-z][a-z0-9]*(-[a-z0-9]+)*$`, 2 to 40 characters, not a
   reserved word, unique in the fleet; the app owns the words and never renders the id.
2. `live_volatile` is required and may be empty; empty is the claim that live changes
   nothing; the check fails both for a difference outside the set and for a declared
   path that never differs.
3. Only the fields in `contract-free-text.json` may carry free text; anything else is
   a record, and a three-word prose string outside the list is a work item.
4. `build` is `<version>+<12 hex>` over the packed tree, required alongside `version`,
   and `shipped_paths` is the required list of files it is computed over; every line of
   the manifest text ends in `\n` including the last; check your implementation against
   the test vector before you ship it. Consumers read `build` to know what they have and
   `contract_version` for compatibility.
5. A record your instrument writes into a package names no absolute path, no home
   directory, no hostname, no pid, no run time and no temporary directory; write the
   package root as a constant and print the real one to the console.
