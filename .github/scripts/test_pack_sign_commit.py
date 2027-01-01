"""The pack sign script's README note, driven on the shapes that went stale.

Earlier pack runs inserted their paragraph after the authority sentence
without removing the one they superseded, so packages/README.md carried
"tts r85 did not move" under a paragraph saying tts r85 was re-cut. The
note then lived in one marked block that each pack replaced, but its text
was a constant naming that cut, so the next pack would have written
r85/r77 again. The note is now derived from EXPECTED.json and the engine
manifests, and these tests drive it with the next cut's numbers.
"""

from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path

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


def next_cut_note() -> str:
    """The note for a later cut, derived from later records and manifests."""
    expected = {
        "engines": {
            "formats-engine": {"cut": "r70", "status": "signed: later"},
            "tts-engine": {"cut": "r86", "status": "signed: later"},
            "ocr-engine": {
                "cut": "r78",
                "status": "unsigned candidate: later",
            },
        }
    }
    manifests = {
        "ocr-engine": {
            "languages": [
                {"tag": "ar", "proven": True, "offered_for": ["image"]},
                {"tag": "ur", "proven": False, "offered_for": []},
            ]
        },
        "tts-engine": {
            "languages": [
                {"tag": "ar", "proven": True},
                {"tag": "fa", "proven": False},
            ]
        },
    }
    return pack.current_cut_note(expected, manifests)


NOTE = next_cut_note()


class CurrentCutNoteTests(unittest.TestCase):
    def test_the_note_is_derived_from_the_cut_being_signed(self):
        self.assertIn("formats r70 (signed)", NOTE)
        self.assertIn("tts r86 (signed)", NOTE)
        self.assertIn("ocr r78 (unsigned candidate)", NOTE)
        self.assertIn("not offered: ur.", NOTE)
        self.assertIn("declared unproven: fa.", NOTE)
        # The previous cut's numbers and language lists do not ride along.
        for stale in ("r69", "r85", "r77", "hi, id, ms"):
            self.assertNotIn(stale, NOTE)

    def test_legacy_paragraphs_are_replaced_not_joined(self):
        readme = pack.replace_current_cut_note(LEGACY, NOTE)
        self.assertIsNotNone(readme)
        self.assertNotIn("tts r85 did not move", readme)
        self.assertNotIn("are signed cuts:", readme)
        self.assertEqual(readme.count(pack.CURRENT_CUT_NOTE_START), 1)
        self.assertEqual(readme.count(pack.CURRENT_CUT_NOTE_END), 1)
        self.assertEqual(readme.count(NOTE), 1)
        # The historical sentence the old paragraph was glued to survives
        # as its own paragraph.
        self.assertIn("\n\nThey said r64, r76 and r69 while\n", readme)

    def test_a_second_pack_replaces_the_block_instead_of_adding_one(self):
        once = pack.replace_current_cut_note(LEGACY, NOTE)
        twice = pack.replace_current_cut_note(once, NOTE)
        self.assertEqual(once, twice)

    def test_a_duplicated_block_collapses_to_one(self):
        once = pack.replace_current_cut_note(LEGACY, NOTE)
        block = (
            f"{pack.CURRENT_CUT_NOTE_START}\nOLDNOTE\n"
            f"{pack.CURRENT_CUT_NOTE_END}"
        )
        readme = pack.replace_current_cut_note(once + "\n" + block + "\n", NOTE)
        self.assertEqual(readme.count(pack.CURRENT_CUT_NOTE_START), 1)
        self.assertNotIn("OLDNOTE", readme)

    def test_no_anchor_and_no_block_is_a_refusal_not_a_guess(self):
        self.assertIsNone(
            pack.replace_current_cut_note("# nothing here\n", NOTE)
        )

    def test_the_shipped_readme_note_matches_the_records_it_names(self):
        root = Path(__file__).resolve().parents[2]
        expected = json.loads(
            (root / "packages" / "EXPECTED.json").read_text(encoding="utf-8")
        )
        manifests = {
            engine: json.loads(
                (root / engine / "manifest.json").read_text(encoding="utf-8")
            )
            for engine in ("tts-engine", "ocr-engine")
        }
        readme = (root / "packages" / "README.md").read_text(encoding="utf-8")
        note = pack.current_cut_note(expected, manifests)
        self.assertEqual(readme.count(note), 1)
        self.assertEqual(
            pack.replace_current_cut_note(readme, note), readme
        )


if __name__ == "__main__":
    unittest.main()
