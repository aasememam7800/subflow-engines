"""The labeller, driven with synthetic outcomes rather than a broken runner."""
from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import selftest_label

# The real shape, copied verbatim from the red self-test table of run 52002089274 -
# not imagined: the ok column is right-aligned and arrives glued to the field before
# it, so "yes" and "NO" are the tails of words ("c19_live_volatileyes", "firedNO").
# A parser that splits on whitespace looks correct and misses both.
CLEAN = """\
case                              expects                     failing checks                          ok
--------------------------------------------------------------------------------------------------------
reference                         no failures                 none                                    yes
c01-run-without-progress          c01_calls_exist             c01_calls_exist                         yes
c19d-timestamp-drifts-between-calls -> c19_live_volatileyes   c19_live_volatile fail
c19d-timestamp-drifts-between-calls -> the finding that firedNO   1 findings, the named one absent
result: SOME CASES DID NOT BEHAVE AS EXPECTED
"""

ALL_GOOD = """\
reference                         no failures                 none                                    yes
c19d-timestamp-drifts-between-calls -> the finding that firedyes   2 findings, the named one present
result: every check was seen to fail on its own variant
"""

TWO_OFF = """\
c19d-timestamp-drifts-between-calls -> the finding that firedNO   1 findings, the named one absent
c06-wrong-median                  c06_cost_arithmetic         c06_cost_arithmetic                     NO
result: SOME CASES DID NOT BEHAVE AS EXPECTED
"""

OTHER_OFF_ONLY = """\
c09-lying-verify                  c09_run_result              c09_run_result                          NO
result: SOME CASES DID NOT BEHAVE AS EXPECTED
"""


class LabellerTests(unittest.TestCase):
    def test_a_green_run_is_passed_and_never_mentions_a_case(self):
        verdict, sentence = selftest_label.label(ALL_GOOD, 0)
        self.assertEqual(verdict, "PASSED")
        self.assertIn("every check was seen to fail", sentence)

    def test_a_c19d_only_failure_is_a_finding_and_is_named(self):
        # The same input used to read as a flake, because the frozen 1.4.5 cut's c19d
        # case read a wall clock. 1.4.9 steps a counter, so this is a finding, and the
        # labeller has no verdict that would excuse it.
        verdict, sentence = selftest_label.label(CLEAN, 1)
        self.assertEqual(verdict, "FAILED")
        self.assertIn("c19d", sentence)
        self.assertNotIn("flake", sentence.lower())

    def test_a_second_case_off_is_a_failure_and_both_are_named(self):
        verdict, sentence = selftest_label.label(TWO_OFF, 1)
        self.assertEqual(verdict, "FAILED")
        self.assertIn("c06-wrong-median", sentence)
        self.assertIn("c19d", sentence)

    def test_no_outcome_is_ever_labelled_a_flake(self):
        for text, code in ((ALL_GOOD, 0), (CLEAN, 1), (TWO_OFF, 1), (OTHER_OFF_ONLY, 1)):
            verdict, sentence = selftest_label.label(text, code)
            self.assertNotEqual(verdict, "FLAKED")
            self.assertNotIn("flake", sentence.lower())

    def test_a_case_that_is_not_the_clock_case_is_a_failure(self):
        verdict, sentence = selftest_label.label(OTHER_OFF_ONLY, 1)
        self.assertEqual(verdict, "FAILED")
        self.assertIn("c09-lying-verify", sentence)

    def test_a_red_run_that_names_no_case_is_unreadable_not_a_pass(self):
        verdict, _ = selftest_label.label("result: SOME CASES DID NOT BEHAVE AS EXPECTED\n", 1)
        self.assertEqual(verdict, "UNREADABLE")

    def test_a_green_run_with_no_output_is_unreadable_not_a_pass(self):
        verdict, _ = selftest_label.label("   \n", 0)
        self.assertEqual(verdict, "UNREADABLE")

    def test_yes_and_no_on_one_line_is_not_counted_as_off(self):
        text = "c19d-... -> c19_live_volatileyes   c19_live_volatile fail\n"
        self.assertEqual(selftest_label.off_cases(text), [])


if __name__ == "__main__":
    unittest.main()
