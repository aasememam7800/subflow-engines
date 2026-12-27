This verdict supersedes the refusal of tts r73 recorded in REVIEWS-tts-r73.md. The r73 refusal stands as the record of that cut and is not withdrawn.

SIGNED: tts r75, sha256 628bb45087d8e969f79abfa911e8c3219eb77609285abfa9647eb4d9a43e5a09, 446,634 bytes, 100 entries, 0 __pycache__ and 0 .pyc, build 0.4.0+584dd4320cbe recomputed over the 91 files under shipped_paths, contract_text ac94e9d540d9 recomputed over the body. This supersedes the r73 refusal.

1. THE RULE AND THE TEST ARE THE SAME RULE. I removed the skip from _cost_entries - the block `if any(r.get("verified") is False for r in wall): continue` - on a clean copy and ran the new test alone. It fails:
   "AssertionError: [{'operation': 'dub', 'format': 'mp3', 'intent': 'dub-one-track', ...}] == []" at tests/test_contract.py:529, "Left contains one more item".
   So the test does not pass because the fixture is shaped to pass; it passes because the code skips the row, and it fails the moment the code stops. That is the c21 question answered by mutation rather than by reading the fixture.

2. THE MEASUREMENT COMES OUT OF ITS OWN SAMPLES. The record: artefact cost-samples-dub-mp3-2026-12-27, measured_on c38e12ba37806f94, provider edge, status verified, wall [54.1, 49.6, 48.7], size [19.5, 19.5, 19.5]. The answer publishes: value 49.6 ms/s (the median of those three, not a rounded or widened figure), range low 48.7 high 54.1 (the samples' own min and max), source c38e12ba37806f94, sample_ref pointing at that artefact, samples 3, measured_at 2026-12-27, expires 2027-03-27. costs_not_measured names wav - "no ok run has produced this format yet" - and the tone provider - "offline test provider used by the tests; it is not a shipping path". So one cost, current, usable, and the two absences named rather than silent.

3. THE SUPERSEDED ARTEFACT IS ABSENT, NOT MERELY UNREFERENCED. `cost-samples-dub-mp3-2026-12-26` appears nowhere in measurements.json or anywhere else in the archive except tests/test_contract.py, where it is the constructed fixture the new test builds. I walked the whole extraction for it rather than reading the record's own claim. The 185 occurrences of the date 2026-12-26 in manifest.json are measured_at dates on other envelopes, not that artefact.

4. THE CONTRACT: NOTHING WAS DELETED TO MAKE THE DIGEST MATCH. My diff of r73's body against r75's is one hunk, the nine-line 6.3.1 block, removed. Nothing else changed: 431 body lines to 422, 26,662 bytes to 26,005, and the difference is exactly that clause. Section 6 is intact - "Where the machine is recorded, what a row carries, and what a pointer resolves to" - and measurement_table and build_pointer are still named there twice each. table_identity is now 0 in the contract and the clause that carried it is in ENGINE-NOTES, as you were told. ac94e9d540d9 recomputes over the body below the first blank line; the whole-file digest is different, so the line sits outside its own region.

THE GATES, both, on fresh extractions
  1.4.14  PASS  28 checks: 27 pass, 0 fail, 1 skip (c27), 2 N/A (c11, c28)
  1.4.15  PASS  29 checks: 28 pass, 0 fail, 1 skip, 2 N/A, 0 advisory
  c25 now judges and passes - "6 row(s) in measurements.json, 6 carrying a measurement, 6 stamped: 6 agree with that identity, 0 stamped with another machine" - where on r73 it was N/A because no row named a machine. c26 passes: "6 row(s) ... 1 judged on their own measurement, 5 unverified and publishing no cost". c31 passes. The r73 failure is answered by both instruments.

THE SUITE, ON THE ARCHIVE'S OWN BYTES: 388 passed, 5 skipped, 0 failed, 63.59 s. Tests ship in this zip, so for tts the suite is a fact about the archive, and this is the formats statement rather than the ocr one.

AND TWO CORRECTIONS OF MY OWN, because both would otherwise read as defects in the cut:
  my first gate run on r75 failed c21 with __pycache__ present in tts_engine/. That was me: my capabilities probe imported the package in place before I ran the gate. Every number above is from a fresh extraction, and it is the second time today I have done that - the first was on ocr, and I have now made it a rule to probe only copies
  my first suite run on r73 reported 4 failures, and I attributed one to my environment. All four had that one cause: the tests spawn /usr/bin/python3, where edge_tts was not installed because I had put it on a PYTHONPATH instead. With the declared dependencies installed for the system interpreter the r73-style failures vanish and r75 runs 388/5/0. So my r73 verdict's "265 passed, 4 skipped, 1 failed" understated that cut's suite, and the correction belongs to me rather than to tts

THE FLEET IS STILL THREE TEXTS, and r75 does not close that: formats r61 9c9a26d8e9a9 (337 body lines), ocr r63 cb9d5dec5674 (389), tts r75 ac94e9d540d9 (422). tts is a superset of ocr by the 33-line R22/R23 appendix and no longer by 6.3.1. On a two-engine 1.4.15 run that is still a c28 failure, which is the versioned convergence work rather than any one cut.

LIMITS CARRIED: Windows has run no signed tts cut; c28 is N/A on a solo run so the fleet leg is unjudged here; the cost is one machine's three runs, so it is a claim about c38e12ba37806f94 and not about any other box; and nothing in the app calls these engines yet, so this signs a surface no application exercises.
