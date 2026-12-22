"""Tests for ai_builder_reviewer_loop.loop (orchestration / scheduling).

Standard library only (unittest), offline, no network or model access.

Run from the repository root with either of:

    PYTHONPATH=src python -m unittest tests.test_loop -v
    python -m unittest discover -s tests -p test_loop.py -v
"""

import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if SRC_DIR.is_dir() and str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from ai_builder_reviewer_loop.experts import get_expert, select_experts  # noqa: E402
from ai_builder_reviewer_loop.loop import (  # noqa: E402
    create_packet,
    next_action,
    record_evaluation,
)
from ai_builder_reviewer_loop.models import Evaluation, Finding, TaskPacket  # noqa: E402


def make_evaluation(decision, summary="", iteration=1, max_iterations=3):
    return Evaluation(
        decision=decision,
        score=100 if decision == "pass" else 40,
        findings=[],
        summary=summary,
        iteration=iteration,
        max_iterations=max_iterations,
    )


class CreatePacketTests(unittest.TestCase):
    def test_defaults_pending_iteration_one_with_selected_experts(self):
        packet = create_packet("Fix the login redirect")
        builder, reviewers = select_experts("general")
        self.assertIsInstance(packet, TaskPacket)
        self.assertEqual(packet.task, "Fix the login redirect")
        self.assertEqual(packet.title, "Fix the login redirect")
        self.assertEqual(packet.task_type, "general")
        self.assertEqual(packet.status, "pending")
        self.assertEqual(packet.iteration, 1)
        self.assertEqual(packet.max_iterations, 3)
        self.assertEqual(packet.history, [])
        self.assertEqual(packet.escalation_reason, "")
        self.assertEqual(packet.builder, builder.id)
        self.assertEqual(packet.reviewers, [expert.id for expert in reviewers])
        # Builder is never its own reviewer, and ids are real experts.
        self.assertNotIn(packet.builder, packet.reviewers)
        self.assertTrue(packet.reviewers)
        for expert_id in [packet.builder, *packet.reviewers]:
            self.assertEqual(get_expert(expert_id).id, expert_id)

    def test_title_type_cap_and_lists_are_recorded(self):
        packet = create_packet(
            "Add a skipped-test check\nwith evidence in the report",
            title="  Integrity check  ",
            task_type="testing",
            max_iterations=5,
            constraints="stdlib only",
            acceptance_criteria=["rejects skipped tests", "  ", "escalates at cap"],
        )
        builder, reviewers = select_experts("testing")
        self.assertEqual(packet.title, "Integrity check")
        self.assertEqual(packet.builder, builder.id)
        self.assertEqual(packet.reviewers, [expert.id for expert in reviewers])
        self.assertEqual(packet.max_iterations, 5)
        self.assertEqual(packet.constraints, ["stdlib only"])
        self.assertEqual(
            packet.acceptance_criteria,
            ["rejects skipped tests", "escalates at cap"],
        )

    def test_title_derived_from_first_line_and_truncated(self):
        packet = create_packet("\n\n  First   line here  \nsecond line")
        self.assertEqual(packet.title, "First line here")
        long_packet = create_packet("word " * 40)
        self.assertLessEqual(len(long_packet.title), 80)
        self.assertTrue(long_packet.title.endswith("..."))

    def test_ids_do_not_collide_for_same_task(self):
        first = create_packet("Fix the login redirect")
        second = create_packet("Fix the login redirect")
        self.assertNotEqual(first.id, second.id)
        self.assertTrue(first.id.startswith("fix-the-login-redirect-"))

    def test_empty_task_type_falls_back_to_general(self):
        packet = create_packet("Do the thing", task_type="")
        self.assertEqual(packet.task_type, "general")
        self.assertTrue(packet.builder)

    def test_invalid_inputs_raise(self):
        with self.assertRaises(ValueError):
            create_packet("   ")
        with self.assertRaises(TypeError):
            create_packet(None)
        with self.assertRaises(ValueError):
            create_packet("Task", max_iterations=0)
        with self.assertRaises(TypeError):
            create_packet("Task", max_iterations=True)
        with self.assertRaises(TypeError):
            create_packet("Task", constraints=[123])

    def test_packet_round_trips_through_dict(self):
        packet = create_packet("Fix it", constraints=["no network"])
        record_evaluation(packet, make_evaluation("revise", "needs a test"))
        restored = TaskPacket.from_dict(packet.to_dict())
        self.assertEqual(restored.to_dict(), packet.to_dict())


