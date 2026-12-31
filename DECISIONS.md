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

So the r69 pair is unexplained rather than evidence of an unstable id function. The likely
explanation is that the gate's extraction changes what it hashes on Windows - an extra
file, a line ending, a path - but that is a hypothesis, and the thing that would settle it
is a diff of the extracted tree against the archive's declared set on both platforms. Until
someone does that, c21 stays a limit of the gate and the second statement is withdrawn.

- `ocr c21_build_identity` - **limit of the gate, on this platform.** Gate 1.4.9 recomputes
  `1.0.0+29be41d3d848` on Windows where the archive's own manifest says
  `1.0.0+fe5e13c16934`. Extracted on Linux and recomputed with the engine's own
  `docs.build_id` over the archive's declared paths, the same bytes give
  `fe5e13c16934` - the manifest's own value. So the archive matches itself and the
  Windows recomputation is what differs, which is a property of the harness rather than
  of the cut.

**The refusal this replaced, kept because it was the gate working.** Before the subject
was pinned, the job handed gate 1.4.9 the working tree's layer, which declares 1.5, and
the gate answered:

    GATE ERROR: the runtime is ahead of the gate: it reads ['1.5', '1.4', '1.3'] and
    implements 1.5, and this gate implements 1.4; nothing it passes is what the app will run

That is the sentence the other guards should be writing: it named what it reads, what it
implements, and why nothing it passed would be what the app runs. It refused rather than
producing a green from the wrong tree.

**A hole found on the way, for anywhere else that fetches by commit.**
`git fetch --depth=1 origin c38f711` fails with `fatal: couldn't find remote ref
c38f711`, because a short sha is not a ref - and it fails in a way that reads as "the
commit is not there" when the commit is fine. The full object name is what the fetch
needs.
