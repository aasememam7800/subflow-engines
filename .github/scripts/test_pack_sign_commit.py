"""The pack sign script's README note, driven on the shape that went stale.

Earlier pack runs inserted their paragraph after the authority sentence
without removing the one they superseded, so packages/README.md carried
"tts r85 did not move" under a paragraph saying tts r85 was re-cut. The
note now lives in one marked block that each pack replaces.
"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pack_sign_commit as pack

LEGACY = """\
These three rows are the files in this directory - the bytes the jobs extract - and they
are copied from EXPECTED.json, which is the authority.
tts r85 and ocr r77 were re-cut under the same numbers after review refused the first signed bytes: ur was readable despite being declared unoffered, hi/id/ms were proven with no evidence in the package, pt-BR was missing from voices.by_language and accepts, and the OCR tests digest named 25 of 26 files. ur, hi, id and ms stay declared unproven, not offered, and refused by the read path.

ocr r77 was re-cut under the same number after CI refused the first signed bytes (a bare size_bytes in the manifest and the language_cost_not_measured record undeclared in the suite's exemption list); tts r85 did not move. ur stays declared unproven and not offered.

tts r85 and ocr r77 are signed cuts: the language-declaration change, packed and measured in one job, archives and records in one commit. ur is declared unproven and not offered; the eleven declared TTS languages are unproven and unmeasured until human listening is done. formats r69 remains an unsigned candidate.
 They said r64, r76 and r69 while
EXPECTED.json had moved to r66, r77 and r72, which is the kind of stale row this
repository is supposed to catch rather than carry.
"""


class CurrentCutNoteTests(unittest.TestCase):
    def test_legacy_paragraphs_are_replaced_not_joined(self):
        readme = pack.replace_current_cut_note(LEGACY)
        self.assertIsNotNone(readme)
        self.assertNotIn("tts r85 did not move", readme)
        self.assertNotIn("are signed cuts:", readme)
        self.assertEqual(readme.count(pack.CURRENT_CUT_NOTE_START), 1)
        self.assertEqual(readme.count(pack.CURRENT_CUT_NOTE_END), 1)
        self.assertEqual(readme.count(pack.CURRENT_CUT_NOTE), 1)
        # The historical sentence the old paragraph was glued to survives
        # as its own paragraph.
        self.assertIn("\n\nThey said r64, r76 and r69 while\n", readme)

    def test_a_second_pack_replaces_the_block_instead_of_adding_one(self):
        once = pack.replace_current_cut_note(LEGACY)
        twice = pack.replace_current_cut_note(once)
        self.assertEqual(once, twice)

    def test_a_duplicated_block_collapses_to_one(self):
        once = pack.replace_current_cut_note(LEGACY)
        block = (
            f"{pack.CURRENT_CUT_NOTE_START}\nOLDNOTE\n"
            f"{pack.CURRENT_CUT_NOTE_END}"
        )
        readme = pack.replace_current_cut_note(once + "\n" + block + "\n")
        self.assertEqual(readme.count(pack.CURRENT_CUT_NOTE_START), 1)
        self.assertNotIn("OLDNOTE", readme)

    def test_no_anchor_and_no_block_is_a_refusal_not_a_guess(self):
        self.assertIsNone(pack.replace_current_cut_note("# nothing here\n"))


if __name__ == "__main__":
    unittest.main()
