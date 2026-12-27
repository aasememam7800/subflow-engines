# What must be true before a cut is released

Each line is a condition this repository has broken at least once, written with the check that
now holds it. A condition without a check is a note; a check nobody has seen fail is a comment.
Where a condition is not yet machine-checked, it says so rather than reading as covered.

## 1. The cut's own tests have run on Windows, against the cut's own bytes

Not against an older archive that happens to sit in `packages/`, and not against the dev tree.
The subject is the archive, and the archive must be the cut.

Broken for formats for the whole of 2026-12-27: `packages/formats-engine.tar.gz` was r48
(build 1.3.2+fde38766f0f2), so every formats Windows result that week was a result about r48,
while the signed cut moved on. The consequence is not bookkeeping: the engine has never had
its own tests exercised on Windows against anything it shipped.

Held by: the `packages are the cuts their record names` job, which fails when the archive's
digest or build is not the one `packages/signed/<engine>.json` records, or when
`EXPECTED.json` names an older cut than the signature. Closed the moment `packages/` carries
the signed archive and a Windows run on it goes green.

## 2. The signing commit carries `packages/` and the signed line

A cut branch whose `packages/` is stale tests stale bytes with a current gate, and nothing in
the workflow can tell that from outside: the version is right, the log prints the right
commit, and the archive under test is nine revisions old. So the commit that signs an engine
archive updates `packages/` and `packages/signed/<engine>.json` in the same commit, which is
the rule `GATE-ARCHIVE.txt` already applies to itself.

Held by: the same job as 1. Partly by discipline: nothing stops a signature being announced
before `packages/` moves, so the job catches the state rather than the act.

## 3. A gate archive is the tree it names

An archive built before the change it is committed beside is not the gate the commit
describes. Two 1.4.14 archives shipped a `free_text.json` with 68 tokens beside a tree with
70 because the archive predated the commit and was committed with it.

Held by: the `Gate archive is the tree it names` workflow on every push, which compares the
committed archive to the tree file for file, refuses a registry that names more than one
archive for a version, and rebuilds the archive's tar byte for byte. Both legs have been seen
red on the failure they exist for.

## 4. A record's numbers cover the whole record

The self-test record's header said "cases: 102" while the table beneath it carried 78 inline
assertions as well. A header that states one number where the table carries two understates
the record it heads.

Held by: the header now states both, and the pre-pack record check compares the case set.

## 5. A cut that knows it is ahead of its contract says so

The gate enforces the free-text list at 1.3 while `CONTRACT.md` section 3 cites 1.1. Nothing
reds that should be green, because the widening is one-way, but a reader shipping to the
contract is conforming to a document that no longer describes the gate. The contract text
moves to 1.3 in the same change as c30's flip, not after it.

Held by: c30's advisory note and R30 in `RULES.md`, and a self-test assertion that pins the
advisory stage to the list version it was introduced at. Not machine-checked against the
contract text itself: nothing in the repository compares the cited version to the enforced
one, and that is the gap this line admits.

## 6. A known defect in a signed cut is recorded beside its digest, never inside it

A signed cut that can be rebuilt to say something new stops being a digest of a cut and
becomes a digest of the last correction.

Held by: `conformance/gate-archive/NOTES-1.4.14.md`, outside every archive, and the same
pattern for any future cut. 1.4.14's `GATE-ARCHIVE.txt` carries a provenance block naming the
1.4.12 archive as the tree's source, measured false against the tree's members; it is removed
in 1.4.15 and recorded here meanwhile.
