# 1.4.18, beside the digest

1.4.18 exists because the gate dropped a shipped file from the build hash, and because the
review of 1.4.17 found a package it could not satisfy. 1.4.17's signature stands as the record
of what it did; this is the record of what the gate does now.

## What 1.4.17 did that this cut corrects

- `package_files` and `expand_shipped` excluded any file named `manifest.json` at any depth.
  The contract says "the manifest file itself", which is the package's own manifest at its
  root. A `manifest.json` inside a declared directory - a corpus manifest, say - therefore
  left the hash while still shipping: its bytes could change without the build id moving,
  which is the defect the build identity exists to prevent.
- The consequence was unsatisfiable, not merely loose. Measured on ocr r63 with a
  `docs/manifest.json` added: the engine answers `package_files` 107 and
  `tree_build 1.0.0+df4bf8062561`, its own value, and the 1.4.17 gate recomputed 106 and a
  different build - so `c21_build_identity` failed a package that was correct.

## What 1.4.18 does instead

- The exclusion is the package's own manifest, by path relative to the package root. Every
  other file that ships is hashed, at any depth.
- `expand_shipped` applies the same root-only rule to the declared `shipped_paths`, so the two
  places the rule lives cannot disagree.
- The reference fixture's `_shipped_paths` is corrected to match: it no longer declares a path
  its package does not ship.
- The closing test is `a-manifest-in-a-declared-directory-is-hashed`. It builds its own tree
  rather than leaning on the fixture, walks `["corpus/manifest.json"]`, and shows the build
  moving `1.0.0+ca2e97769102` -> `1.0.0+961258909f6b`. Under 1.4.17 the same tree walked to
  `[]` and the build did not move. Its pair declares the 1.4.17 value and shows c21 failing on
  the same tree.

## What this cut does NOT decide: `.cache`

`.cache` stays excluded from the hash (`BUILD_EXCLUDED_DIRS`), and the exemption is the hash
only. It exists for a reason the opposite of what a build id is for: a cache written during a
run would move the build id. Whether a package that SHIPS a `.cache` directory should be a
finding is open, recorded here and in `GATE-ARCHIVE.txt` rather than decided in this cut. It is
not `c08` - c08 is state location and never mentions a cache - and the check that would carry
the answer does not exist yet.

## The first 1.4.18 archive, refused unsigned

`conformance-gate-1.4.18.tar-a7719db2-5d95af5c.gz` is in `gate-archive/refused/`. Its code fix
was accepted; its documents were not. It carried 1.4.17's four records - `selftest.txt` and
`selftest.json` headed 1.4.17, `report.json` and `report.md` byte-for-byte copies - so a reader
of that archive would have read a self-test of a cut they did not hold. That is the defect
1.4.14 shipped with 1.4.9's records, and the pre-pack record check exists to refuse it: this
cut is regenerated from its own tree, and the check reads the version in each record before
packing. Its `package_files` docstring also claimed `.cache` was no longer excluded and that
c08 judged a cache, both false against its own bytes; the docstring now says what the code
does.

## The ENVIRONMENT vocabulary that 1.4.17 promised for this cut is NOT in it

`NOTES-1.4.17.md` ends by naming the ENVIRONMENT outcome - "when the gate cannot measure
because the capability is absent, that is an outcome of its own, carrying no package finding" -
as the first item of 1.4.18. It is not in these bytes: the manifest exclusion took the version,
and a change to the status vocabulary is not something to fold into a cut whose code fix is
already before a reviewer. It is the first item of 1.4.19.

Until it lands, a Windows run reports an absent capability as a package defect. Measured on
64b94f2, conformance job 161201177297, gate 1.4.18: ocr r68 judged FAIL with 72 pass, 6 fail,
7 skip, 7 not applicable, and three of the six - `c04_not_applicable`, `c20_free_text`,
`c26_foreign_table` - are the foreign-machine answer (tesseract not on PATH), not defects in
the package. `NOTES-1.4.17.md` records the same three on r63. The other three are
`c28_contract_text` on each of the three packages, which is the fleet comparison and not this
cut's subject. A reader of a red conformance job should know which of its rows are accusations
against the package and which are accusations against the machine.

## What is still not held

`c23_refresh_window` and `c27_swallow_handlers` remain advisory, and `RELEASE-CONDITIONS.md`
says so. Condition 12 - the app at `668bdb5d` references `formats_engine` nowhere - is open.
The `.cache` presence question above is open.