class RecordEvaluationTests(unittest.TestCase):
    def test_pass_is_terminal_and_appends_history(self):
        packet = create_packet("Fix it")
        result = record_evaluation(packet, make_evaluation("pass", "clean"))
        self.assertIs(result, packet)
        self.assertEqual(packet.status, "passed")
        self.assertEqual(packet.iteration, 1)
        self.assertEqual(len(packet.history), 1)
        self.assertEqual(packet.history[0]["decision"], "pass")
        self.assertEqual(packet.history[0]["iteration"], 1)
        self.assertEqual(packet.history[0]["summary"], "clean")
        with self.assertRaises(ValueError):
            record_evaluation(packet, make_evaluation("revise", "again"))
        self.assertEqual(len(packet.history), 1)

    def test_revise_below_cap_increments_iteration(self):
        packet = create_packet("Fix it", max_iterations=3)
        record_evaluation(packet, make_evaluation("revise", "fix the test"))
        self.assertEqual(packet.status, "revise")
        self.assertEqual(packet.iteration, 2)
        record_evaluation(
            packet, make_evaluation("revise", "still failing", iteration=2)
        )
        self.assertEqual(packet.status, "revise")
        self.assertEqual(packet.iteration, 3)
        self.assertEqual(
            [entry["iteration"] for entry in packet.history], [1, 2]
        )

    def test_revise_at_cap_escalates_and_preserves_summary(self):
        packet = create_packet("Fix it", max_iterations=2)
        record_evaluation(packet, make_evaluation("revise", "first"))
        evaluation = make_evaluation(
            "revise", "test still skipped", iteration=2, max_iterations=2
        )
        record_evaluation(packet, evaluation)
        self.assertEqual(packet.status, "escalated")
        self.assertEqual(packet.iteration, 2)  # never exceeds the cap
        self.assertIn("Iteration cap reached (2 of 2)", packet.escalation_reason)
        self.assertIn("test still skipped", packet.escalation_reason)
        entry = packet.history[-1]
        self.assertEqual(entry["decision"], "escalate")
        self.assertEqual(entry["original_decision"], "revise")
        self.assertEqual(entry["escalation_reason"], packet.escalation_reason)
        # The caller's evaluation object is not mutated.
        self.assertEqual(evaluation.decision, "revise")

    def test_pass_at_cap_still_passes(self):
        packet = create_packet("Fix it", max_iterations=1)
        record_evaluation(packet, make_evaluation("pass", "clean"))
        self.assertEqual(packet.status, "passed")
        self.assertEqual(packet.escalation_reason, "")

    def test_escalate_preserves_reason_from_summary(self):
        packet = create_packet("Fix it")
        record_evaluation(
            packet, make_evaluation("escalate", "ambiguous requirements")
        )
        self.assertEqual(packet.status, "escalated")
        self.assertEqual(packet.escalation_reason, "ambiguous requirements")
        self.assertEqual(
            packet.history[0]["escalation_reason"], "ambiguous requirements"
        )
        with self.assertRaises(ValueError):
            record_evaluation(packet, make_evaluation("pass", "clean"))

    def test_escalate_without_summary_keeps_existing_reason(self):
        packet = create_packet("Fix it")
        packet.escalation_reason = "human asked to decide scope"
        record_evaluation(packet, make_evaluation("escalate", ""))
        self.assertEqual(
            packet.escalation_reason, "human asked to decide scope"
        )

    def test_escalate_without_any_reason_gets_plain_default(self):
        packet = create_packet("Fix it")
        record_evaluation(packet, make_evaluation("escalate", ""))
        self.assertIn("human lead", packet.escalation_reason)

    def test_mapping_evaluation_with_explicit_reason(self):
        packet = create_packet("Fix it")
        record_evaluation(
            packet,
            {
                "decision": "escalate",
                "score": 10,
                "summary": "summary text",
                "escalation_reason": "explicit reason",
                "findings": [],
            },
        )
        self.assertEqual(packet.status, "escalated")
        self.assertEqual(packet.escalation_reason, "explicit reason")

    def test_packet_iteration_is_authoritative_over_evaluation(self):
        packet = create_packet("Fix it", max_iterations=3)
        packet.iteration = 3
        # A stale evaluation claiming iteration 1 cannot dodge the cap.
        record_evaluation(
            packet, make_evaluation("revise", "still bad", iteration=1)
        )
        self.assertEqual(packet.status, "escalated")
        self.assertEqual(packet.history[0]["iteration"], 3)
        self.assertEqual(packet.history[0]["max_iterations"], 3)

    def test_pass_over_cap_escalates_and_never_passes(self):
        packet = create_packet("Fix it", max_iterations=3)
        packet.iteration = 4  # cap already exceeded before evaluation
        evaluation = make_evaluation(
            "pass", "looks clean now", iteration=4, max_iterations=3
        )
        record_evaluation(packet, evaluation)
        self.assertEqual(packet.status, "escalated")
        self.assertIn(
            "Iteration cap exceeded (4 of 3)", packet.escalation_reason
        )
        self.assertIn("late pass", packet.escalation_reason)
        self.assertIn("looks clean now", packet.escalation_reason)
        entry = packet.history[-1]
        self.assertEqual(entry["decision"], "escalate")
        self.assertEqual(entry["original_decision"], "pass")
        self.assertEqual(entry["iteration"], 4)
        self.assertEqual(entry["escalation_reason"], packet.escalation_reason)
        # Caller's evaluation is not mutated.
        self.assertEqual(evaluation.decision, "pass")

    def test_revise_and_escalate_over_cap_also_escalate(self):
        for decision in ("revise", "escalate"):
            with self.subTest(decision=decision):
                packet = create_packet("Fix it", max_iterations=2)
                packet.iteration = 5
                record_evaluation(
                    packet,
                    make_evaluation(
                        decision, "reviewer note", iteration=5,
                        max_iterations=2,
                    ),
                )
                self.assertEqual(packet.status, "escalated")
                self.assertEqual(packet.iteration, 5)  # no increment
                self.assertIn(
                    "Iteration cap exceeded (5 of 2)",
                    packet.escalation_reason,
                )
                self.assertIn("reviewer note", packet.escalation_reason)
                entry = packet.history[-1]
                self.assertEqual(entry["decision"], "escalate")
                if decision == "revise":
                    self.assertEqual(entry["original_decision"], "revise")
                else:
                    self.assertNotIn("original_decision", entry)

    def test_clean_pass_exactly_at_cap_after_revise_still_passes(self):
        packet = create_packet("Fix it", max_iterations=2)
        record_evaluation(packet, make_evaluation("revise", "fix it"))
        self.assertEqual(packet.iteration, 2)
        record_evaluation(
            packet, make_evaluation("pass", "clean", iteration=2)
        )
        self.assertEqual(packet.status, "passed")
        self.assertEqual(packet.escalation_reason, "")

    def test_legacy_terminal_statuses_are_recognized_not_reopened(self):
        for legacy in ("pass", "escalate"):
            with self.subTest(status=legacy):
                packet = create_packet("Fix it")
                packet.status = legacy
                with self.assertRaises(ValueError):
                    record_evaluation(
                        packet, make_evaluation("revise", "again")
                    )
                self.assertEqual(packet.history, [])
                self.assertEqual(packet.status, legacy)

    def test_written_statuses_are_canonical_task_statuses(self):
        from ai_builder_reviewer_loop.models import TASK_STATUSES

        packets = []
        passed = create_packet("Fix it")
        record_evaluation(passed, make_evaluation("pass", "clean"))
        packets.append(passed)
        revised = create_packet("Fix it")
        record_evaluation(revised, make_evaluation("revise", "fix it"))
        packets.append(revised)
        escalated = create_packet("Fix it")
        record_evaluation(escalated, make_evaluation("escalate", "human"))
        packets.append(escalated)
        for packet in packets:
            self.assertIn(packet.status, TASK_STATUSES)

    def test_findings_are_recorded_in_history(self):
        packet = create_packet("Fix it")
        evaluation = Evaluation(
            decision="revise",
            score=40,
            findings=[
                Finding(
                    severity="high",
                    code="test-skipped",
                    message="builder skipped the failing test",
                    evidence="+@pytest.mark.skip",
                )
            ],
            summary="skipped test",
        )
        record_evaluation(packet, evaluation)
        finding = packet.history[0]["findings"][0]
        self.assertEqual(finding["code"], "test-skipped")
        self.assertEqual(finding["evidence"], "+@pytest.mark.skip")

    def test_invalid_evaluation_raises_and_records_nothing(self):
        packet = create_packet("Fix it")
        with self.assertRaises(ValueError):
            record_evaluation(packet, {"decision": "maybe"})
        with self.assertRaises(TypeError):
            record_evaluation(packet, "revise")
        with self.assertRaises(TypeError):
            record_evaluation({"status": "pending"}, make_evaluation("pass"))
        self.assertEqual(packet.history, [])
        self.assertEqual(packet.status, "pending")


