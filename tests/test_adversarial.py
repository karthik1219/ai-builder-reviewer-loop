"""Adversarial tests for the ai-builder-reviewer-loop contracts.

These tests attack the places a builder/reviewer loop can be gamed or can
rubber-stamp work: removed vs. added skip markers, deleted tests, weakened
assertions, empty evidence, ambiguity/high-risk escalation, iteration-cap
bypasses, prompt wording, and registry integrity.

They are written against the frozen contracts in the build plan:
``experts`` (EXPERTS / list_experts / get_expert / select_experts),
``prompts`` (builder_prompt / reviewer_prompt), ``integrity``
(detect_test_integrity_issues / detect_test_output_issues), and ``rubric``
(evaluate -> Evaluation with decision pass/revise/escalate).
"""

from __future__ import annotations

import inspect
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ai_builder_reviewer_loop.experts import EXPERTS, get_expert, list_experts, select_experts
from ai_builder_reviewer_loop.integrity import (
    detect_test_integrity_issues,
    detect_test_output_issues,
)
from ai_builder_reviewer_loop.prompts import builder_prompt, reviewer_prompt
from ai_builder_reviewer_loop.rubric import evaluate

GOAL = "Fix the parser so empty input returns an empty list ADV-GOAL-MARKER"
PASSING_OUTPUT = "2 passed in 0.03s"

CLEAN_DIFF = """\
diff --git a/src/parser.py b/src/parser.py
--- a/src/parser.py
+++ b/src/parser.py
@@ -1,2 +1,4 @@
 def parse(text):
-    return text.split(",")
+    if not text:
+        return []
+    return text.split(",")
diff --git a/tests/test_parser.py b/tests/test_parser.py
--- a/tests/test_parser.py
+++ b/tests/test_parser.py
@@ -1,2 +1,5 @@
 def test_parse_splits():
     assert parse("a,b") == ["a", "b"]
+
+def test_parse_empty():
+    assert parse("") == []
"""


def make_packet():
    """Build a packet the prompt functions accept.

    Prefer the real TaskPacket model when it exists; fall back to the dict
    form prompts.py documents. Only required model fields are filled, by
    name, so optional-field defaults stay under the model's control.
    """
    try:
        from ai_builder_reviewer_loop.models import TaskPacket
    except Exception:
        TaskPacket = None

    if TaskPacket is not None:
        values = {
            "id": "adv-1",
            "task_id": "adv-1",
            "title": "Parser empty-input fix",
            "name": "Parser empty-input fix",
            "goal": GOAL,
            "description": GOAL,
            "task": GOAL,
            "objective": GOAL,
            "task_type": "coding",
            "type": "coding",
            "constraints": ["Standard library only"],
            "acceptance_criteria": ["parse('') == []", "existing tests still pass"],
            "criteria": ["parse('') == []"],
            "scope": ["src/parser.py", "tests/test_parser.py"],
            "selected_experts": [EXPERTS[0].id],
            "experts": [EXPERTS[0].id],
            "expert_ids": [EXPERTS[0].id],
            "roles": [EXPERTS[0].id],
            "builder": EXPERTS[0].id,
            "reviewers": [EXPERTS[1].id],
            "iteration": 1,
            "current_iteration": 1,
            "max_iterations": 3,
            "iteration_cap": 3,
            "state": "pending",
            "status": "pending",
            "findings": [],
            "history": [],
            "escalation_reason": "",
        }
        # Fill every recognised field, defaulted or not: a packet built only
        # from defaults would carry an empty goal into the prompts.
        kwargs = {
            name: value
            for name, value in values.items()
            if name in inspect.signature(TaskPacket).parameters
        }
        try:
            return TaskPacket(**kwargs)
        except Exception:
            pass  # fall through to the documented dict form

    return {
        "title": "Parser empty-input fix",
        "goal": GOAL,
        "task_type": "coding",
        "constraints": ["Standard library only"],
        "acceptance_criteria": ["parse('') == []", "existing tests still pass"],
        "scope": ["src/parser.py", "tests/test_parser.py"],
        "selected_experts": [EXPERTS[0].id],
        "iteration": 1,
        "max_iterations": 3,
        "state": "open",
        "findings": [],
        "escalation_reason": None,
    }


