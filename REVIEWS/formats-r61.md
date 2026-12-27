SIGNED: formats r61, sha256 f7c2e5881a5a5ef88af71ae9ed7439027a2deff247b6ef9e1eb97c33a17a9fd7, 260,027 bytes, 50 entries, 43 files extracted, build 1.3.2+92a23d6acdd9 recomputed by me with the gate's own tree_build over the 42 files under shipped_paths. Zero __pycache__ and zero .pyc in the archive, walked rather than listed. Signed with the limits at the end.

1. THE DERIVATION TEST: IT FAILS ON A THIRD WAIT, AND PASSES ON THE SAME THIRD WAIT WRITTEN DIFFERENTLY
   The test counts a substring: `inspect.getsource(api._stop).count("wait(timeout=contract.CANCEL_GRACE_SECONDS)")`. So:
     A. I appended a third `process.wait(timeout=contract.CANCEL_GRACE_SECONDS)` inside _stop -> the test FAILS, verbatim:
        "AssertionError: 3 != 2 : _stop performs 3 grace-bounded wait(s) and CANCEL_WAITS says 2, so the published bound is derived from a count the code no longer makes"
     B. I appended the same third wait positionally, `process.wait(contract.CANCEL_GRACE_SECONDS)`, which is the same 5 s wait -> the test PASSES (1 test, OK), and the published bound stays 11200 ms while the code now has three grace-bounded waits.
   So the guard is real for one spelling and blind to the other, and blind to any wait inside a helper _stop calls, because it only reads _stop's own source text. That is the c21 shape one level down: the check compares the code to a literal rather than to the waits. It would be fixed by counting calls in the AST (func attr "wait" with a timeout argument naming the grace) rather than by counting a string; the number itself is right today, because _stop does make exactly two.

2. BOTH BOUNDS, ONE SENTENCE, WITH THE LINES I VERIFIED IN r61
   r61 carries two cancellation bounds and they belong to two different tests: the ignore-terminate test (def at 4380) takes bound = CANCEL_GRACE_SECONDS = 5 s at 4392 and asserts elapsed < bound + 1.5 at 4403, plus elapsed >= bound - 0.5 off Windows; the silent-child test (def at 4434) takes bound = CANCEL_GRACE_SECONDS * 3 = 15 s at 4451, guards the join with a bound * 2 = 30 s watchdog at 4462, and asserts elapsed < bound at 4477 (not 4478 - the assertLess call is 4477, its argument line 4478).
   Both print now, and my run of the suite produced:
     "stop of a child that ignores terminate: 5.001 s elapsed, grace 5 s, headroom 1.30x"
     "silent-child cancel: 0.048 s elapsed, bound 15 s (grace 5 s, headroom 309.41x)"
   The stop-only print is item 16 of my conditions file, satisfied.

3. THE INSTRUMENTS, ON THIS CUT
   build: nothing compares the shipped manifest's declared build to a recomputation. I set manifest.json to 1.3.2+deadbeefcafe on a clean copy (no __pycache__), tree untouched -> c21 PASS, verdict PASS. Same defect I reported on r62: the engine's manifest() computes build at runtime (contract.py:694 `"build": tree_build()`), so the gate compares a recomputation to a recomputation and the shipped field is compared to nothing. The declared value here is nevertheless right: 42 files recompute to 92a23d6acdd9.
   c28: advisory, and N/A on this single-package run; it reports "this package's text hashes to 9c9a26d8e9a9".
   c30: advisory too, and it has the same property as c28. I removed the `basis` field from tools/contract-free-text.json on a clean copy -> c30 FAIL ("a package's copy of the closed list is the gate's list") and the verdict still reads PASS (25 pass, 0 fail, 2 skip, 2 N/A, 1 advisory). So c30 is the third check that can fail without moving the verdict. The gate's own comment says it goes hard when the four in-repo copies hash to the gate's list, and that is a named flip, which is the right way to carry an advisory.
   THE FREE-TEXT COPY IS NOT BYTE-FOR-BYTE THE GATE'S FILE, and the claim should not say it is: r61's tools/contract-free-text.json is 52d4c0441ffe6f5f..., the gate's conformance/free_text.json is 35ca2a7f0cde4fae.... They are identical apart from the `note` key - same 16 fields, same 3 token groups, same version 1.3, and the note names the gate's file and its sha. "Identical apart from the note" is true; "byte-for-byte with only the note differing" is two claims that cannot both hold.

4. THE SUITE IS A FACT ABOUT THIS ARCHIVE, WHICH CORRECTS YOUR BRIEF
   formats ships its tests: tests/test_engine.py is in the 50 entries, and I ran it on the extracted bytes here: 254 tests, OK, 81.604 s. So "OK 254" is a fact about the archive and not only about the builder's tree - the opposite of the OCR case, where the archive carries 0 test files. Both statements belong in the verdicts and they are not the same statement.

5. WHAT I DID NOT RUN
   the mutation table: I ran 2 of 42 selectors, second_caller_starts_a_second_stop and unreachable_row_published_on_its_muxer, both red and both restored with the file digest unchanged. The other 40 are the builder's claim, not mine.
   the gate matrix: I ran gate 1.4.14 only (PASS, 26 pass, 0 fail, 2 skip, 2 N/A). The 1.4.11 shim red on c26 only and the 1.4.12/1.4.13 shim greens are unverified by me.
   the skip is a skip: c17 "not exercised: no output was available, so no file kind could be judged" on this run, and c27 is the unwired sweep. Neither is a pass.

6. WHAT CLOSES FROM MY LAST VERDICT
   The 16200 ms limit is closed by this cut. With the single-entry primitive the run cannot pay two stops: the first caller spends at most two grace waits (10 s) and sets done in a finally; the second caller waits on that event and returns when it is set, so the worst case is the first caller's 10 s plus the 1.2 s of joins, which is the published 11200 ms. That is arithmetic on the control flow, not a timed worst case, and the field now says "counted waits" in its derived_from, which is the form I asked for. One caveat worth keeping: the bound rests on `done` being set in a `finally`; if that ever moves out of one, the second caller's own 11 s timeout becomes the bound and 11200 is wrong.

LIMITS CARRIED INTO THE SIGNATURE
  - the derivation test counts a spelling, not waits (section 1)
  - the shipped manifest's build is unchecked by the gate (section 3)
  - c28 and c30 can fail without moving the verdict (section 3)
  - Windows has run no signed formats cut; its cancel path is TerminateProcess, so a Windows pass there is about the kill and never about the grace
  - the suite's Windows runtime was 29x Linux on r48; a Windows job that cannot finish inside its ceiling fails for reasons unrelated to any defect
  - the app at 668bdb5d references formats_engine nowhere: this signs a surface no application exercises yet

Signed on those bytes with those limits.
