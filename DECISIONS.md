# Decisions

Every decision this work took, dated, with the reasoning that produced it. The point of
the file is that a decision lives where the code lives rather than in a message somebody
has to remember.

## 2026-12-31 - the 1.4.9 required context asserts an exact finding set, not a verdict

**Decision.** `conformance-gate-1.4.9` runs gate 1.4.9 against the last cuts that gate was
signed for - formats r63, tts r76, ocr r69, with the layer from the same pinned commit
(`c38f71166bd548a032a83fa4f1b1252fa8bf0207`) - and asserts that it finds exactly the
findings recorded in `.github/scripts/expected-gate-1-4-9.json` and no others. The record
still says FAIL. The four findings are named. Nothing claims the cuts pass.

**Why not retire it.** The 1.4 cuts are what people are running. Retiring the job throws
away the only thing that knows their state, and leaves a required set with a member that
can never be green - which is a gate people learn to route around, and a routed-around
gate is worse than no gate.

**Why this is stricter than what it replaces, not looser.** Before, the context said
"these cuts conform" and the answer was a permanent no, which carries no information.
Now it says "these cuts fail in exactly these four ways", which is a claim that can be
true, can be checked, and goes red the moment it stops being true - in either direction:
a finding that disappears means someone fixed the cut or loosened the gate, and a finding
that appears means the 1.4 subject moved and nobody said so. Both deserve a person
looking. A check that can only fail is not a check.

**What this green covers, and what it does not.** It covers the signed 1.4 cuts against
the layer they were made for. It says nothing about the 1.5 layer: that layer has its own
gate, `conformance`, which runs gate 1.5.0 against the current fleet and is required
separately. A 1.4 gate judging 1.4 cuts against a 1.5 declaration would be a test of a
combination that never shipped, which is why the layer comes from the pinned commit and
not from the working tree.

**The findings, classified.** Two are defects in the signed cut, two are limits of the
gate on this platform. Only the defects belong in the queue as rows; a row that sends
someone to fix a cut for something the gate cannot judge is worse than no row.

- `ocr c04_not_applicable` - **defect in the cut.** `cost`, `tolerance` and `samples` are
  null on every language's `costs[0]` with no `not_applicable {field, reason}` entry in
  the same document, so a reader is told nothing about why the number is not there.
- `ocr c20_free_text` - **defect in the cut.** Sentences in fields the free-text list does
  not name, e.g. `manifest.frame_region.values[0].cost.unit` holding `'ms per 10 s ...'`
  and `capabilities.languages[N].quality.measured_on_note` holding prose. A field outside
  the list is a record, and prose in it is a work item.
- `tts c05_manifest_from_code` - **limit of the gate.** The served manifest's
  `build_identity` records the digests of the binaries as built on the machine that cut
  it, so a manifest regenerated on any other machine differs in
  `build_identity.binaries[*].sha256` and `build_identity.identity`. No cut can pass this
  check anywhere but on the machine that made it; the gate is what needs the note.
**c21, and a claim of mine that did not survive.** Gate 1.4.9 recomputed
`1.0.0+29be41d3d848` for the r69 archive on Windows where that archive's own manifest says
`1.0.0+fe5e13c16934`, and the same archive recomputed to `fe5e13c16934` on Linux. I read
that as a build id that depends on the machine and said so, including in a report to main
that produced a queue row. It does not reproduce: the ocr manifest committed at
`1.0.0+0b21f3ec3998` described a tree that produced `1.0.0+7eee4eeef419` here AND on the
Windows runner, from the same bytes - the cause was my ordering, regenerating the manifest
before editing a shipped test rather than after. A consistent tree gives one build id on
both platforms.

**Settled, and the platform was never in it.** The r69 pair is not an extraction
difference and not an unstable id function: it is two exclusion rules that disagree about
one file. r69 shipped `corpus/manifest.json`. The engine's `build_id` skips `manifest.json`
at the package root only, so it counted that file - 241 files, `fe5e13c16934`, the value the
archive's own manifest declares. The gate's `package_files` skips `manifest.json` by name at
any depth, so it dropped the same file - 240 files, `29be41d3d848`. Running the gate's rule
over the archive extracted on Linux answers `1.0.0+29be41d3d848`, the exact value the
Windows job printed, with no Windows involved. Nothing about the harness's platform is
implicated, and the diff I said would settle it does settle it: the two sets differ by that
one name and by nothing else.