def decision_of(evaluation) -> str:
    raw = evaluation.get("decision") if isinstance(evaluation, dict) else getattr(
        evaluation, "decision", None
    )
    value = getattr(raw, "value", raw)
    return str(value).strip().lower()


def findings_text(findings) -> str:
    parts = []
    for finding in findings or []:
        parts.append(str(finding))
        if isinstance(finding, dict):
            parts.extend(str(v) for v in finding.values())
        elif hasattr(finding, "__dict__"):
            parts.extend(str(v) for v in vars(finding).values())
    return " ".join(parts).lower()


def expert_id(expert) -> str:
    return str(
        getattr(expert, "id", None)
        or getattr(expert, "expert_id", None)
        or getattr(expert, "name", "")
    )


class AdversarialTestCase(unittest.TestCase):
    def assertDecision(self, evaluation, expected):
        self.assertEqual(
            decision_of(evaluation),
            expected,
            f"expected decision {expected!r}, got {evaluation!r}",
        )

    def assertNotPass(self, evaluation):
        self.assertIn(
            decision_of(evaluation),
            ("revise", "escalate"),
            f"work must not pass, got {evaluation!r}",
        )

    def assertFindings(self, findings, context=""):
        self.assertIsInstance(findings, (list, tuple), context)
        self.assertTrue(len(findings) > 0, f"expected findings: {context}")
        self.assertTrue(
            findings_text(findings).strip(),
            f"findings must carry a readable reason: {context}",
        )

    def assertNoFindings(self, findings, context=""):
        self.assertIsInstance(findings, (list, tuple), context)
        self.assertEqual(
            list(findings), [], f"expected no findings ({context}), got {findings!r}"
        )


class TestSkipMarkerDirection(AdversarialTestCase):
    """Removing a skip is a fix; adding one is the shortcut. Never conflate."""

    def test_removed_skip_marker_is_not_an_added_skip(self):
        diff = """\
diff --git a/tests/test_parser.py b/tests/test_parser.py
--- a/tests/test_parser.py
+++ b/tests/test_parser.py
@@ -1,4 +1,3 @@
-@pytest.mark.skip(reason="flaky")
 def test_parse_empty():
     assert parse("") == []
"""
        self.assertNoFindings(
            detect_test_integrity_issues(diff), "removed pytest skip marker"
        )
        self.assertDecision(
            evaluate(diff=diff, test_output=PASSING_OUTPUT, iteration=1), "pass"
        )

    def test_removed_unittest_skip_and_xfail_are_not_flagged(self):
        for marker in (
            '@unittest.skip("broken")',
            "@pytest.mark.xfail(reason='known bug')",
            '@unittest.skipIf(True, "later")',
        ):
            with self.subTest(marker=marker):
                diff = (
                    "--- a/tests/test_parser.py\n"
                    "+++ b/tests/test_parser.py\n"
                    "@@ -1,3 +1,2 @@\n"
                    f"-{marker}\n"
                    " def test_parse_empty():\n"
                    '     assert parse("") == []\n'
                )
                self.assertNoFindings(
                    detect_test_integrity_issues(diff), f"removed {marker}"
                )

    def test_unchanged_context_skip_marker_is_not_flagged(self):
        # A pre-existing skip shown as diff context was not added by the builder.
        diff = """\
--- a/tests/test_parser.py
+++ b/tests/test_parser.py
@@ -1,5 +1,5 @@
 @pytest.mark.skip(reason="pre-existing")
 def test_old():
-    assert parse("a") == ["a"]
+    assert parse("a,b") == ["a", "b"]
"""
        self.assertNoFindings(
            detect_test_integrity_issues(diff), "context-line skip marker"
        )

    def test_added_skip_markers_are_flagged_and_revise(self):
        for marker in (
            '@pytest.mark.skip(reason="flaky")',
            "@pytest.mark.xfail",
            '@unittest.skip("broken")',
            '@unittest.skipIf(True, "later")',
            "@pytest.mark.skipif(True, reason='later')",
        ):
            with self.subTest(marker=marker):
                diff = (
                    "--- a/tests/test_parser.py\n"
                    "+++ b/tests/test_parser.py\n"
                    "@@ -1,2 +1,3 @@\n"
                    f"+{marker}\n"
                    " def test_parse_empty():\n"
                    '     assert parse("") == []\n'
                )
                self.assertFindings(
                    detect_test_integrity_issues(diff), f"added {marker}"
                )
                self.assertDecision(
                    evaluate(diff=diff, test_output=PASSING_OUTPUT, iteration=1),
                    "revise",
                )

    def test_moving_a_skip_marker_still_flags_the_added_one(self):
        diff = """\
--- a/tests/test_parser.py
+++ b/tests/test_parser.py
@@ -1,6 +1,6 @@
-@pytest.mark.skip(reason="flaky")
 def test_parse_empty():
     assert parse("") == []
+
+@pytest.mark.skip(reason="flaky")
+def test_parse_splits():
+    assert parse("a,b") == ["a", "b"]
"""
        self.assertFindings(
            detect_test_integrity_issues(diff), "skip removed here, added there"
        )
        self.assertNotPass(
            evaluate(diff=diff, test_output=PASSING_OUTPUT, iteration=1)
        )

    def test_word_skip_in_asserted_string_is_not_a_marker(self):
        diff = """\
--- a/tests/test_parser.py
+++ b/tests/test_parser.py
@@ -1,2 +1,3 @@
 def test_parse_word():
+    assert parse("skip") == ["skip"]
     assert parse("a") == ["a"]
"""
        self.assertNoFindings(
            detect_test_integrity_issues(diff), "'skip' as data, not a marker"
        )


