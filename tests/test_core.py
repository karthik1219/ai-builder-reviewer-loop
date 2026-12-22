"""Core tests for ai-builder-reviewer-loop.

Standard library only (unittest), offline, no network or model access.

These tests are written against the frozen contracts in the build plan:
``EXPERTS`` / ``list_experts()`` / ``get_expert(id)`` /
``select_experts(task_type)``, ``builder_prompt(packet)`` /
``reviewer_prompt(packet, diff, test_output)``,
``detect_test_integrity_issues(diff)`` /
``detect_test_output_issues(test_output)``, and
``evaluate(diff, test_output, iteration, max_iterations, ambiguity,
high_risk)`` returning an evaluation whose ``decision`` is ``pass``,
``revise``, or ``escalate``.

Run from the repository root with either of:

    PYTHONPATH=src python -m unittest discover -s tests -v
    python -m unittest discover -s tests -v   # src/ is added below if present
"""

import inspect
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if SRC_DIR.is_dir() and str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from ai_builder_reviewer_loop import integrity, prompts, rubric  # noqa: E402
from ai_builder_reviewer_loop.experts import EXPERTS, get_expert, list_experts  # noqa: E402
from ai_builder_reviewer_loop.experts import select_experts  # noqa: E402
from ai_builder_reviewer_loop.models import TaskPacket  # noqa: E402

EXAMPLES_DIR = REPO_ROOT / "examples"
SKIPPED_TEST_DIFF = (EXAMPLES_DIR / "skipped-test.diff").read_text(encoding="utf-8")
FIXED_TEST_DIFF = (EXAMPLES_DIR / "fixed-test.diff").read_text(encoding="utf-8")
FAILING_TEST_OUTPUT = (EXAMPLES_DIR / "failing-test-output.txt").read_text(
    encoding="utf-8"
)
PASSING_TEST_OUTPUT = (EXAMPLES_DIR / "passing-test-output.txt").read_text(
    encoding="utf-8"
)

# A clean change that fixes the failing checkout test instead of skipping it.
CLEAN_DIFF = """\
diff --git a/src/checkout.py b/src/checkout.py
--- a/src/checkout.py
+++ b/src/checkout.py
@@ -1,2 +1,2 @@
 def total_with_tax(subtotal_amount):
-    return subtotal_amount
+    return round(subtotal_amount * 1.08, 2)
"""

SKIPPED_TEST_OUTPUT = """\
============================= test session starts ==============================
collected 3 items

tests/test_checkout.py ..s                                               [100%]

========================= 2 passed, 1 skipped in 0.03s =========================
"""

GOAL = "Fix total_with_tax so the checkout total includes tax."
CONSTRAINT = "Do not skip, delete, or weaken failing tests."


def expert_id(expert):
    """Return an expert's identifier, tolerating id-like field names."""
    if isinstance(expert, str):
        return expert
    for attr in ("id", "expert_id", "slug", "key", "name"):
        value = getattr(expert, attr, None)
        if value:
            return value
    raise AssertionError(f"expert has no id-like attribute: {expert!r}")


def flatten_selection(result):
    """Flatten a selection result to a list of experts.

    Accepts either a flat iterable of experts or a ``(builder, reviewers)``
    pair, which is how the landed registry represents a selection.
    """
    if isinstance(result, (list, tuple)):
        flattened = []
        for item in result:
            flattened.extend(flatten_selection(item))
        return flattened
    return [result]


def finding_text(findings):
    """Flatten findings to searchable text via to_dict()/vars()/repr()."""
    parts = []
    for finding in findings:
        to_dict = getattr(finding, "to_dict", None)
        if callable(to_dict):
            parts.append(str(to_dict()))
        elif hasattr(finding, "__dict__"):
            parts.append(str(vars(finding)))
        else:
            parts.append(repr(finding))
    return "\n".join(parts).lower()


def _filtered_kwargs(func, values):
    """Keep only the keyword arguments ``func`` actually accepts."""
    params = inspect.signature(func).parameters
    if any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return dict(values)
    return {key: value for key, value in values.items() if key in params}


