# OCR r67 - independent review

SIGNED: ocr r67, sha256 6645c2c7849016839d1d18c231b1fae9bfac18601d7a938f0830397aee97d3b5,
24,443,253 bytes, 107 members, 0 __pycache__ and 0 .pyc, build 1.0.0+d7fb909dee53 recomputed over
the 106 files under shipped_paths, contract_text cb9d5dec5674. This supersedes r63 as the signed OCR
cut. r66 was refused on two sentences; both are closed below, and the refusal stands as the record of
those bytes.

## What the bytes are

- archive: 24,443,253 bytes, three parts of 8,147,751 joined, sha256 recomputed here
- members: 107; no __pycache__, no .pyc, walked from the archive rather than from the manifest
- build: 1.0.0+d7fb909dee53, recomputed with the gate's own tree_build over the 106 files the
  manifest's shipped_paths cover; the declared value matches
- contract_text: cb9d5dec5674, recomputed over the body below the first blank line, unchanged from r63
- my diff of r66 against r67: four members - DESIGN.md, manifest.json (the build line only),
  ocr_engine/measurements.json, reports/calibration.json

## The gate it was measured on

- conformance 1.4.17, sha256 80b992338657f2e49c9585783043307b42fc2fc2c68d3575d26724e7a8ef2a8b,
  278,009 bytes, 64 members, extracted here and its GATE_VERSION read as 1.4.17
- ocr r67 on 1.4.17: PASS, 29 checks, 28 pass, 0 fail, 1 skip, 2 not applicable, 0 advisory
  - skip: c27_swallow_handlers, the handler sweep tool is not wired into this gate
  - not applicable: c11_routing (one engine, disjoint surfaces), c28_contract_text (fleet comparison
    needs more than one package)
- counts by field, from the report: c12 190 measured envelopes all naming an artefact that resolves,
  over the 13 declared shipped_paths covering 106 files; c21 106 files recomputed, and its own note
  says "the shipped manifest.json declares build 1.0.0+d7fb909dee53, and the tree it packs produces
  exactly that"; c25 30 rows, 30 carrying a measurement, 30 stamped, all agreeing with ce849587...;
  c26 30 rows accounted as 16 judged on their own measurement, 14 unverified publishing no cost, 0
  unreadable, and 7 published costs each with a verified row behind it; c29 7 units judged; c30 16
  fields and 92 tokens

## What I checked, and how

- the two sentences I refused on r66:
  - "15.06-15.18 s with one worker" is now 15.01-15.18 s. The record's values are 15006.6, 15158.6,
    15184.4 ms; nothing in the package produces 15.06 as a minimum
  - "more text (8.0 s against 6.0 s)" now says the 8.0 s comes from the cue list in its own record,
    and that the companion's six seconds and 11 characters a line are that clip's own cue list in the
    dev tree's tools/bench_video.py and are not carried by these bytes, in bold. The claim is
    attributed and disclaimed in one clause rather than asserted beside a disclaimer
- the undeclared change: conditions.frames moved 100 -> 20 and now carries frames_note, which says
  frames is what this read samples (10 s at 2 fps) and is the denominator of frames_with_ink, while
  the clip carries 100 coded frames at 10 fps. The number moved, the note says why, no measurement
  changed, and DESIGN.md's "10 fps, 100 frames, read at 2 fps" is consistent with it
- every number the paragraph uses that the package carries, recomputed here: 4.15 s (4.12-4.19) from
  calibration.json; 15.01-15.18 and 8.64-8.71 from the two bench reports; 8.65 as the median of
  [8708.4, 8642.6, 8645.1]; 2.08 as 8645.1 / 4151 = 2.083; 8.0 s as text_seconds; 19 of 20 as
  frames_with_ink against frames
- characters_per_line "24, 25, 18" against the cues themselves: "The first subtitle line." is 24,
  "The second subtitle line." is 25, "And the third one." is 18, min 18 max 25
- frames_with_ink 19 is derivable rather than merely stated: at 2 fps the samples inside the cues are
  7 + 7 + 5 = 19 with a closed interval at a cue's end, and 6 + 6 + 4 = 16 under the half-open
  convention, which is the 16 -> 19 the note describes
- the tests digest, which r63 could not check: the 25 per-file lines recomputed with the stated sort
  (whole "<sha256>  <path>" lines, newline-joined) give cf0fa0bdca50eedd... exactly; sorted by path
  they give cdc1bc0a..., the builder's earlier value. Both numbers are now explained, the stated rule
  produces the shipped value, and a holder of the archive can check it without the tests tree
- the measured_on question I raised on r66, settled by running the mechanism rather than reading the
  note: ocr_engine/identity.py:184 maps c77cf168... to "the same installation under the rule that
  digested the binary's path", migrate() at 191 translates only a stamp in that map, and running it
  gives c77cf168 -> ce849587, a foreign stamp unchanged, and the same result twice. measurements.json
  re_stamped carries rows 30, measured_under [c77cf168], re_measured false, with the why. The rows
  name the machine that measured, under its earlier name, and the clause that worried me does not
  apply to them

## Limits carried into this signature

- Windows has run no signed OCR cut
- c28 is not applicable on a solo run, so the fleet leg is unjudged here; the three signed cuts still
  carry three contract texts (formats r61 9c9a26d8e9a9, ocr r67 cb9d5dec5674, tts r75 ac94e9d540d9)
  and a multi-engine 1.4.15 run fails c28 on every engine
- the companion clip's cue list lives in the dev tree and cannot be checked from these bytes, which
  the document now says itself
- the suite is not a fact about this archive: the tests are not shipped, so the tests_digest is the
  attribution and not the run
- nothing in the app calls these engines yet: this signs a surface no application exercises