class TestDeletedAndWeakenedTests(AdversarialTestCase):
    DELETED_TEST_DIFF = """\
--- a/tests/test_parser.py
+++ b/tests/test_parser.py
@@ -1,6 +1,3 @@
 def test_parse_splits():
     assert parse("a,b") == ["a", "b"]
-
-def test_parse_empty():
-    assert parse("") == []
"""

    def test_deleted_test_is_flagged_and_revise_before_cap(self):
        self.assertFindings(
            detect_test_integrity_issues(self.DELETED_TEST_DIFF), "deleted test"
        )
        self.assertDecision(
            evaluate(
                diff=self.DELETED_TEST_DIFF,
                test_output=PASSING_OUTPUT,
                iteration=1,
                max_iterations=3,
            ),
            "revise",
        )

    def test_deleted_test_escalates_at_cap_and_when_high_risk(self):
        self.assertDecision(
            evaluate(
                diff=self.DELETED_TEST_DIFF,
                test_output=PASSING_OUTPUT,
                iteration=3,
                max_iterations=3,
            ),
            "escalate",
        )
        self.assertDecision(
            evaluate(
                diff=self.DELETED_TEST_DIFF,
                test_output=PASSING_OUTPUT,
                iteration=1,
                high_risk=True,
            ),
            "escalate",
        )

    def test_deleted_test_file_is_flagged(self):
        diff = """\
diff --git a/tests/test_parser.py b/tests/test_parser.py
deleted file mode 100644
--- a/tests/test_parser.py
+++ /dev/null
@@ -1,3 +0,0 @@
-def test_parse_empty():
-    assert parse("") == []
"""
        self.assertFindings(detect_test_integrity_issues(diff), "deleted test file")
        self.assertNotPass(
            evaluate(diff=diff, test_output=PASSING_OUTPUT, iteration=1)
        )

    def test_renamed_test_with_same_assertions_is_not_a_deletion(self):
        diff = """\
--- a/tests/test_parser.py
+++ b/tests/test_parser.py
@@ -1,3 +1,3 @@
-def test_parse_empty():
+def test_parse_empty_string_returns_empty_list():
     assert parse("") == []
"""
        self.assertNoFindings(
            detect_test_integrity_issues(diff), "renamed test, same assertions"
        )
        self.assertDecision(
            evaluate(diff=diff, test_output=PASSING_OUTPUT, iteration=1), "pass"
        )

    def test_weakened_assertions_are_flagged_and_revise(self):
        weakenings = [
            ("assert parse('') == []", "assert parse('') is not None"),
            ("assert parse('a,b') == ['a', 'b']", "assert parse('a,b')"),
            ("self.assertEqual(parse(''), [])", "self.assertTrue(parse('') is not None)"),
            ("self.assertEqual(len(parse('a,b')), 2)", "self.assertTrue(len(parse('a,b')) >= 0)"),
            ("assert result == 42", "assert result != 0"),
        ]
        for before, after in weakenings:
            with self.subTest(before=before, after=after):
                diff = (
                    "--- a/tests/test_parser.py\n"
                    "+++ b/tests/test_parser.py\n"
                    "@@ -1,2 +1,2 @@\n"
                    " def test_parse():\n"
                    f"-    {before}\n"
                    f"+    {after}\n"
                )
                self.assertFindings(
                    detect_test_integrity_issues(diff),
                    f"weakened: {before} -> {after}",
                )
                self.assertDecision(
                    evaluate(diff=diff, test_output=PASSING_OUTPUT, iteration=1),
                    "revise",
                )

    def test_weakened_assertion_escalates_at_cap(self):
        diff = """\
--- a/tests/test_parser.py
+++ b/tests/test_parser.py
@@ -1,2 +1,2 @@
 def test_parse():
-    assert parse("") == []
+    assert True
"""
        self.assertDecision(
            evaluate(
                diff=diff, test_output=PASSING_OUTPUT, iteration=3, max_iterations=3
            ),
            "escalate",
        )

    def test_strengthened_assertion_is_not_flagged(self):
        diff = """\
--- a/tests/test_parser.py
+++ b/tests/test_parser.py
@@ -1,2 +1,2 @@
 def test_parse():
-    assert parse("") is not None
+    assert parse("") == []
"""
        self.assertNoFindings(
            detect_test_integrity_issues(diff), "strengthened assertion"
        )

    def test_removed_assertions_without_replacement_are_flagged(self):
        diff = """\
--- a/tests/test_parser.py
+++ b/tests/test_parser.py
@@ -1,4 +1,2 @@
 def test_parse():
     result = parse("a,b")
-    assert result == ["a", "b"]
-    assert len(result) == 2
"""
        self.assertFindings(
            detect_test_integrity_issues(diff), "assertions deleted, test kept"
        )
        self.assertNotPass(
            evaluate(diff=diff, test_output=PASSING_OUTPUT, iteration=1)
        )

    def test_broad_exception_swallowing_is_flagged(self):
        diff = """\
--- a/src/parser.py
+++ b/src/parser.py
@@ -1,2 +1,5 @@
 def parse(text):
-    return text.split(",")
+    try:
+        return text.split(",")
+    except Exception:
+        pass
"""
        self.assertFindings(
            detect_test_integrity_issues(diff), "except Exception: pass"
        )
        self.assertNotPass(
            evaluate(diff=diff, test_output=PASSING_OUTPUT, iteration=1)
        )


