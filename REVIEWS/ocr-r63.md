This verdict supersedes the signature of ocr r62 recorded in REVIEWS-ocr-r62.md. r62 was signed on its own bytes and that signature stands as the record of that cut; r63 is a later cut and is the current one.

SIGNED: ocr r63, sha256 0adff21441a948bc468ce6d23c2905d1dd54f89d1936a8d9fa5784b94cb1ecfe, 24,441,481 bytes, 107 members, 0 __pycache__ and 0 .pyc, build 1.0.0+c2cbf19e1b20 recomputed by me over the 106 files under shipped_paths, contract_text cb9d5dec5674 unchanged from r62. Signed against gate 1.4.14, the signed instrument, with 1.4.15's result beside it and its instrument changes verified by breaking them.

BYTES AND SCOPE
  the three parts reassembled to exactly 24,441,481 bytes and hashed to the value above on my first try
  my diff of r62 against r63 is four files: manifest.json (build and a new tests_digest), docs/ENGINE-NOTES.md, ocr_engine/docs.py, and the new ocr_engine/tests_digest.json. Nothing else, and one member more than r62
  tests_digest.json is inside the build: ocr_engine/ is a declared shipped_path, so the 106 files that recompute to c2cbf19e1b20 include it

THE TWO GATES
  1.4.14  PASS  28 checks: 27 pass, 0 fail, 1 skip (c27), 2 N/A (c11, c28)
  1.4.15  PASS  29 checks: 28 pass, 0 fail, 1 skip, 2 N/A, 0 advisory - the 29th is c31_shipped_manifest
  Both counts match the builder's exactly, including c20 "judged 1703 string(s)" (r62 was 1702), c03 "227 number(s)" (unchanged), c21 "recomputed over 106 file(s)" (r62 was 105), c30 "16 field(s) and 92 token(s)", c29 "7 unit(s)". I measured them on 1.4.14 and 1.4.15 separately rather than adopting the list.

THE INSTRUMENT FIXES, TESTED BY BREAKING THEM ON r63 RATHER THAN BY READING THE CHANGELOG
  wrong declared build (manifest build -> 1.0.0+deadbeefcafe, clean copy, tree untouched): 1.4.15 FAIL, c21 FAIL and c31 FAIL. On 1.4.14 the same break passed, which is the finding I reported on r62 and r61 - so the defect is closed, and c31 is the check that closes it
  a copy missing a field (docs/contract-free-text.json, one field removed): 1.4.15 FAIL, c30 FAIL, verdict FAIL. On 1.4.14 the same break printed FAIL and the verdict still read PASS - so the third check that could not fail now can
  a second representation of one value (ocr_engine/tests_digest.json value set to zeros): 1.4.15 FAIL, c21 and c31 both FAIL. So the manifest's tests_digest and the record beside it cannot silently disagree under 1.4.15, which is the r59 shape caught before it happens
  the fleet (ocr r63 + formats r61 in one 1.4.15 run): FAIL, c28 FAIL twice - the two texts are cb9d5dec5674 and 9c9a26d8e9a9. So 1.4.15 cannot pass a multi-engine run until the three texts converge. r63 alone passes it; the fleet does not, and that is the versioned change you ruled rather than a defect in this cut

THE TESTS DIGEST: UNVERIFIED FROM MY SIDE, and I am saying so rather than passing it because the field exists. The record gives the value, the count (25), the file set, the format and the sort, but no per-file hashes, and the tests are not in the archive - so a holder of the archive can check nothing about it, and only a holder of the tree with the same tool can. What I could test is the rule rather than the number: on the nearest tests tree I can reach (repo main, 21 files, a different tree), the stated sort is meaningful - sorted by path it is a756f9584033096b..., sorted by whole line 0a5754a6d582cf93..., so the two rules give different answers and the record's choice is not decoration. That tree is 21 files, not 25, so it does not check cf0fa0bd. If the builder wants it checkable by a reader without the tool, the per-file lines belong in the record.

AND ONE THING THE SPLIT LEAVES OUT OF REACH, stated as a limit rather than a defect: the prose describing this digest - the format, the sort, the file set, the note that the archive cannot run the tests - lives in ocr_engine/tests_digest.json, which no check reads. c20 scans the manifest, the capabilities and the run result, and this file is none of the three. It is a shipped record rather than a served document, so that is defensible; it does mean the description of a number nobody can check is itself judged by nothing.

LIMITS CARRIED
  the suite claim is still not a fact about the archive, and the cut says so in its own words
  the tests digest is unverified from my side (above)
  Windows has run no signed ocr cut
  nothing in the app references these engines: this signs a surface no application exercises yet

r63 supersedes r62 only by this signature. packages/ still carries r62, and EXPECTED.json still names r38, so the repository's declared subject for ocr is two cuts behind the signed one until someone moves it.