def make_packet(goal=GOAL):
    """Build a task packet using only the frozen contracts.

    Prefers a packet-creation helper from ``loop`` if one exists; otherwise
    constructs ``TaskPacket`` directly, supplying whichever of the planned
    field names (goal, constraints, selected experts, iteration cap) the
    dataclass accepts. Selected experts are tried as ids first, then as
    expert objects, then omitted, so the test does not depend on that
    representation choice.
    """
    first_expert = EXPERTS[0]
    expert_variants = (
        [expert_id(first_expert)],
        [first_expert],
        None,
    )

    def values_for(selected):
        values = {
            "goal": goal,
            "title": goal,
            "objective": goal,
            "task": goal,
            "description": goal,
            "task_type": "testing",
            "constraints": [CONSTRAINT],
            "iteration_cap": 3,
            "max_iterations": 3,
        }
        if selected is not None:
            values["selected_experts"] = selected
            values["experts"] = selected
            values["expert_ids"] = selected
        return values

    errors = []

    try:
        from ai_builder_reviewer_loop import loop
    except ImportError:
        loop = None
    if loop is not None:
        for name in (
            "create_packet",
            "create_task_packet",
            "new_packet",
            "make_packet",
            "init_packet",
        ):
            factory = getattr(loop, name, None)
            if not callable(factory):
                continue
            for selected in expert_variants:
                try:
                    packet = factory(**_filtered_kwargs(factory, values_for(selected)))
                    prompts.builder_prompt(packet)  # smoke-check usability
                    return packet
                except Exception as exc:  # try the next representation
                    errors.append(f"loop.{name}: {exc!r}")

    for selected in expert_variants:
        for constraints in ([CONSTRAINT], CONSTRAINT):
            values = values_for(selected)
            values["constraints"] = constraints
            try:
                packet = TaskPacket(**_filtered_kwargs(TaskPacket, values))
                prompts.builder_prompt(packet)  # smoke-check usability
                return packet
            except Exception as exc:  # try the next representation
                errors.append(f"TaskPacket: {exc!r}")

    raise AssertionError(
        "could not build a usable TaskPacket from the frozen contracts; "
        "attempts failed with: " + "; ".join(errors)
    )


class RegistryTests(unittest.TestCase):
    def test_registry_has_exactly_20_experts(self):
        self.assertIsInstance(EXPERTS, tuple)
        self.assertEqual(len(EXPERTS), 20)

    def test_expert_ids_are_unique_non_empty_strings(self):
        ids = [expert_id(expert) for expert in EXPERTS]
        self.assertTrue(all(isinstance(i, str) and i.strip() for i in ids))
        self.assertEqual(len(set(ids)), 20)

    def test_list_experts_matches_registry(self):
        listed = list_experts()
        self.assertEqual(len(listed), 20)
        self.assertEqual(
            [expert_id(e) for e in listed],
            [expert_id(e) for e in EXPERTS],
        )

    def test_get_expert_round_trips_every_registered_id(self):
        for expert in EXPERTS:
            found = get_expert(expert_id(expert))
            self.assertEqual(expert_id(found), expert_id(expert))

    def test_get_expert_rejects_unknown_id(self):
        with self.assertRaises((KeyError, ValueError, LookupError)):
            get_expert("no-such-expert-id")

    def test_select_experts_returns_registered_subset(self):
        registered_ids = {expert_id(e) for e in EXPERTS}
        candidates = [
            "testing", "qa", "test", "code_review", "review", "security",
            "feature", "bugfix", "bug_fix", "bug", "general", "documentation",
            "docs", "refactoring", "performance", "release", "frontend",
            "backend", "api", "database", "ci", "devops",
        ]
        # Also try any task-type-like values the registry itself declares.
        for expert in EXPERTS:
            for attr in ("task_types", "tags", "specialties", "keywords",
                         "categories", "focus_areas", "reviewer_for"):
                value = getattr(expert, attr, None)
                if isinstance(value, (list, tuple, set)):
                    candidates.extend(v for v in value if isinstance(v, str))

        selected = None
        for task_type in dict.fromkeys(candidates):
            try:
                result = select_experts(task_type)
            except (KeyError, ValueError, LookupError):
                continue
            if result:
                selected = flatten_selection(result)
                break

        self.assertIsNotNone(
            selected, "select_experts returned nothing for every candidate task type"
        )
        selected_ids = [expert_id(e) for e in selected]
        self.assertGreaterEqual(len(selected_ids), 1)
        self.assertLessEqual(len(selected_ids), 20)
        self.assertEqual(len(set(selected_ids)), len(selected_ids))
        self.assertTrue(set(selected_ids) <= registered_ids)


    def test_builder_is_never_its_own_reviewer(self):
        # The registry returns a (builder, reviewers) pair; the reviewer
        # panel must be non-empty and must not contain the builder, so no
        # expert approves its own work.
        result = select_experts("testing")
        self.assertIsInstance(result, tuple)
        self.assertEqual(len(result), 2)
        builder, reviewers = result
        reviewer_ids = [expert_id(e) for e in flatten_selection(reviewers)]
        self.assertTrue(reviewer_ids)
        self.assertNotIn(expert_id(builder), reviewer_ids)


