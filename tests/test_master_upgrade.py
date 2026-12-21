"""Master-repo upgrade tests: the 100-expert consensus, enforced.

Covers schema v2 provenance, guardrails, positive pass evidence,
separation of duties, reviewer verdicts, the closed revise loop,
human decisions, and packet verification.
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from ai_builder_reviewer_loop import cli  # noqa: E402
from ai_builder_reviewer_loop.guardrails import (  # noqa: E402
    changed_paths,
    detect_guardrail_issues,
    redact_secrets,
)
from ai_builder_reviewer_loop.loop import (  # noqa: E402
    create_packet,
    record_decision,
    record_evaluation,
)
from ai_builder_reviewer_loop.models import Evaluation, Finding, TaskPacket  # noqa: E402
from ai_builder_reviewer_loop.prompts import builder_prompt  # noqa: E402
from ai_builder_reviewer_loop.provenance import (  # noqa: E402
    evidence_manifest,
    verify_packet,
)
from ai_builder_reviewer_loop.rubric import evaluate  # noqa: E402

CLEAN_DIFF = "diff --git a/src/x.py b/src/x.py\n+++ b/src/x.py\n+x = 1\n"
PASSING = "3 passed in 0.10s\n"


class SchemaV2Tests(unittest.TestCase):
    def test_new_packet_is_schema_v2_with_record_fields(self):
        packet = create_packet(
            "Fix login",
            scope_paths=["src/"],
            accountable_human="Karthik",
            builder_actor="builder-1",
            reviewer_actor="reviewer-1",
        )
        data = packet.to_dict()
        self.assertEqual(data["schema_version"], 2)
        self.assertEqual(data["scope_paths"], ["src/"])
        self.assertEqual(data["accountable_human"], "Karthik")
        self.assertTrue(data["created_at"].endswith("Z"))

    def test_unknown_fields_round_trip_losslessly(self):
        packet = TaskPacket.from_dict(
            {"title": "x", "task": "y", "future_field": {"a": 1}}
        )
        self.assertEqual(packet.schema_version, 1)
        self.assertEqual(packet.to_dict()["future_field"], {"a": 1})

    def test_evidence_manifest_hashes_without_content(self):
        manifest = evidence_manifest(CLEAN_DIFF, PASSING, builder_actor="b")
        self.assertEqual(len(manifest["diff_sha256"]), 64)
        self.assertNotIn("x = 1", json.dumps(manifest))


class GuardrailTests(unittest.TestCase):
    def test_changed_paths(self):
        self.assertEqual(changed_paths(CLEAN_DIFF), ["src/x.py"])

    def test_ci_workflow_change_escalates(self):
        diff = (
            "diff --git a/.github/workflows/ci.yml b/.github/workflows/ci.yml\n"
            "+++ b/.github/workflows/ci.yml\n+      - run: true\n"
        )
        result = evaluate(diff=diff, test_output=PASSING)
        self.assertEqual(result.decision, "escalate")
        self.assertIn(
            "protected-path-change", [f.code for f in result.findings]
        )

    def test_secret_in_diff_escalates_and_redacts(self):
        diff = CLEAN_DIFF + "+KEY = 'AKIAIOSFODNN7EXAMPLE'\n"
        result = evaluate(diff=diff, test_output=PASSING)
        self.assertEqual(result.decision, "escalate")
        for finding in result.findings:
            self.assertNotIn("AKIAIOSFODNN7EXAMPLE", finding.evidence)
        self.assertIn("[REDACTED:aws-access-key]", redact_secrets(diff))

    def test_out_of_scope_change_is_major(self):
        findings = detect_guardrail_issues(CLEAN_DIFF, scope_paths=["docs/"])
        self.assertEqual([f.code for f in findings], ["out-of-scope-change"])


class RubricUpgradeTests(unittest.TestCase):
    def test_junk_test_output_cannot_pass(self):
        result = evaluate(diff=CLEAN_DIFF, test_output="trust me it works\n")
        self.assertEqual(result.decision, "revise")
        self.assertIn(
            "no-positive-pass-evidence", [f.code for f in result.findings]
        )

    def test_deselected_tests_cannot_pass(self):
        result = evaluate(
            diff=CLEAN_DIFF, test_output="3 passed, 40 deselected\n"
        )
        self.assertNotEqual(result.decision, "pass")

    def test_self_review_escalates(self):
        result = evaluate(
            diff=CLEAN_DIFF,
            test_output=PASSING,
            builder_actor="agent-1",
            reviewer_actor="agent-1",
        )
        self.assertEqual(result.decision, "escalate")

    def test_reviewer_verdict_revise_blocks_pass(self):
        result = evaluate(
            diff=CLEAN_DIFF,
            test_output=PASSING,
            reviewer_verdicts=[
                {"reviewer": "qa", "decision": "revise", "findings": []}
            ],
        )
        self.assertEqual(result.decision, "revise")

    def test_unparseable_verdict_never_passes(self):
        result = evaluate(
            diff=CLEAN_DIFF,
            test_output=PASSING,
            reviewer_verdicts=[{"reviewer": "qa", "decision": "lgtm"}],
        )
        self.assertNotEqual(result.decision, "pass")


class LoopUpgradeTests(unittest.TestCase):
    def test_revise_findings_reach_next_builder_prompt(self):
        packet = create_packet("Fix login")
        record_evaluation(
            packet,
            Evaluation(
                "revise",
                50,
                [Finding("major", "added-skip-marker", "Do not skip", "t.py")],
                "skip",
                1,
                3,
            ),
        )
        prompt = builder_prompt(packet)
        self.assertIn("added-skip-marker", prompt)
        self.assertIn("Do not skip", prompt)

    def test_third_repeat_finding_escalates(self):
        packet = create_packet("Fix login", max_iterations=5)
        finding = [Finding("major", "added-skip-marker", "Do not skip", "t.py")]
        for iteration in (1, 2):
            record_evaluation(
                packet, Evaluation("revise", 50, finding, "skip", iteration, 5)
            )
            self.assertEqual(packet.status, "revise")
        record_evaluation(
            packet, Evaluation("revise", 50, finding, "skip", 3, 5)
        )
        self.assertEqual(packet.status, "escalated")
        self.assertIn("no progress", packet.escalation_reason)

    def test_human_decide_resume_and_approve(self):
        packet = create_packet("Risky", max_iterations=3)
        record_evaluation(
            packet, Evaluation("escalate", 0, [], "needs human", 1, 3)
        )
        record_decision(packet, "resume", by="Karthik", reason="try again")
        self.assertEqual(packet.status, "revise")
        record_evaluation(
            packet, Evaluation("pass", 100, [], "clean", 2, 3)
        )
        record_decision(packet, "approve", by="Karthik", reason="checked")
        self.assertEqual(
            [d["kind"] for d in packet.decisions], ["resume", "approve"]
        )
        self.assertTrue(all(d["by"] and d["at"] for d in packet.decisions))

    def test_verify_detects_tampered_history(self):
        packet = create_packet("Fix login")
        entry = Evaluation("pass", 100, [], "clean", 1, 3).to_dict()
        entry["evidence"] = evidence_manifest(CLEAN_DIFF, PASSING)
        record_evaluation(packet, entry)
        self.assertEqual(verify_packet(packet.to_dict()), [])
        data = packet.to_dict()
        data["history"][0]["decision"] = "revise"
        problems = verify_packet(data)
        self.assertTrue(any("entry_hash mismatch" in p for p in problems))


class CliUpgradeTests(unittest.TestCase):
    def test_full_journey_init_evaluate_verify_decide(self):
        with tempfile.TemporaryDirectory() as tmp:
            packet = str(Path(tmp) / "packet.json")
            diff = Path(tmp) / "change.diff"
            diff.write_text(CLEAN_DIFF, encoding="utf-8")
            tests = Path(tmp) / "tests.txt"
            tests.write_text(PASSING, encoding="utf-8")
            self.assertEqual(
                cli.main(
                    [
                        "init", "Fix login", "--output", packet,
                        "--scope", "src/", "--accountable-human", "Karthik",
                        "--builder-actor", "builder-1",
                        "--reviewer-actor", "reviewer-1",
                        "--criterion", "login test passes",
                    ]
                ),
                0,
            )
            self.assertEqual(
                cli.main(
                    [
                        "evaluate", "--packet", packet,
                        "--diff-file", str(diff),
                        "--test-output-file", str(tests),
                        "--test-command", "pytest -q",
                        "--test-exit-code", "0",
                    ]
                ),
                0,
            )
            self.assertEqual(cli.main(["verify", packet]), 0)
            self.assertEqual(cli.main(["validate", packet]), 0)
            self.assertEqual(
                cli.main(
                    ["decide", packet, "approve", "--by", "Karthik",
                     "--reason", "evidence checked"]
                ),
                0,
            )
            data = json.loads(Path(packet).read_text(encoding="utf-8"))
            self.assertEqual(data["schema_version"], 2)
            self.assertIn("diff_sha256", data["history"][0]["evidence"])
            self.assertEqual(data["decisions"][0]["kind"], "approve")

    def test_packet_iteration_override_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            packet = str(Path(tmp) / "packet.json")
            self.assertEqual(cli.main(["init", "Fix", "--output", packet]), 0)
            self.assertEqual(
                cli.main(
                    ["evaluate", "--packet", packet, "--max-iterations", "99"]
                ),
                2,
            )


if __name__ == "__main__":
    unittest.main()