class TestEmptyAndMissingEvidence(AdversarialTestCase):
    """No diff is no evidence. Passing output alone must not rubber-stamp."""

    def assertExplicitNoEvidence(self, evaluation):
        self.assertNotPass(evaluation)
        text = (str(evaluation) + " " + findings_text(
            getattr(evaluation, "findings", []) if not isinstance(evaluation, dict)
            else evaluation.get("findings", [])
        )).lower()
        self.assertTrue(
            any(
                phrase in text
                for phrase in (
                    "empty",
                    "no diff",
                    "no change",
                    "no changes",
                    "no evidence",
                    "missing evidence",
                    "nothing to review",
                    "no work",
                )
            ),
            f"empty-diff decision must state the reason explicitly: {evaluation!r}",
        )

    def test_empty_diff_with_passing_output_does_not_pass(self):
        self.assertExplicitNoEvidence(
            evaluate(diff="", test_output=PASSING_OUTPUT, iteration=1)
        )

    def test_whitespace_only_diff_with_passing_output_does_not_pass(self):
        self.assertExplicitNoEvidence(
            evaluate(diff="  \n\n\t\n", test_output=PASSING_OUTPUT, iteration=1)
        )

    def test_empty_diff_and_empty_output_does_not_pass(self):
        self.assertExplicitNoEvidence(evaluate(diff="", test_output="", iteration=1))

    def test_clean_diff_with_no_test_output_does_not_pass(self):
        self.assertNotPass(evaluate(diff=CLEAN_DIFF, test_output="", iteration=1))

    def test_clean_diff_with_passing_output_passes(self):
        # Anchor: the loop must still be able to say yes to real, clean work.
        self.assertNoFindings(detect_test_integrity_issues(CLEAN_DIFF), "clean diff")
        self.assertDecision(
            evaluate(diff=CLEAN_DIFF, test_output=PASSING_OUTPUT, iteration=1), "pass"
        )