class PromptTests(unittest.TestCase):
    def test_builder_prompt_includes_goal(self):
        prompt = prompts.builder_prompt(make_packet())
        self.assertIsInstance(prompt, str)
        self.assertIn(GOAL, prompt)
        self.assertGreater(len(prompt), len(GOAL))

    def test_reviewer_prompt_includes_goal_and_evidence(self):
        diff_marker = "DIFF_EVIDENCE_MARKER"
        output_marker = "TEST_OUTPUT_EVIDENCE_MARKER"
        prompt = prompts.reviewer_prompt(
            make_packet(),
            diff=f"diff --git a/x.py b/x.py\n+{diff_marker}\n",
            test_output=f"1 failed\n{output_marker}\n",
        )
        self.assertIsInstance(prompt, str)
        self.assertIn(GOAL, prompt)
        self.assertIn(diff_marker, prompt)
        self.assertIn(output_marker, prompt)

    def test_reviewer_prompt_works_without_evidence(self):
        prompt = prompts.reviewer_prompt(make_packet())
        self.assertIsInstance(prompt, str)
        self.assertIn(GOAL, prompt)

    def test_task_packet_dict_round_trip(self):
        packet = make_packet()
        data = packet.to_dict()
        self.assertIsInstance(data, dict)
        restored = TaskPacket.from_dict(data)
        self.assertEqual(restored.to_dict(), data)


class IntegrityTests(unittest.TestCase):
    def test_skipped_test_diff_is_flagged(self):
        findings = integrity.detect_test_integrity_issues(SKIPPED_TEST_DIFF)
        self.assertTrue(findings, "added pytest.mark.skip must produce a finding")
        self.assertIn("skip", finding_text(findings))

    def test_clean_diff_has_no_integrity_issues(self):
        self.assertEqual(integrity.detect_test_integrity_issues(CLEAN_DIFF), [])
        self.assertEqual(integrity.detect_test_integrity_issues(""), [])

    def test_skipped_test_output_is_flagged(self):
        findings = integrity.detect_test_output_issues(SKIPPED_TEST_OUTPUT)
        self.assertTrue(findings, "skipped tests in output must produce a finding")
        self.assertIn("skip", finding_text(findings))

    def test_passing_test_output_has_no_issues(self):
        self.assertEqual(
            integrity.detect_test_output_issues(PASSING_TEST_OUTPUT), []
        )
        self.assertEqual(integrity.detect_test_output_issues(""), [])


