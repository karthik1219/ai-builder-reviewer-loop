"""CLI tests for ai_builder_reviewer_loop.cli.

These tests stub the sibling modules (experts, prompts, rubric, loop,
storage, report) with small fakes that follow the frozen contracts in
BUILD_PLAN.md, so the CLI is tested on its own: argument handling,
plain/JSON output, helpful errors, and the 0/2/3/4 exit codes.

Standard-library unittest only; also collectable by pytest.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import sys
import tempfile
import types
import unittest
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
CLI_PATH = REPO_ROOT / "src" / "ai_builder_reviewer_loop" / "cli.py"
PACKAGE = "ai_builder_reviewer_loop"


# ---------------------------------------------------------------------------
# Fakes following the frozen contracts
# ---------------------------------------------------------------------------

@dataclass
class FakeExpert:
    id: str
    name: str
    focus: str
    reviewer_for: tuple = ()


@dataclass
class FakeFinding:
    code: str
    severity: str
    message: str

    def to_dict(self):
        return {"code": self.code, "severity": self.severity, "message": self.message}


@dataclass
class FakeEvaluation:
    decision: str
    findings: list = field(default_factory=list)
    summary: str = ""

    def to_dict(self):
        return {
            "decision": self.decision,
            "findings": [f.to_dict() for f in self.findings],
            "summary": self.summary,
        }


EXPERTS = [
    FakeExpert("testing-qa", "Testing / QA", "Checks test evidence.", ("bugfix",)),
    FakeExpert("code-review-workflow", "Code Review", "Reviews the diff.", ("bugfix",)),
    FakeExpert("coding-workflow", "Coding Workflow", "Builds the change.", ()),
]


def make_stub_modules() -> dict:
    experts = types.ModuleType(f"{PACKAGE}.experts")
    experts.list_experts = lambda: list(EXPERTS)

    def select_experts(task_type):
        # Mirrors experts.py: (builder, reviewers); unknown types fall
        # back to the general coding panel instead of failing.
        if task_type == "bugfix":
            return EXPERTS[0], (EXPERTS[1],)
        return EXPERTS[2], (EXPERTS[1], EXPERTS[0])

    experts.select_experts = select_experts

    prompts = types.ModuleType(f"{PACKAGE}.prompts")
    prompts.builder_prompt = lambda packet: (
        f"Build: {packet['title']}\nGoal: {packet['task']}\n"
    )

    def reviewer_prompt(packet, diff="", test_output=""):
        return (
            f"Review: {packet['title']}\n"
            f"Diff:\n{diff}\nTest output:\n{test_output}\n"
        )

    prompts.reviewer_prompt = reviewer_prompt

    rubric = types.ModuleType(f"{PACKAGE}.rubric")

    def evaluate(diff="", test_output="", iteration=1, max_iterations=3,
                 ambiguity=False, high_risk=False):
        findings = []
        if "skip" in diff or "xfail" in diff:
            findings.append(FakeFinding(
                "test-integrity", "high",
                "A failing test was skipped instead of fixed."))
        if "FAILED" in test_output:
            findings.append(FakeFinding(
                "tests-failing", "high", "Test output shows failures."))
        if ambiguity or high_risk:
            return FakeEvaluation(
                "escalate", findings, "A human lead decision is required.")
        if findings and iteration >= max_iterations:
            return FakeEvaluation(
                "escalate", findings, "Iteration cap reached with open findings.")
        if findings:
            return FakeEvaluation("revise", findings, "Fix the findings and retry.")
        return FakeEvaluation("pass", [], "No blocking findings.")

    rubric.evaluate = evaluate

    loop = types.ModuleType(f"{PACKAGE}.loop")

    def create_packet(title, task, task_type, max_iterations, builder, reviewers):
        return {
            "title": title,
            "task": task,
            "task_type": task_type,
            "builder": builder,
            "reviewers": list(reviewers),
            "max_iterations": max_iterations,
            "iteration": 1,
            "status": "pending",
            "history": [],
            "escalation_reason": "",
        }

    def record_evaluation(packet, evaluation):
        packet["history"].append(evaluation.to_dict())
        packet["status"] = {
            "pass": "passed", "revise": "revise", "escalate": "escalated",
        }[evaluation.decision]
        if evaluation.decision == "revise":
            packet["iteration"] += 1
        if evaluation.decision == "escalate":
            packet["escalation_reason"] = evaluation.summary
        return packet

    loop.create_packet = create_packet
    loop.record_evaluation = record_evaluation

    storage = types.ModuleType(f"{PACKAGE}.storage")

    def save_packet(packet, path):
        Path(path).write_text(json.dumps(packet, indent=2) + "\n", encoding="utf-8")

    def load_packet(path):
        return json.loads(Path(path).read_text(encoding="utf-8"))

    storage.save_packet = save_packet
    storage.load_packet = load_packet

    report = types.ModuleType(f"{PACKAGE}.report")
    report.text_report = lambda packet: (
        f"Task: {packet['title']}\nState: {packet['status']}\n"
    )
    report.html_report = lambda packet: (
        "<!DOCTYPE html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
        f"<title>{packet['title']}</title></head>"
        f"<body><h1>{packet['title']}</h1>"
        f"<p>State: {packet['status']}</p></body></html>\n"
    )

    return {
        f"{PACKAGE}.experts": experts,
        f"{PACKAGE}.prompts": prompts,
        f"{PACKAGE}.rubric": rubric,
        f"{PACKAGE}.loop": loop,
        f"{PACKAGE}.storage": storage,
        f"{PACKAGE}.report": report,
    }


def load_cli_module():
    spec = importlib.util.spec_from_file_location(f"{PACKAGE}.cli", CLI_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class CliTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cli = load_cli_module()

    def setUp(self):
        self._saved = {}
        stubs = make_stub_modules()
        # Stub package so relative imports resolve to the fakes, and any
        # real modules other tests imported are restored afterwards.
        package_stub = types.ModuleType(PACKAGE)
        package_stub.__path__ = [str(CLI_PATH.parent)]
        stubs[PACKAGE] = package_stub
        for name, module in stubs.items():
            self._saved[name] = sys.modules.get(name)
            sys.modules[name] = module
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()
        for name, original in self._saved.items():
            if original is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = original

    def run_cli(self, *argv):
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = self.cli.main(list(argv))
        return code, stdout.getvalue(), stderr.getvalue()

    def init_packet(self, *extra):
        packet_path = self.tmp / "packet.json"
        code, out, err = self.run_cli(
            "init", "Fix the login redirect",
            "--title", "Login fix",
            "--type", "bugfix",
            "--output", str(packet_path),
            "--max-iterations", "3",
            *extra,
        )
        self.assertEqual(code, 0, err)
        return packet_path, out

    # -- experts ---------------------------------------------------------

    def test_experts_plain(self):
        code, out, err = self.run_cli("experts")
        self.assertEqual(code, 0)
        self.assertIn("Expert roles:", out)
        self.assertIn("testing-qa - Testing / QA: Checks test evidence.", out)

    def test_experts_json(self):
        code, out, err = self.run_cli("experts", "--json")
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual([e["id"] for e in data],
                         ["testing-qa", "code-review-workflow", "coding-workflow"])

    # -- init ------------------------------------------------------------

    def test_init_creates_packet_and_prints_next_step(self):
        packet_path, out = self.init_packet()
        packet = json.loads(packet_path.read_text(encoding="utf-8"))
        self.assertEqual(packet["title"], "Login fix")
        self.assertEqual(packet["task"], "Fix the login redirect")
        self.assertEqual(packet["task_type"], "bugfix")
        self.assertEqual(packet["max_iterations"], 3)
        self.assertEqual(packet["builder"], "testing-qa")
        self.assertEqual(packet["reviewers"], ["code-review-workflow"])
        self.assertEqual(packet["status"], "pending")
        self.assertIn("Created task packet:", out)
        self.assertIn("--role builder", out)

    def test_init_defaults(self):
        packet_path = self.tmp / "nested" / "packet.json"
        code, out, err = self.run_cli(
            "init", "Write docs", "--output", str(packet_path))
        self.assertEqual(code, 0, err)
        packet = json.loads(packet_path.read_text(encoding="utf-8"))
        self.assertEqual(packet["title"], "Write docs")
        self.assertEqual(packet["task_type"], "general")
        self.assertEqual(packet["max_iterations"], 3)

    def test_init_refuses_overwrite_without_force(self):
        packet_path, _ = self.init_packet()
        code, out, err = self.run_cli(
            "init", "Other task", "--output", str(packet_path))
        self.assertEqual(code, 2)
        self.assertIn("already exists", err)
        self.assertIn("--force", err)
        code, out, err = self.run_cli(
            "init", "Other task", "--output", str(packet_path), "--force")
        self.assertEqual(code, 0, err)

    def test_init_unknown_type_uses_general_panel(self):
        # experts.select_experts falls back instead of failing.
        packet_path = self.tmp / "p.json"
        code, out, err = self.run_cli(
            "init", "Task", "--type", "nope", "--output", str(packet_path))
        self.assertEqual(code, 0, err)
        packet = json.loads(packet_path.read_text(encoding="utf-8"))
        self.assertEqual(packet["builder"], "coding-workflow")

    def test_init_rejects_zero_max_iterations(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as ctx:
                self.cli.main(["init", "Task", "--max-iterations", "0"])
        self.assertEqual(ctx.exception.code, 2)

    # -- prompt ----------------------------------------------------------

    def test_prompt_builder(self):
        packet_path, _ = self.init_packet()
        code, out, err = self.run_cli(
            "prompt", str(packet_path), "--role", "builder")
        self.assertEqual(code, 0, err)
        self.assertIn("Build: Login fix", out)

    def test_prompt_reviewer_includes_diff_and_test_output(self):
        packet_path, _ = self.init_packet()
        diff = self.tmp / "change.diff"
        diff.write_text("+fixed redirect\n", encoding="utf-8")
        tests = self.tmp / "tests.txt"
        tests.write_text("3 passed\n", encoding="utf-8")
        code, out, err = self.run_cli(
            "prompt", str(packet_path), "--role", "reviewer",
            "--diff-file", str(diff), "--test-output-file", str(tests))
        self.assertEqual(code, 0, err)
        self.assertIn("+fixed redirect", out)
        self.assertIn("3 passed", out)

    def test_prompt_missing_packet_is_helpful_error(self):
        code, out, err = self.run_cli(
            "prompt", str(self.tmp / "missing.json"), "--role", "builder")
        self.assertEqual(code, 2)
        self.assertIn("not found", err)
        self.assertIn("init", err)

    def test_prompt_requires_valid_role(self):
        packet_path, _ = self.init_packet()
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as ctx:
                self.cli.main(["prompt", str(packet_path), "--role", "boss"])
        self.assertEqual(ctx.exception.code, 2)

    # -- evaluate --------------------------------------------------------

    def write(self, name, text):
        path = self.tmp / name
        path.write_text(text, encoding="utf-8")
        return path

    def test_evaluate_pass_exit_0(self):
        diff = self.write("ok.diff", "+fixed redirect\n")
        tests = self.write("ok.txt", "3 passed\n")
        code, out, err = self.run_cli(
            "evaluate", "--diff-file", str(diff),
            "--test-output-file", str(tests))
        self.assertEqual(code, 0, err)
        self.assertIn("Decision: PASS", out)
        self.assertIn("Findings: none", out)

    def test_evaluate_skipped_test_revise_exit_3(self):
        diff = self.write("skip.diff", "+@pytest.mark.skip\n")
        code, out, err = self.run_cli("evaluate", "--diff-file", str(diff))
        self.assertEqual(code, 3)
        self.assertIn("Decision: REVISE", out)
        self.assertIn("skipped instead of fixed", out)

    def test_evaluate_escalates_at_iteration_cap_exit_4(self):
        diff = self.write("skip.diff", "+@pytest.mark.skip\n")
        code, out, err = self.run_cli(
            "evaluate", "--diff-file", str(diff),
            "--iteration", "3", "--max-iterations", "3")
        self.assertEqual(code, 4)
        self.assertIn("Decision: ESCALATE", out)
        self.assertIn("human lead", out)

    def test_evaluate_ambiguity_and_high_risk_escalate(self):
        for flag in ("--ambiguity", "--high-risk"):
            with self.subTest(flag=flag):
                code, out, err = self.run_cli("evaluate", flag)
                self.assertEqual(code, 4)
                self.assertIn("Decision: ESCALATE", out)

    def test_evaluate_json_is_machine_readable(self):
        diff = self.write("skip.diff", "+xfail\n")
        code, out, err = self.run_cli(
            "evaluate", "--diff-file", str(diff), "--json")
        self.assertEqual(code, 3)
        data = json.loads(out)
        self.assertEqual(data["decision"], "revise")
        self.assertEqual(data["exit_code"], 3)
        self.assertEqual(data["findings"][0]["code"], "test-integrity")

    def test_evaluate_with_packet_records_and_saves(self):
        packet_path, _ = self.init_packet()
        diff = self.write("skip.diff", "+@pytest.mark.skip\n")
        code, out, err = self.run_cli(
            "evaluate", "--packet", str(packet_path), "--diff-file", str(diff))
        self.assertEqual(code, 3, err)
        packet = json.loads(packet_path.read_text(encoding="utf-8"))
        self.assertEqual(packet["status"], "revise")
        self.assertEqual(packet["iteration"], 2)
        self.assertEqual(len(packet["history"]), 1)

    def test_evaluate_missing_diff_file_is_input_error(self):
        code, out, err = self.run_cli(
            "evaluate", "--diff-file", str(self.tmp / "nope.diff"))
        self.assertEqual(code, 2)
        self.assertIn("diff file not found", err)

    # -- status ----------------------------------------------------------

    def test_status_plain(self):
        packet_path, _ = self.init_packet()
        code, out, err = self.run_cli("status", str(packet_path))
        self.assertEqual(code, 0, err)
        self.assertIn("Task: Login fix", out)
        self.assertIn("State: pending", out)

    def test_status_json(self):
        packet_path, _ = self.init_packet()
        code, out, err = self.run_cli("status", str(packet_path), "--json")
        self.assertEqual(code, 0, err)
        data = json.loads(out)
        self.assertEqual(data["title"], "Login fix")
        self.assertEqual(data["status"], "pending")

    def test_status_writes_html_report(self):
        packet_path, _ = self.init_packet()
        html_path = self.tmp / "reports" / "status.html"
        code, out, err = self.run_cli(
            "status", str(packet_path), "--html", str(html_path))
        self.assertEqual(code, 0, err)
        self.assertIn("HTML report:", out)
        html = html_path.read_text(encoding="utf-8")
        self.assertIn("<h1>Login fix</h1>", html)
        self.assertIn('lang="en"', html)

    def test_status_missing_packet_is_input_error(self):
        code, out, err = self.run_cli("status", str(self.tmp / "missing.json"))
        self.assertEqual(code, 2)
        self.assertIn("not found", err)

    # -- parser level ----------------------------------------------------

    def test_no_command_is_usage_error_with_help(self):
        code, out, err = self.run_cli()
        self.assertEqual(code, 2)
        self.assertIn("a command is required", err)
        self.assertIn("experts", err)

    def test_demo_runs_skipped_test_example_and_revises(self):
        code, out, err = self.run_cli("demo")
        self.assertEqual(code, 3, err)
        self.assertIn("builder skipped a failing login test", out)
        self.assertIn("REVISE", out)

    def test_demo_json_is_machine_readable(self):
        code, out, err = self.run_cli("demo", "--json")
        self.assertEqual(code, 3, err)
        data = json.loads(out)
        self.assertEqual(data["demo"], "skipped-test")
        self.assertEqual(data["decision"], "revise")
        self.assertEqual(data["exit_code"], 3)

    def test_help_lists_commands_and_exit_codes(self):
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            with self.assertRaises(SystemExit) as ctx:
                self.cli.main(["--help"])
        self.assertEqual(ctx.exception.code, 0)
        help_text = stdout.getvalue()
        for word in ("experts", "init", "prompt", "evaluate", "demo", "status",
                     "exit codes", "revise", "escalate"):
            self.assertIn(word, help_text)

    def test_unknown_command_is_usage_error(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as ctx:
                self.cli.main(["publish"])
        self.assertEqual(ctx.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
