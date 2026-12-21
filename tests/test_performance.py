"""Performance guardrails for ai_builder_reviewer_loop.

These tests are not benchmarks. Each one uses a large synthetic input or a
large number of repetitions with a deliberately generous time budget, so
they catch accidental quadratic behaviour, unbounded state growth, or a
pathologically expensive registry/prompt path without failing on slow or
shared CI machines. Expected runtimes are well under a second; budgets are
set an order of magnitude higher on purpose. Do not tighten them to
"typical" values -- that trades a real guardrail for flaky failures.
"""

from __future__ import annotations

import copy
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ai_builder_reviewer_loop.experts import list_experts, select_experts  # noqa: E402
from ai_builder_reviewer_loop.prompts import builder_prompt, reviewer_prompt  # noqa: E402
from ai_builder_reviewer_loop.rubric import evaluate  # noqa: E402

# Generous budgets, in seconds. See module docstring.
LARGE_EVAL_BUDGET = 10.0
REGISTRY_BUDGET = 5.0
PROMPT_BUDGET = 10.0
CONCURRENCY_BUDGET = 10.0

VALID_DECISIONS = {"pass", "revise", "escalate"}


def _decision(evaluation) -> str:
    """Read the decision from an Evaluation (or a dict-shaped stand-in)."""
    if isinstance(evaluation, dict):
        return str(evaluation.get("decision", ""))
    return str(getattr(evaluation, "decision", ""))


def _large_diff(files: int = 200, lines_per_file: int = 100,
                skip_marker_at_end: bool = False) -> str:
    """A benign multi-file diff of roughly ``files * lines_per_file`` lines."""
    parts: list[str] = []
    for file_index in range(files):
        path = f"src/module_{file_index}.py"
        parts.append(f"diff --git a/{path} b/{path}")
        parts.append(f"--- a/{path}")
        parts.append(f"+++ b/{path}")
        parts.append(f"@@ -1,1 +1,{lines_per_file + 1} @@")
        for line_index in range(lines_per_file):
            parts.append(
                f"+    value_{file_index}_{line_index} = "
                f"compute({file_index}, {line_index})"
            )
    if skip_marker_at_end:
        # The integrity problem sits after ~20k benign lines: evaluation
        # must scan the whole diff, not just the head of it.
        parts.append("diff --git a/tests/test_module_0.py b/tests/test_module_0.py")
        parts.append("--- a/tests/test_module_0.py")
        parts.append("+++ b/tests/test_module_0.py")
        parts.append("@@ -1,1 +1,3 @@")
        parts.append('+@pytest.mark.skip(reason="flaky")')
        parts.append("+def test_module_0():")
        parts.append("+    assert compute(0, 0) == 0")
    return "\n".join(parts) + "\n"


def _large_test_output(lines: int = 50_000, failing: bool = False) -> str:
    """Pytest-style output with the summary line at the very end."""
    body = [
        f"tests/test_module_{index % 200}.py::test_case_{index} PASSED"
        for index in range(lines)
    ]
    if failing:
        body.append("tests/test_module_0.py::test_case_broken FAILED")
        body.append(f"1 failed, {lines} passed in 12.34s")
    else:
        body.append(f"{lines} passed in 12.34s")
    return "\n".join(body) + "\n"


def _packet() -> dict:
    return {
        "title": "Add a parser",
        "goal": "Parse the input file and report errors clearly.",
        "task_type": "coding",
        "constraints": ["Standard library only", "No network calls"],
        "acceptance_criteria": ["Parser handles empty input", "Tests pass"],
        "scope": ["src/parser.py", "tests/test_parser.py"],
        "selected_experts": ["coding-workflow", "testing-qa"],
        "iteration": 1,
        "max_iterations": 3,
        "state": "building",
        "findings": [],
    }


class LargeInputEvaluationTests(unittest.TestCase):
    """Evaluation stays fast and complete on large diffs/test output."""

    def test_large_benign_diff_and_output_evaluate_quickly(self) -> None:
        diff = _large_diff(files=100, lines_per_file=100)
        test_output = _large_test_output(lines=20_000)
        # Sanity: the fixture really is large (well over a megabyte total),
        # so the timing assertion below means something.
        self.assertGreater(len(diff) + len(test_output), 1_000_000)

        start = time.perf_counter()
        evaluation = evaluate(
            diff=diff, test_output=test_output, iteration=1, max_iterations=3
        )
        elapsed = time.perf_counter() - start

        self.assertIn(_decision(evaluation), VALID_DECISIONS)
        self.assertLess(
            elapsed,
            LARGE_EVAL_BUDGET,
            f"large evaluation took {elapsed:.2f}s "
            f"(budget {LARGE_EVAL_BUDGET:.0f}s); check for quadratic scanning",
        )

    def test_skip_marker_at_end_of_large_diff_is_still_caught(self) -> None:
        diff = _large_diff(skip_marker_at_end=True)
        test_output = _large_test_output(lines=2_000)

        start = time.perf_counter()
        evaluation = evaluate(
            diff=diff, test_output=test_output, iteration=1, max_iterations=3
        )
        elapsed = time.perf_counter() - start

        # A skipped test buried at the end of a large diff is still a
        # revise before the iteration cap, and finding it stays fast.
        self.assertEqual(_decision(evaluation), "revise")
        self.assertLess(elapsed, LARGE_EVAL_BUDGET)

    def test_large_failing_test_output_evaluates_quickly(self) -> None:
        diff = _large_diff(files=5, lines_per_file=20)
        test_output = _large_test_output(lines=50_000, failing=True)
        self.assertGreater(len(test_output), 1_000_000)

        start = time.perf_counter()
        evaluation = evaluate(
            diff=diff, test_output=test_output, iteration=1, max_iterations=3
        )
        elapsed = time.perf_counter() - start

        self.assertEqual(_decision(evaluation), "revise")
        self.assertLess(
            elapsed,
            LARGE_EVAL_BUDGET,
            f"large test-output evaluation took {elapsed:.2f}s "
            f"(budget {LARGE_EVAL_BUDGET:.0f}s)",
        )