class NextActionTests(unittest.TestCase):
    def test_next_action_for_each_state(self):
        packet = create_packet("Fix it", max_iterations=2)
        self.assertTrue(next_action(packet).startswith("build:"))
        record_evaluation(packet, make_evaluation("revise", "fix it"))
        self.assertTrue(next_action(packet).startswith("revise:"))
        record_evaluation(
            packet, make_evaluation("revise", "still bad", iteration=2)
        )
        self.assertTrue(next_action(packet).startswith("escalate:"))
        self.assertIn("human lead", next_action(packet))

        passed = create_packet("Fix it")
        record_evaluation(passed, make_evaluation("pass", "clean"))
        self.assertTrue(next_action(passed).startswith("complete:"))

    def test_next_action_accepts_mapping_and_unknown_status(self):
        self.assertTrue(
            next_action({"status": "escalated"}).startswith("escalate:")
        )
        self.assertTrue(
            next_action({"status": "passed"}).startswith("complete:")
        )
        # Legacy status spellings are still recognized on input.
        self.assertTrue(
            next_action({"status": "pass"}).startswith("complete:")
        )
        self.assertTrue(
            next_action({"status": "escalate"}).startswith("escalate:")
        )
        self.assertTrue(next_action({"status": "weird"}).startswith("stop:"))


if __name__ == "__main__":
    unittest.main()
