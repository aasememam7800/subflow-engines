# 1.4.15, beside the digest

1.4.15 exists because three checks in 1.4.14 could not fail a cut, and because a correction to
a signed cut is written beside its digest rather than inside it. 1.4.14's signature stands as
the record of what it did; this is the record of what the gate does now.

## What 1.4.14 did that this cut corrects

- `c21_build_identity` compared the manifest the engine ANSWERS to the gate's recomputation of
  the tree. Two engines answer `manifest()` by recomputing (ocr `docs.py:213`, formats
  `contract.py:694`), so both sides were the code's opinion: a shipped `build` of
  `1.0.0+deadbeefcafe` passed, and so did a tree edited under an unchanged manifest.
- `c28_contract_text` and `c30_free_text_copy` were advisory, and advisory rows do not reach
  the verdict: both printed FAIL while the verdict line read PASS.
- `GATE-ARCHIVE.txt` carried a block naming the 1.4.12 archive as the tree's source, measured
  false against the tree's own members - sixteen differing files.

## What 1.4.15 does instead

- c21 reads the shipped `manifest.json` and compares its `build` to the value the tree
  produces. A package that ships no manifest at its root is a SKIP that says what was not
  compared.
- `c31_shipped_manifest` is new: every declared field of the shipped manifest is compared with
  what the engine answers. If `build` was compared to nothing, the others were too.
- c28 and c30 are hard. c30 compares version, field names, field reasons and token values, and
  does not read the note: a package whose copy is the gate's list with its own note passes.
- The provenance block is replaced by a paragraph that asserts nothing about the other
  archives, because a claim about which archive a tree came from is true for one commit and
  would need re-measuring at the next.

## What is still not held

`c23_refresh_window` and `c27_swallow_handlers` remain advisory, and `RELEASE-CONDITIONS.md`
says so. Condition 12 - the app at 668bdb5d references `formats_engine` nowhere - is open.