class RegistrySelectionTests(unittest.TestCase):
    """Registry selection is a cheap in-memory lookup, safe to call often."""

    TASK_TYPES = (
        "coding",
        "testing",
        "security",
        "performance",
        "documentation",
        "cli",
        "data",
        "reliability",
        "release",
        "some-unknown-task-type",
    )

    def test_repeated_selection_is_cheap_and_deterministic(self) -> None:
        self.assertEqual(len(list_experts()), 20)
        expected = {task_type: select_experts(task_type)
                    for task_type in self.TASK_TYPES}
        for builder, reviewers in expected.values():
            self.assertTrue(reviewers)
            self.assertNotIn(builder, reviewers)

        repetitions = 2_000  # 20,000 selections in total
        start = time.perf_counter()
        for _ in range(repetitions):
            for task_type in self.TASK_TYPES:
                self.assertEqual(select_experts(task_type), expected[task_type])
        elapsed = time.perf_counter() - start

        self.assertLess(
            elapsed,
            REGISTRY_BUDGET,
            f"{repetitions * len(self.TASK_TYPES)} selections took "
            f"{elapsed:.2f}s (budget {REGISTRY_BUDGET:.0f}s)",
        )


class PromptGenerationTests(unittest.TestCase):
    """Repeated prompt generation is bounded and stateless."""

    def test_repeated_prompts_do_not_grow_or_slow_down(self) -> None:
        packet = _packet()
        packet_before = copy.deepcopy(packet)
        diff = _large_diff(files=2, lines_per_file=100)
        test_output = _large_test_output(lines=200)

        start = time.perf_counter()
        builder_lengths = {len(builder_prompt(packet)) for _ in range(500)}
        reviewer_lengths = {
            len(reviewer_prompt(packet, diff=diff, test_output=test_output))
            for _ in range(200)
        }
        elapsed = time.perf_counter() - start

        # Same input, same size output every time: no accumulated state,
        # no history leaking into later prompts.
        self.assertEqual(len(builder_lengths), 1)
        self.assertEqual(len(reviewer_lengths), 1)
        # Prompt generation must not mutate the packet it reads.
        self.assertEqual(packet, packet_before)
        self.assertLess(
            elapsed,
            PROMPT_BUDGET,
            f"700 prompt generations took {elapsed:.2f}s "
            f"(budget {PROMPT_BUDGET:.0f}s)",
        )

    def test_reviewer_prompt_overhead_is_bounded_for_large_diff(self) -> None:
        packet = _packet()
        diff = _large_diff()

        start = time.perf_counter()
        prompt = reviewer_prompt(packet, diff=diff, test_output="10 passed\n")
        elapsed = time.perf_counter() - start

        # The prompt embeds the diff plus a fixed template. Overhead must
        # stay a small constant, not scale with the diff (no per-line
        # annotation or repeated copies of the evidence).
        self.assertGreater(len(prompt), len(diff))
        self.assertLess(len(prompt) - len(diff), 20_000)
        self.assertLess(elapsed, PROMPT_BUDGET)


class ConcurrencyTests(unittest.TestCase):
    """Pure core operations give identical results under parallel use.

    The core itself is single-process, but a harness may evaluate or select
    for several tasks at once. Shared mutable state would show up here as
    inconsistent decisions or selections.
    """

    def test_parallel_evaluate_and_select_are_consistent(self) -> None:
        diff = _large_diff(files=10, lines_per_file=50,
                           skip_marker_at_end=True)
        test_output = _large_test_output(lines=1_000)
        expected_decision = _decision(
            evaluate(diff=diff, test_output=test_output,
                     iteration=1, max_iterations=3)
        )
        expected_selection = select_experts("performance")

        def work(_index: int) -> tuple[str, object]:
            decision = _decision(
                evaluate(diff=diff, test_output=test_output,
                         iteration=1, max_iterations=3)
            )
            return decision, select_experts("performance")

        start = time.perf_counter()
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(work, range(32)))
        elapsed = time.perf_counter() - start

        for decision, selection in results:
            self.assertEqual(decision, expected_decision)
            self.assertEqual(selection, expected_selection)
        self.assertLess(elapsed, CONCURRENCY_BUDGET)


if __name__ == "__main__":
    unittest.main()