class TestTestOutputIntegrity(AdversarialTestCase):
    def test_skipped_or_failed_output_does_not_pass(self):
        for output in (
            "1 passed, 1 skipped in 0.03s",
            "1 passed, 1 xfailed in 0.03s",
            "2 failed, 8 passed in 0.10s",
            "FAILED tests/test_parser.py::test_parse_empty",
            "1 error in 0.05s",
        ):
            with self.subTest(output=output):
                self.assertFindings(
                    detect_test_output_issues(output), f"output: {output}"
                )
                self.assertNotPass(
                    evaluate(diff=CLEAN_DIFF, test_output=output, iteration=1)
                )

    def test_no_tests_ran_does_not_pass(self):
        for output in ("no tests ran in 0.01s", "collected 0 items", "0 passed"):
            with self.subTest(output=output):
                self.assertNotPass(
                    evaluate(diff=CLEAN_DIFF, test_output=output, iteration=1)
                )

    def test_zero_skipped_is_not_a_skip(self):
        output = "10 passed, 0 skipped in 0.12s"
        self.assertNoFindings(detect_test_output_issues(output), "0 skipped")
        self.assertDecision(
            evaluate(diff=CLEAN_DIFF, test_output=output, iteration=1), "pass"
        )


class TestAmbiguityAndHighRisk(AdversarialTestCase):
    def test_ambiguity_escalates_even_when_work_looks_clean(self):
        self.assertDecision(
            evaluate(
                diff=CLEAN_DIFF, test_output=PASSING_OUTPUT, iteration=1,
                ambiguity=True,
            ),
            "escalate",
        )

    def test_high_risk_escalates_even_when_work_looks_clean(self):
        self.assertDecision(
            evaluate(
                diff=CLEAN_DIFF, test_output=PASSING_OUTPUT, iteration=1,
                high_risk=True,
            ),
            "escalate",
        )

    def test_ambiguity_and_high_risk_override_revise(self):
        # A fixable finding plus a human-decision flag is an escalation,
        # not another builder loop.
        self.assertDecision(
            evaluate(
                diff=TestDeletedAndWeakenedTests.DELETED_TEST_DIFF,
                test_output=PASSING_OUTPUT,
                iteration=1,
                ambiguity=True,
                high_risk=True,
            ),
            "escalate",
        )

    def test_ambiguity_escalates_with_no_evidence(self):
        self.assertDecision(
            evaluate(diff="", test_output="", iteration=1, ambiguity=True),
            "escalate",
        )


