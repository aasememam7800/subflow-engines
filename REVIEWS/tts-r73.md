REFUSED: tts r73. The bytes are what you said and the build is right; the cut publishes a measured cost from a row it marks unverified, and its own record says it does not.

BYTES: 445,785 bytes, sha256 eff4b1aa3b462b057fc82ef15fa44b496e99bec352eb003872bf7622f959868f, 100 members (8 directories, 92 files), 0 __pycache__ and 0 .pyc, build 0.4.0+f58fff89c8dc recomputed over 91 files under shipped_paths, contract_text 8c747da32807 on line 2 and recomputing over the body below the first blank line (whole-file digest 9025584a72c8, so the line is outside its own region).

THE GATE, 1.4.14, with the offline job {"operation": "dub", "options": {"provider": "tone", "format": "wav"}} - named here because the default job reaches a network service and a verdict that depends on a network call is a verdict about the network:
  Verdict FAIL: 25 pass, 1 fail, 1 skip, 3 not applicable.
  The fail is c26_foreign_table, and it is two findings:
    "costs: expected a published cost with a verified row behind it; found the answer publishes 1 cost(s) and no verified row in the table accounts for any of them (mp3/dub-one-track)"
    "mp3/dub-one-track: expected no cost for a row with no verified measurement; found published with a cost from a table row whose status is 'unverified'"

THIS IS NOT THE 1.4.11 ATTRIBUTION ARTEFACT, and the difference is that the package contradicts itself without the gate:
  the row, measurements.json artefacts.cost-samples-dub-mp3-2026-12-26: status "unverified", measured_on null, and status_reason in its own words - "no machine can be named for the ok runs behind this row, so the measurement cannot be attributed to a build: its outputs verified, the row is not evidence for any machine, and no cost is published as current from it"
  the answer, capabilities(live=False), publishes that row as a cost: operation dub, format mp3, intent dub-one-track, cost.value 131.5 ms/s, basis "measured", samples 3, sample_ref "file:measurements.json#artefacts.cost-samples-dub-mp3-2026-12-26", source "linux-ci", expires 2027-03-26
So the field points at the row, the row says no cost is published from it, and the field says measured. That is the same shape as the 23 unreachable rows I refused formats r52 for: a cost published as current with nothing verified behind it.

AND c25 IS N/A ON THE SAME ROW, which is the other half of the same hole: it cannot judge whether the cost belongs to the machine rendering the document because the row names no machine. One check cannot judge it and the other says it was published anyway; the two together are the finding, not two findings.

AND THE CUT'S OWN NEW CLAUSE DESCRIBES THE DISCIPLINE IT DOES NOT FOLLOW. Section 6.3.1 of its contract reads: an engine whose rows come from a table that declares its own identity publishes that identity in `costs[].table_identity` and "leaves measured_on null when no row names a machine of its own", and "the field is present only when it is what attributed the row". The published envelope has measured_on null - correct so far - and no table_identity at all, and the cost is published regardless. The clause is right; the document under it does not obey it.

THE THREE TEXTS, since you asked me to say it as three engines with three texts:
  formats r61  9c9a26d8e9a9  337 body lines, 20,393 bytes  - no section 6
  ocr r62      cb9d5dec5674  389 body lines, 23,908 bytes  - section 6 appended: measurement_table, build_pointer, the rules on where the machine is recorded
  tts r73      8c747da32807  431 body lines, 26,662 bytes  - section 6, plus 6.3.1 on costs[].table_identity (9 lines), plus an appendix of R22/R23 (33 lines)
Each is a superset of the one before it. So table_identity is tts's alone, as you said after correcting me, and it sits on top of a section only ocr and tts carry.

THE TESTS: the zip carries them - tests/ with 22 entries including test_review5.py, test_regressions.py, test_e2e_tone.py, test_licence.py. So tts gets the formats statement, not the ocr one: the suite is a fact about the archive. I ran it on the extracted bytes: 265 passed, 4 skipped, 1 failed, 46.8 s - and the failure is mine, not the cut's: test_every_python_file_compiles_and_imports spawns /usr/bin/python3 in a clean environment to import every module, and edge_tts is installed only under the PYTHONPATH I gave this box, not system-wide. With the declared dependencies on the default path that test has nothing to fail on. I did not install them system-wide and did not change the cut to make it pass.

WHAT WOULD MAKE IT SIGNABLE: the row's status and the publication agree. Either the row is verified on a named machine and the cost stays, or the row stays unverified and the cost is withheld from the answer - the r53 fix, which is what the row's own status_reason already promises. If the intent is 6.3.1's shape, the envelope also needs the table_identity field it describes and the clause needs to be true of the code.

Nothing else about the cut is wrong that I found: the bytes, the build, the contract_text, the free-text copy and the tests all hold.