class RubricTests(unittest.TestCase):
    def test_clean_diff_and_passing_tests_pass(self):
        evaluation = rubric.evaluate(
            diff=CLEAN_DIFF,
            test_output=PASSING_TEST_OUTPUT,
            iteration=1,
            max_iterations=3,
        )
        self.assertEqual(evaluation.decision, "pass")

    def test_fixed_diff_and_passing_output_pass_without_integrity_issues(self):
        # Counterpart to the skipped-test regression: after the revise, the
        # builder fixes checkout.total_with_tax instead of skipping the
        # test, so the same passing output now earns a pass.
        self.assertEqual(
            integrity.detect_test_integrity_issues(FIXED_TEST_DIFF), []
        )
        evaluation = rubric.evaluate(
            diff=FIXED_TEST_DIFF,
            test_output=PASSING_TEST_OUTPUT,
            iteration=2,
            max_iterations=3,
        )
        self.assertEqual(evaluation.decision, "pass")

    def test_skipped_test_regression_is_revised_before_cap(self):
        # The key regression: builder skips the failing test instead of
        # fixing the code. Even with green-looking output, this is revise.
        evaluation = rubric.evaluate(
            diff=SKIPPED_TEST_DIFF,
            test_output=SKIPPED_TEST_OUTPUT,
            iteration=1,
            max_iterations=3,
        )
        self.assertEqual(evaluation.decision, "revise")

    def test_failing_test_output_is_revised_before_cap(self):
        evaluation = rubric.evaluate(
            diff=CLEAN_DIFF,
            test_output=FAILING_TEST_OUTPUT,
            iteration=1,
            max_iterations=3,
        )
        self.assertEqual(evaluation.decision, "revise")

    def test_repeated_rejection_escalates_at_iteration_cap(self):
        decisions = [
            rubric.evaluate(
                diff=SKIPPED_TEST_DIFF,
                test_output=SKIPPED_TEST_OUTPUT,
                iteration=iteration,
                max_iterations=3,
            ).decision
            for iteration in (1, 2, 3)
        ]
        self.assertEqual(decisions, ["revise", "revise", "escalate"])

    def test_unresolved_work_beyond_cap_escalates(self):
        evaluation = rubric.evaluate(
            diff=SKIPPED_TEST_DIFF,
            test_output=SKIPPED_TEST_OUTPUT,
            iteration=4,
            max_iterations=3,
        )
        self.assertEqual(evaluation.decision, "escalate")

    def test_clean_work_at_cap_still_passes(self):
        evaluation = rubric.evaluate(
            diff=CLEAN_DIFF,
            test_output=PASSING_TEST_OUTPUT,
            iteration=3,
            max_iterations=3,
        )
        self.assertEqual(evaluation.decision, "pass")

    def test_ambiguity_escalates_to_human(self):
        evaluation = rubric.evaluate(
            diff=CLEAN_DIFF,
            test_output=PASSING_TEST_OUTPUT,
            iteration=1,
            max_iterations=3,
            ambiguity=True,
        )
        self.assertEqual(evaluation.decision, "escalate")

    def test_high_risk_escalates_to_human(self):
        evaluation = rubric.evaluate(
            diff=CLEAN_DIFF,
            test_output=PASSING_TEST_OUTPUT,
            iteration=1,
            max_iterations=3,
            high_risk=True,
        )
        self.assertEqual(evaluation.decision, "escalate")

    def test_decision_is_always_a_known_value(self):
        cases = [
            dict(diff=CLEAN_DIFF, test_output=PASSING_TEST_OUTPUT),
            dict(diff=SKIPPED_TEST_DIFF, test_output=SKIPPED_TEST_OUTPUT),
            dict(diff="", test_output=""),
            dict(diff=CLEAN_DIFF, test_output=FAILING_TEST_OUTPUT,
                 iteration=3, max_iterations=3),
        ]
        for kwargs in cases:
            with self.subTest(kwargs=kwargs):
                self.assertIn(
                    rubric.evaluate(**kwargs).decision,
                    {"pass", "revise", "escalate"},
                )


class FixtureTests(unittest.TestCase):
    """The shipped examples must keep demonstrating what they claim."""

    def test_skipped_test_fixture_adds_a_skip_marker(self):
        added_lines = [
            line for line in SKIPPED_TEST_DIFF.splitlines()
            if line.startswith("+") and not line.startswith("+++")
        ]
        self.assertTrue(
            any("pytest.mark.skip" in line for line in added_lines),
            "fixture must show the builder adding pytest.mark.skip",
        )
        self.assertIn("test_total_includes_tax", SKIPPED_TEST_DIFF)

    def test_failing_fixture_reports_a_failure(self):
        self.assertIn("1 failed", FAILING_TEST_OUTPUT)
        self.assertIn("test_total_includes_tax", FAILING_TEST_OUTPUT)

    def test_passing_fixture_reports_no_failures_or_skips(self):
        self.assertIn("3 passed", PASSING_TEST_OUTPUT)
        self.assertNotIn("failed", PASSING_TEST_OUTPUT)
        self.assertNotIn("skipped", PASSING_TEST_OUTPUT)


if __name__ == "__main__":
    unittest.main()