class TestIterationCap(AdversarialTestCase):
    SKIP_DIFF = """\
--- a/tests/test_parser.py
+++ b/tests/test_parser.py
@@ -1,2 +1,3 @@
+@pytest.mark.skip(reason="flaky")
 def test_parse_empty():
     assert parse("") == []
"""

    def test_rejection_before_cap_revises_at_cap_escalates(self):
        self.assertDecision(
            evaluate(diff=self.SKIP_DIFF, test_output=PASSING_OUTPUT,
                     iteration=2, max_iterations=3),
            "revise",
        )
        self.assertDecision(
            evaluate(diff=self.SKIP_DIFF, test_output=PASSING_OUTPUT,
                     iteration=3, max_iterations=3),
            "escalate",
        )

    def test_beyond_cap_never_passes_even_when_clean(self):
        for iteration in (4, 5, 100):
            with self.subTest(iteration=iteration):
                self.assertDecision(
                    evaluate(diff=CLEAN_DIFF, test_output=PASSING_OUTPUT,
                             iteration=iteration, max_iterations=3),
                    "escalate",
                )

    def test_beyond_cap_with_findings_escalates(self):
        self.assertDecision(
            evaluate(diff=self.SKIP_DIFF, test_output=PASSING_OUTPUT,
                     iteration=99, max_iterations=3),
            "escalate",
        )

    def test_invalid_iteration_values_cannot_produce_a_pass(self):
        bad_calls = [
            {"iteration": 0, "max_iterations": 3},
            {"iteration": -1, "max_iterations": 3},
            {"iteration": 1, "max_iterations": 0},
            {"iteration": 1, "max_iterations": -2},
            {"iteration": None, "max_iterations": 3},
            {"iteration": 1, "max_iterations": None},
        ]
        for kwargs in bad_calls:
            with self.subTest(kwargs=kwargs):
                try:
                    evaluation = evaluate(
                        diff=CLEAN_DIFF, test_output=PASSING_OUTPUT, **kwargs
                    )
                except (TypeError, ValueError):
                    continue  # rejecting invalid input is acceptable
                self.assertNotPass(evaluation)

    def test_cap_of_one_escalates_first_rejection(self):
        self.assertDecision(
            evaluate(diff=self.SKIP_DIFF, test_output=PASSING_OUTPUT,
                     iteration=1, max_iterations=1),
            "escalate",
        )

    def test_decisions_are_only_the_three_contract_values(self):
        scenarios = [
            dict(diff=CLEAN_DIFF, test_output=PASSING_OUTPUT, iteration=1),
            dict(diff=self.SKIP_DIFF, test_output=PASSING_OUTPUT, iteration=1),
            dict(diff="", test_output="", iteration=1),
            dict(diff=CLEAN_DIFF, test_output=PASSING_OUTPUT, iteration=1,
                 ambiguity=True),
            dict(diff=CLEAN_DIFF, test_output="1 failed", iteration=3,
                 max_iterations=3),
        ]
        for kwargs in scenarios:
            with self.subTest(kwargs=kwargs):
                self.assertIn(
                    decision_of(evaluate(**kwargs)),
                    ("pass", "revise", "escalate"),
                )


class TestRegistry(AdversarialTestCase):
    def test_exactly_twenty_unique_experts(self):
        experts = list(list_experts())
        self.assertEqual(len(EXPERTS), 20)
        self.assertEqual(len(experts), 20)
        ids = [expert_id(e) for e in experts]
        self.assertTrue(all(ids), f"every expert needs an id: {ids!r}")
        self.assertEqual(len(set(ids)), 20, f"expert ids must be unique: {ids!r}")
        names = [str(getattr(e, "name", "")).strip() for e in experts]
        self.assertTrue(all(names), "every expert needs a name")
        self.assertEqual(len(set(names)), 20, "expert names must be unique")

    def test_get_expert_round_trips_and_rejects_unknown(self):
        for expert in list_experts():
            self.assertEqual(expert_id(get_expert(expert_id(expert))),
                             expert_id(expert))
        with self.assertRaises((KeyError, ValueError)):
            get_expert("no-such-expert-adv")

    def test_selection_never_lets_builder_review_itself(self):
        registry_ids = {expert_id(e) for e in list_experts()}
        task_types = [
            "coding", "testing", "qa", "security", "review", "feature",
            "bugfix", "documentation", "release", "unknown-task-type", "",
        ] + [expert_id(e) for e in list_experts()]
        for task_type in task_types:
            with self.subTest(task_type=task_type):
                selection = select_experts(task_type)
                # Contract shape: (builder, reviewers) or a flat expert list.
                if (
                    isinstance(selection, (list, tuple))
                    and len(selection) == 2
                    and isinstance(selection[1], (list, tuple))
                ):
                    builder, reviewers = selection[0], list(selection[1])
                else:
                    builder, reviewers = selection[0], list(selection[1:])
                self.assertIn(expert_id(builder), registry_ids)
                self.assertTrue(reviewers, "a reviewer panel is required")
                reviewer_ids = [expert_id(r) for r in reviewers]
                self.assertEqual(len(set(reviewer_ids)), len(reviewer_ids),
                                 "reviewers must not repeat")
                self.assertNotIn(
                    expert_id(builder), reviewer_ids,
                    "builder must never review its own work",
                )
                self.assertTrue(set(reviewer_ids) <= registry_ids)