The contract is on the engine's side: the build's exclusion set skips the manifest file at
the package root only, and a `manifest.json` in a subdirectory is a shipped file that
counts. So the gate drops a shipped file from the hash **and** from the coverage check,
which is how a nested `manifest.json` ships unhashed and unflagged. `02f756e` renamed the
file to `corpus/sources.json`, which takes the collision out of the cut without touching
either rule; the gate's rule is still what it was. No cut in the fleet ships a nested
`manifest.json` today, so no id changes under either rule, and this is a row for the gate
rather than a hotfix: correcting it means rebuilding the pinned archive and re-signing the
layer that carries it.

- `ocr c21_build_identity` - **a defect in the gate, not in the cut.** Gate 1.4.9
  recomputed `1.0.0+29be41d3d848` where the archive's own manifest says
  `1.0.0+fe5e13c16934`. The difference is one file: `corpus/manifest.json`, counted by the
  engine's root-only rule and dropped by the gate's by-name-anywhere rule, which the
  contract does not allow. The gate's rule over the same extraction on Linux answers
  `29be41d3d848`, so the archive is consistent with itself and the gate is what differs.
  r69 is superseded by r76 (`1.0.0+7eee4eeef419`), which ships no nested manifest and
  agrees under both rules.

**The refusal this replaced, kept because it was the gate working.** Before the subject
was pinned, the job handed gate 1.4.9 the working tree's layer, which declares 1.5, and
the gate answered:

    GATE ERROR: the runtime is ahead of the gate: it reads ['1.5', '1.4', '1.3'] and
    implements 1.5, and this gate implements 1.4; nothing it passes is what the app will run

That is the sentence the other guards should be writing: it named what it reads, what it
implements, and why nothing it passed would be what the app runs. It refused rather than
producing a green from the wrong tree.

**A change that moves a pinned literal costs a run in every engine that pins it.**
`packages/EXPECTED.json` records each cut's build id, and so does every place that quotes a
cut: `README.md`, the gate's expected finding set, the tests that compare a package against
its own record. When a change moves a build id - and any shipped source does - the literal
moves with it, and the engines that pin it go red one at a time. That happened on the 1.5
contract change: tts, then ocr, then formats, three jobs and three runs, each found by the
next red rather than by looking.

The rule that comes out of it: before pushing a change that moves a build id, grep every
engine and every record for the old literal, and treat each hit as a decision - a record
that describes the cut is updated by the cut, and a test that pins a literal is a place the
next person will be surprised. The grep is cheaper than the three runs, and it is the only
part of this that a person can do once instead of three times.

**Two required contexts judged ocr differently, and the newer one was the weaker.**
`conformance-gate-1.4.9` installs the tesseract the ocr table was measured with and asserts
it against the table's `binary_sha256` and version. Its comment says why, in advance: with
no tesseract the installation identity is null, every ocr cost row is withheld, and the
package "passes on an exemption instead of on its numbers". The `conformance` job, which is
the context that judges the current fleet under 1.5.1, had no such step. So the gate that
judges what ships judged ocr with no tesseract at all: `c04_not_applicable` and
`c06` passed there because every `costs[N]` declared itself `not_measured_here` and said
so, not because the numbers were read.

The exemption was honest and it was never the end state. `02f756e`'s withheld-shape fix is
doing real work - it is the reason a withheld row now explains itself instead of failing on
an unexplained null - but it holds up a gate that cannot see the numbers, and those are two
different facts that must not be read as one. The fix is the same install and the same
assertion in the fleet gate, against the same table, so a choco build that moves is a loud
failure on the job that judges what ships rather than a quiet null inside it.

**Order of regeneration: the baseline first, the manifest last.** The mutation baseline
is a shipped source. The packer hashes what is in the tree when it runs, so a manifest
written before the baseline is a manifest that describes a tree that no longer exists: the
archive then declares one id and recomputes to another, and the gate reports a build
identity mismatch that names the wrong thing. Baseline first, manifest last. It is the same
trap as editing any shipped file after the manifest, with the extra sting that the file
being edited is the record the mutation check reads, so the mistake is invisible in the
diff that made it.

**A hole found on the way, for anywhere else that fetches by commit.**
`git fetch --depth=1 origin c38f711` fails with `fatal: couldn't find remote ref
c38f711`, because a short sha is not a ref - and it fails in a way that reads as "the
commit is not there" when the commit is fine. The full object name is what the fetch
needs.
