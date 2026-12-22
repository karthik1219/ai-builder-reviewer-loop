"""Regression tests for reviewer verdicts at the gate."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ai_builder_reviewer_loop.rubric import evaluate


class ReviewerVerdictTests(unittest.TestCase):
    def test_empty_verdict_never_passes(self):
        for verdict in ({}, {"decision": ""}, {"decision": "  "}, ""):
            with self.subTest(verdict=verdict):
                result = evaluate(
                    diff="--- a/src/example.py\n+++ b/src/example.py\n"
                         "@@ -1 +1 @@\n-old\n+new\n",
                    test_output="2 passed in 0.01s",
                    reviewer_verdicts=[verdict],
                )
                self.assertEqual(result.decision, "revise")
                self.assertIn(
                    "unparseable-reviewer-verdict",
                    [finding.code for finding in result.findings],
                )

    def test_valid_verdicts_keep_their_meaning(self):
        for verdict, expected in (("pass", "pass"), ("revise", "revise"),
                                  ("escalate", "escalate")):
            with self.subTest(verdict=verdict):
                result = evaluate(
                    diff="--- a/src/example.py\n+++ b/src/example.py\n"
                         "@@ -1 +1 @@\n-old\n+new\n",
                    test_output="2 passed in 0.01s",
                    reviewer_verdicts=[{"decision": verdict}],
                )
                self.assertEqual(result.decision, expected)


if __name__ == "__main__":
    unittest.main()