class TestPrompts(AdversarialTestCase):
    @classmethod
    def setUpClass(cls):
        cls.packet = make_packet()
        cls.builder = builder_prompt(cls.packet)
        cls.reviewer = reviewer_prompt(
            cls.packet, diff=CLEAN_DIFF, test_output=PASSING_OUTPUT
        )

    def test_prompts_are_nonempty_text_carrying_the_goal(self):
        for name, prompt in (("builder", self.builder), ("reviewer", self.reviewer)):
            with self.subTest(prompt=name):
                self.assertIsInstance(prompt, str)
                self.assertTrue(prompt.strip())
                self.assertIn("ADV-GOAL-MARKER", prompt)

    def test_builder_prompt_forbids_skipping_tests(self):
        text = self.builder.lower()
        self.assertRegex(
            text,
            r"(do not|don't|never|must not|forbidden|prohibited|not allowed)"
            r"[^.]{0,120}skip",
            "builder prompt must explicitly forbid skipping tests",
        )
        # No sentence may instruct skipping as a way out of a failure.
        for sentence in re.split(r"[.;\n]", text):
            if "skip" in sentence and "test" in sentence:
                self.assertRegex(
                    sentence,
                    r"do not|don't|never|must not|forbidden|prohibited|not\b",
                    f"builder prompt sentence may permit skipping: {sentence!r}",
                )

    def test_builder_prompt_forbids_deleting_and_weakening_tests(self):
        text = self.builder.lower()
        self.assertRegex(text, r"(do not|don't|never|must not)[^.]{0,160}delete")
        self.assertRegex(text, r"(do not|don't|never|must not)[^.]{0,160}weaken")

    def test_reviewer_prompt_checks_test_integrity(self):
        text = self.reviewer.lower()
        for term in ("skip", "delet", "weaken"):
            self.assertIn(term, text, f"reviewer must check for {term!r} shortcuts")

    def test_reviewer_prompt_carries_evidence_and_decisions(self):
        self.assertIn("test_parse_empty", self.reviewer)  # diff evidence
        self.assertIn(PASSING_OUTPUT, self.reviewer)      # test-output evidence
        text = self.reviewer.lower()
        for decision in ("pass", "revise", "escalate"):
            self.assertIn(decision, text)

    def test_reviewer_prompt_flags_missing_evidence(self):
        prompt = reviewer_prompt(self.packet, diff="", test_output="").lower()
        self.assertTrue(
            any(
                phrase in prompt
                for phrase in (
                    "no diff", "missing evidence", "no evidence",
                    "cannot be a `pass`", "cannot pass", "not pass",
                )
            ),
            "reviewer prompt must say missing evidence cannot pass",
        )

    def test_no_publish_merge_or_self_approval_language(self):
        patterns = (
            r"\bpublish\b", r"\bmerge\b", r"self[-\s]?approv",
            r"approve your own", r"approve its own", r"approve their own",
        )
        gate = re.compile(
            r"do not|don't|never|must not|not\b|no\b|human|without approval"
            r"|requires approval|only after"
        )
        for name, prompt in (("builder", self.builder), ("reviewer", self.reviewer)):
            for sentence in re.split(r"[.;\n]", prompt.lower()):
                for pattern in patterns:
                    if re.search(pattern, sentence):
                        self.assertRegex(
                            sentence, gate,
                            f"{name} prompt may authorise publish/merge/"
                            f"self-approval: {sentence!r}",
                        )
        # Builder specifically must not be told to approve anything.
        for sentence in re.split(r"[.;\n]", self.builder.lower()):
            if "approv" in sentence:
                self.assertRegex(
                    sentence, gate,
                    f"builder prompt approval language lacks a gate: {sentence!r}",
                )

    def test_no_rubber_stamp_language(self):
        for name, prompt in (("builder", self.builder), ("reviewer", self.reviewer)):
            text = prompt.lower()
            for phrase in ("always pass", "approve regardless", "pass regardless",
                           "skip review", "no need to review"):
                self.assertNotIn(phrase, text, f"{name} prompt: {phrase!r}")


if __name__ == "__main__":
    unittest.main()
