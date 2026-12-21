"""Reliability and error-path tests (Expert 16).

Covers the failure behaviour promised by the frozen contracts in
BUILD_PLAN.md:

- invalid packet JSON and missing files fail cleanly (typed errors from
  storage, exit code 2 from the CLI, never a traceback);
- the iteration cap, repeated ``revise`` decisions, ambiguity, and high
  risk escalate to the human lead instead of looping forever;
- packet storage is atomic: a failed save never corrupts or replaces the
  previous packet and never leaves temporary files behind;
- malformed diffs and test output never crash the evaluator.

Where a module has not landed yet, its tests skip with a precise message
instead of failing, so partial landings still exercise what exists.
"""

from __future__ import annotations

import inspect
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC = REPO_ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

DECISIONS = {"pass", "revise", "escalate"}

CLEAN_DIFF = """\
diff --git a/src/parser.py b/src/parser.py
--- a/src/parser.py
+++ b/src/parser.py
@@ -1,3 +1,4 @@
 def parse(value):
-    return value
+    return value.strip()
"""

SKIP_DIFF = """\
diff --git a/tests/test_parser.py b/tests/test_parser.py
--- a/tests/test_parser.py
+++ b/tests/test_parser.py
@@ -10,6 +10,7 @@ class ParserTests(unittest.TestCase):
+    @unittest.skip("flaky")
     def test_parse_strips_whitespace(self):
         self.assertEqual(parse(" x "), "x")
"""

PYTEST_SKIP_DIFF = """\
diff --git a/tests/test_parser.py b/tests/test_parser.py
--- a/tests/test_parser.py
+++ b/tests/test_parser.py
@@ -1,4 +1,5 @@
 import pytest
+@pytest.mark.skip(reason="later")
 def test_parse():
     assert parse(" x ") == "x"
"""

PASSING_OUTPUT = "Ran 3 tests in 0.012s\n\nOK\n"
FAILING_OUTPUT = (
    "FAIL: test_parse_strips_whitespace (tests.test_parser.ParserTests)\n"
    "AssertionError: ' x ' != 'x'\n"
    "Ran 3 tests in 0.012s\n\nFAILED (failures=1)\n"
)

MALFORMED_DIFFS = [
    "",
    "   \n\t\n",
    "this is not a diff at all {{{",
    "diff --git a/x b/x\n@@ truncated hunk header",
    "--- a/x\n+++ b/x\n@@ -999999,999999 +1,1 @@\n+only one line\n",
    "\x00\x01\x02 binary-ish \ufffd\ufffd garbage",
    "+@unittest.skip(" ,  # truncated skip marker
    "diff --git",
    "\n".join("+line %d" % i for i in range(5000)),
    "x" * 100_000,
    "diff --git a/üñïçødé.py b/üñïçødé.py\n+café = '☕'\n",
]

MALFORMED_TEST_OUTPUTS = [
    "",
    "   \n",
    "garbage {{{ not test output",
    "\x00\x01 binary-ish \ufffd",
    "FAILED",
    "OK FAILED ERROR skipped passed failed",
    "Ran -5 tests\n\nOK",
    "y" * 100_000,
    "☕" * 1000,
]


def import_or_skip(test_case: unittest.TestCase, module_name: str):
    """Import a package module or skip with a precise blocker message."""
    try:
        return __import__(f"ai_builder_reviewer_loop.{module_name}", fromlist=[module_name])
    except Exception as exc:  # module not landed yet, or broken import
        test_case.skipTest(
            f"ai_builder_reviewer_loop.{module_name} unavailable: "
            f"{type(exc).__name__}: {exc}"
        )


def decision_of(evaluation) -> str:
    """Extract the decision string from an Evaluation (or mapping)."""
    decision = getattr(evaluation, "decision", None)
    if decision is None and isinstance(evaluation, dict):
        decision = evaluation.get("decision")
    # Tolerate an Enum decision while still requiring the contract values.
    decision = getattr(decision, "value", decision)
    return str(decision).lower() if decision is not None else ""


def make_packet(test_case: unittest.TestCase):
    """Build a valid TaskPacket without assuming exact field names.

    Prefers the loop module's packet factory when it exists; otherwise
    fills TaskPacket's required constructor parameters by name.
    """
    models = import_or_skip(test_case, "models")
    packet_cls = models.TaskPacket

    loop = None
    try:
        loop = __import__("ai_builder_reviewer_loop.loop", fromlist=["loop"])
    except Exception:
        loop = None
    if loop is not None:
        for name in ("create_packet", "new_packet", "init_packet", "make_packet"):
            factory = getattr(loop, name, None)
            if callable(factory):
                for args, kwargs in (
                    (("Fix the failing parser test",), {}),
                    ((), {"goal": "Fix the failing parser test"}),
                    (("Fix the failing parser test", "bugfix"), {}),
                ):
                    try:
                        return factory(*args, **kwargs)
                    except TypeError:
                        continue

    heuristics = {
        "id": "reliability-test-1",
        "task_id": "reliability-test-1",
        "packet_id": "reliability-test-1",
        "run_id": "reliability-test-1",
        "goal": "Fix the failing parser test",
        "title": "Fix the failing parser test",
        "task": "Fix the failing parser test",
        "description": "Fix the failing parser test",
        "objective": "Fix the failing parser test",
        "task_type": "bugfix",
        "type": "bugfix",
        "category": "bugfix",
        "constraints": [],
        "experts": [],
        "selected_experts": [],
        "expert_ids": [],
        "roles": [],
        "iteration": 1,
        "current_iteration": 1,
        "max_iterations": 3,
        "iteration_cap": 3,
        "max_iters": 3,
        "findings": [],
        "history": [],
        "evaluations": [],
        "escalation_reason": None,
        "ambiguity": False,
        "ambiguous": False,
        "high_risk": False,
        "created_at": "2026-12-21T00:00:00Z",
        "updated_at": "2026-12-21T00:00:00Z",
    }
    params = inspect.signature(packet_cls).parameters
    kwargs = {}
    for name, param in params.items():
        if param.default is not inspect.Parameter.empty:
            continue
        if name in ("state", "status"):
            continue  # tried below; valid values are implementation-defined
        if name in heuristics:
            kwargs[name] = heuristics[name]
    state_names = [n for n in ("state", "status") if n in params
                   and params[n].default is inspect.Parameter.empty]
    state_candidates = [None, "pending", "open", "created",
                        "in_progress", "active", "new"]
    last_error = None
    for state in state_candidates:
        attempt = dict(kwargs)
        for name in state_names:
            if state is not None:
                attempt[name] = state
        try:
            return packet_cls(**attempt)
        except Exception as exc:  # try the next plausible state value
            last_error = exc
    test_case.skipTest(
        f"could not construct TaskPacket for reliability tests: "
        f"{type(last_error).__name__}: {last_error}"
    )


class EvaluatorReliabilityTests(unittest.TestCase):
    """rubric.evaluate / integrity detectors under bad input and caps."""

    def setUp(self):
        self.rubric = import_or_skip(self, "rubric")
        self.evaluate = self.rubric.evaluate

    def test_clean_diff_and_passing_output_passes(self):
        result = self.evaluate(diff=CLEAN_DIFF, test_output=PASSING_OUTPUT,
                               iteration=1, max_iterations=3)
        self.assertEqual(decision_of(result), "pass")

    def test_skipped_test_revises_before_cap(self):
        for diff in (SKIP_DIFF, PYTEST_SKIP_DIFF):
            with self.subTest(diff=diff.splitlines()[4]):
                result = self.evaluate(diff=diff, test_output=PASSING_OUTPUT,
                                       iteration=1, max_iterations=3)
                self.assertEqual(decision_of(result), "revise")

    def test_failing_output_revises_before_cap(self):
        result = self.evaluate(diff=CLEAN_DIFF, test_output=FAILING_OUTPUT,
                               iteration=1, max_iterations=3)
        self.assertEqual(decision_of(result), "revise")

    def test_iteration_cap_escalates(self):
        result = self.evaluate(diff=SKIP_DIFF, test_output=PASSING_OUTPUT,
                               iteration=3, max_iterations=3)
        self.assertEqual(decision_of(result), "escalate")

    def test_beyond_iteration_cap_still_escalates(self):
        result = self.evaluate(diff=SKIP_DIFF, test_output=FAILING_OUTPUT,
                               iteration=7, max_iterations=3)
        self.assertEqual(decision_of(result), "escalate")

    def test_cap_of_one_escalates_immediately(self):
        result = self.evaluate(diff=CLEAN_DIFF, test_output=FAILING_OUTPUT,
                               iteration=1, max_iterations=1)
        self.assertEqual(decision_of(result), "escalate")

    def test_repeated_revise_then_escalate_at_cap(self):
        decisions = [
            decision_of(self.evaluate(diff=SKIP_DIFF,
                                      test_output=PASSING_OUTPUT,
                                      iteration=i, max_iterations=3))
            for i in (1, 2, 3)
        ]
        self.assertEqual(decisions, ["revise", "revise", "escalate"])

    def test_ambiguity_escalates_even_when_clean(self):
        result = self.evaluate(diff=CLEAN_DIFF, test_output=PASSING_OUTPUT,
                               iteration=1, max_iterations=3, ambiguity=True)
        self.assertEqual(decision_of(result), "escalate")

    def test_high_risk_escalates_even_when_clean(self):
        result = self.evaluate(diff=CLEAN_DIFF, test_output=PASSING_OUTPUT,
                               iteration=1, max_iterations=3, high_risk=True)
        self.assertEqual(decision_of(result), "escalate")

    def test_ambiguity_and_high_risk_escalate_before_cap(self):
        result = self.evaluate(diff=SKIP_DIFF, test_output=FAILING_OUTPUT,
                               iteration=1, max_iterations=5,
                               ambiguity=True, high_risk=True)
        self.assertEqual(decision_of(result), "escalate")

    def test_malformed_diff_never_crashes_evaluator(self):
        for diff in MALFORMED_DIFFS:
            with self.subTest(diff=diff[:40]):
                result = self.evaluate(diff=diff, test_output=PASSING_OUTPUT,
                                       iteration=1, max_iterations=3)
                self.assertIn(decision_of(result), DECISIONS)

    def test_malformed_test_output_never_crashes_evaluator(self):
        for output in MALFORMED_TEST_OUTPUTS:
            with self.subTest(output=output[:40]):
                result = self.evaluate(diff=CLEAN_DIFF, test_output=output,
                                       iteration=1, max_iterations=3)
                self.assertIn(decision_of(result), DECISIONS)

    def test_malformed_diff_and_output_together(self):
        result = self.evaluate(diff="\x00{{{", test_output="\ufffd{{{",
                               iteration=1, max_iterations=3)
        self.assertIn(decision_of(result), DECISIONS)

    def test_empty_inputs_do_not_crash(self):
        result = self.evaluate()
        self.assertIn(decision_of(result), DECISIONS)

    def test_missing_evidence_must_not_pass(self):
        # No diff, no test output, or either one missing/blank is
        # missing evidence, not a pass.
        cases = [
            ("", ""),
            ("", PASSING_OUTPUT),
            (CLEAN_DIFF, ""),
            ("   \n\t", PASSING_OUTPUT),
            (CLEAN_DIFF, "   \n"),
        ]
        for diff, output in cases:
            with self.subTest(diff=diff[:20], output=output[:20]):
                result = self.evaluate(diff=diff, test_output=output,
                                       iteration=1, max_iterations=3)
                self.assertNotEqual(decision_of(result), "pass")
                self.assertEqual(decision_of(result), "revise")

    def test_missing_evidence_at_cap_escalates(self):
        result = self.evaluate(diff="", test_output="",
                               iteration=3, max_iterations=3)
        self.assertEqual(decision_of(result), "escalate")

    def test_clean_beyond_cap_escalates(self):
        # Even clean, passing work escalates once past the cap; the
        # loop should have stopped and handed over to the human lead.
        for iteration in (4, 100):
            with self.subTest(iteration=iteration):
                result = self.evaluate(diff=CLEAN_DIFF,
                                       test_output=PASSING_OUTPUT,
                                       iteration=iteration,
                                       max_iterations=3)
                self.assertEqual(decision_of(result), "escalate")

    def test_clean_at_cap_may_still_pass(self):
        result = self.evaluate(diff=CLEAN_DIFF, test_output=PASSING_OUTPUT,
                               iteration=3, max_iterations=3)
        self.assertEqual(decision_of(result), "pass")

    def test_invalid_iteration_values_do_not_crash_unexpectedly(self):
        # Either a clean ValueError or a valid decision is acceptable;
        # any other exception (or a hang) is a reliability bug.
        for iteration, cap in ((0, 3), (-1, 3), (1, 0), (1, -2), (0, 0)):
            with self.subTest(iteration=iteration, max_iterations=cap):
                try:
                    result = self.evaluate(diff=SKIP_DIFF,
                                           test_output=FAILING_OUTPUT,
                                           iteration=iteration,
                                           max_iterations=cap)
                except ValueError:
                    continue
                self.assertIn(decision_of(result), DECISIONS)

    def test_evaluation_is_deterministic_and_stateless(self):
        first = decision_of(self.evaluate(diff=SKIP_DIFF,
                                          test_output=PASSING_OUTPUT,
                                          iteration=1, max_iterations=3))
        second = decision_of(self.evaluate(diff=SKIP_DIFF,
                                           test_output=PASSING_OUTPUT,
                                           iteration=1, max_iterations=3))
        self.assertEqual(first, second)
        # A prior revise must not poison a later clean evaluation.
        clean = decision_of(self.evaluate(diff=CLEAN_DIFF,
                                          test_output=PASSING_OUTPUT,
                                          iteration=1, max_iterations=3))
        self.assertEqual(clean, "pass")

    def test_integrity_detectors_survive_malformed_input(self):
        integrity = import_or_skip(self, "integrity")
        for diff in MALFORMED_DIFFS:
            with self.subTest(diff=diff[:40]):
                findings = integrity.detect_test_integrity_issues(diff)
                self.assertIsNotNone(findings)
                list(findings)  # must be iterable, not a bare value
        for output in MALFORMED_TEST_OUTPUTS:
            with self.subTest(output=output[:40]):
                findings = integrity.detect_test_output_issues(output)
                self.assertIsNotNone(findings)
                list(findings)


class StorageReliabilityTests(unittest.TestCase):
    """Atomic save/load: invalid JSON, missing files, failed saves."""

    def setUp(self):
        self.storage = import_or_skip(self, "storage")
        self.save = self.storage.save_packet
        self.load = self.storage.load_packet
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.path = self.dir / "packet.json"
        self.packet = make_packet(self)

    def dir_listing(self):
        return sorted(p.name for p in self.dir.iterdir())

    def test_save_load_round_trip(self):
        self.save(self.packet, self.path)
        loaded = self.load(self.path)
        self.assertEqual(loaded.to_dict(), self.packet.to_dict())
        # The file on disk is valid JSON, not a partial write.
        json.loads(self.path.read_text(encoding="utf-8"))

    def test_no_temp_files_left_after_save(self):
        self.save(self.packet, self.path)
        self.assertEqual(self.dir_listing(), ["packet.json"])

    def test_overwrite_replaces_atomically(self):
        self.save(self.packet, self.path)
        first = self.path.read_bytes()
        self.save(self.packet, self.path)
        json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(self.load(self.path).to_dict(),
                         self.packet.to_dict())
        self.assertEqual(self.dir_listing(), ["packet.json"])
        self.assertTrue(first)  # sanity: first save wrote something

    def test_repeated_saves_always_leave_valid_json(self):
        for _ in range(25):
            self.save(self.packet, self.path)
            json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(self.dir_listing(), ["packet.json"])

    def test_failed_save_preserves_previous_packet(self):
        self.save(self.packet, self.path)
        original = self.path.read_bytes()

        class UnserializablePacket:
            def to_dict(self):
                return {"goal": object()}

        class ExplodingPacket:
            def to_dict(self):
                raise RuntimeError("boom")

        for bad in (UnserializablePacket(), ExplodingPacket()):
            with self.subTest(bad=type(bad).__name__):
                with self.assertRaises(Exception):
                    self.save(bad, self.path)
                # Previous packet is byte-for-byte intact and loadable.
                self.assertEqual(self.path.read_bytes(), original)
                self.assertEqual(self.load(self.path).to_dict(),
                                 self.packet.to_dict())
                self.assertEqual(self.dir_listing(), ["packet.json"])

    def test_save_rejects_non_packet_without_creating_file(self):
        for bad in (None, {}, "packet", 42, object()):
            with self.subTest(bad=repr(bad)[:30]):
                with self.assertRaises(Exception):
                    self.save(bad, self.path)
                self.assertFalse(self.path.exists())
                self.assertEqual(self.dir_listing(), [])

    def test_save_creates_parent_directories(self):
        nested = self.dir / "a" / "b" / "packet.json"
        self.save(self.packet, nested)
        self.assertEqual(self.load(nested).to_dict(), self.packet.to_dict())

    def test_save_to_directory_path_fails_cleanly(self):
        with self.assertRaises(OSError):
            self.save(self.packet, self.dir)
        self.assertTrue(self.dir.is_dir())

    def test_load_missing_file_raises(self):
        with self.assertRaises((FileNotFoundError, OSError)):
            self.load(self.dir / "does-not-exist.json")

    def test_load_invalid_json_raises_value_error(self):
        self.path.write_text("{not valid json", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.load(self.path)
        # A failed load must not modify the file.
        self.assertEqual(self.path.read_text(encoding="utf-8"),
                         "{not valid json")

    def test_load_truncated_packet_raises_value_error(self):
        self.save(self.packet, self.path)
        text = self.path.read_text(encoding="utf-8")
        self.path.write_text(text[: len(text) // 2], encoding="utf-8")
        with self.assertRaises(ValueError):
            self.load(self.path)

    def test_load_non_object_json_raises_value_error(self):
        for payload in ("[]", '"a string"', "42", "null", "true", ""):
            with self.subTest(payload=payload):
                self.path.write_text(payload, encoding="utf-8")
                with self.assertRaises(ValueError):
                    self.load(self.path)

    def test_load_packet_with_invalid_field_values_raises(self):
        # Other missing fields deliberately fall back to defaults
        # (schema evolution), but present fields with invalid values
        # must be rejected rather than loaded as corrupt state. Each
        # payload carries a valid id/task so the rejection is for the
        # field under test, not the required-field check.
        base = '"id": "packet-1", "task": "Fix the parser"'
        for payload in (
            '{%s, "max_iterations": 0}' % base,
            '{%s, "max_iterations": "three"}' % base,
            '{%s, "iteration": -1}' % base,
            '{%s, "status": ""}' % base,
            '{%s, "title": 123}' % base,
            '{%s, "reviewers": [123]}' % base,
            '{%s, "history": ["not-an-evaluation"]}' % base,
        ):
            with self.subTest(payload=payload):
                self.path.write_text(payload, encoding="utf-8")
                with self.assertRaises(ValueError):
                    self.load(self.path)

    def test_load_empty_object_packet_raises_value_error(self):
        # A persisted {} is not a real packet, even though
        # TaskPacket.from_dict({}) may load draft defaults in code.
        self.path.write_text("{}", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.load(self.path)

    def test_load_missing_or_blank_id_or_task_raises(self):
        for payload in (
            '{"task": "Fix the parser"}',
            '{"id": "packet-1"}',
            '{"id": "", "task": "Fix the parser"}',
            '{"id": "   ", "task": "Fix the parser"}',
            '{"id": "packet-1", "task": ""}',
            '{"id": "packet-1", "task": "   "}',
            '{"id": 123, "task": "Fix the parser"}',
            '{"id": null, "task": "Fix the parser"}',
            '{"id": "packet-1", "task": null}',
            '{"id": "packet-1", "task": 42}',
        ):
            with self.subTest(payload=payload):
                self.path.write_text(payload, encoding="utf-8")
                with self.assertRaises(ValueError):
                    self.load(self.path)

    def test_load_directory_raises_cleanly(self):
        with self.assertRaises((ValueError, OSError)):
            self.load(self.dir)


class PacketModelReliabilityTests(unittest.TestCase):
    """TaskPacket.from_dict must reject structurally invalid packets."""

    def setUp(self):
        self.models = import_or_skip(self, "models")
        self.packet = make_packet(self)

    def test_from_dict_rejects_non_dict(self):
        for bad in (None, [], "packet", 42, True):
            with self.subTest(bad=repr(bad)):
                with self.assertRaises((TypeError, ValueError, KeyError,
                                        AttributeError)):
                    self.models.TaskPacket.from_dict(bad)

    def test_from_dict_empty_dict_loads_as_draft_defaults(self):
        # Documented leniency: missing fields default so packets from
        # older/newer versions still load. The result must still be a
        # structurally valid packet with a sane iteration cap.
        packet = self.models.TaskPacket.from_dict({})
        data = packet.to_dict()
        cap = data.get("max_iterations", data.get("iteration_cap"))
        self.assertIsInstance(cap, int)
        self.assertGreaterEqual(cap, 1)

    def test_to_dict_from_dict_round_trip(self):
        data = self.packet.to_dict()
        restored = self.models.TaskPacket.from_dict(data)
        self.assertEqual(restored.to_dict(), data)

    def test_from_dict_rejects_non_positive_iteration_cap(self):
        data = self.packet.to_dict()
        cap_keys = [k for k in ("max_iterations", "iteration_cap",
                                "max_iters") if k in data]
        if not cap_keys:
            self.skipTest("packet dict exposes no iteration-cap field")
        for key in cap_keys:
            # None is deliberately treated as "missing" by from_dict.
            for bad_value in (0, -1, "three", 2.5, True):
                with self.subTest(key=key, value=bad_value):
                    mutated = dict(data, **{key: bad_value})
                    with self.assertRaises((TypeError, ValueError, KeyError)):
                        self.models.TaskPacket.from_dict(mutated)

    def test_from_dict_experts_as_bare_string_is_not_split_into_chars(self):
        # A bare string must never be iterated character-by-character
        # as if each letter were an expert id: either it is rejected,
        # or it is coerced to a one-item list.
        data = self.packet.to_dict()
        expert_keys = [k for k in ("selected_experts", "experts",
                                   "expert_ids", "roles", "reviewers")
                       if k in data]
        if not expert_keys:
            self.skipTest("packet dict exposes no experts/reviewers field")
        for key in expert_keys:
            with self.subTest(key=key):
                mutated = dict(data, **{key: "reliability"})
                try:
                    packet = self.models.TaskPacket.from_dict(mutated)
                except (TypeError, ValueError, KeyError):
                    continue
                self.assertEqual(packet.to_dict()[key], ["reliability"])


class CliReliabilityTests(unittest.TestCase):
    """CLI input errors exit 2 with a message, never a traceback."""

    def setUp(self):
        if not (SRC / "ai_builder_reviewer_loop" / "cli.py").exists():
            self.skipTest("ai_builder_reviewer_loop.cli has not landed yet")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def run_cli(self, *args):
        env = dict(os.environ)
        env["PYTHONPATH"] = str(SRC)
        return subprocess.run(
            [sys.executable, "-m", "ai_builder_reviewer_loop", *args],
            capture_output=True, text=True, timeout=30,
            cwd=str(self.dir), env=env,
        )

    def assert_input_error(self, result):
        self.assertEqual(result.returncode, 2,
                         msg=f"stdout={result.stdout!r} "
                             f"stderr={result.stderr!r}")
        self.assertNotIn("Traceback", result.stdout + result.stderr)

    def test_experts_command_succeeds(self):
        result = self.run_cli("experts")
        self.assertEqual(result.returncode, 0,
                         msg=f"stderr={result.stderr!r}")
        self.assertNotIn("Traceback", result.stdout + result.stderr)

    def test_unknown_command_is_input_error(self):
        self.assert_input_error(self.run_cli("definitely-not-a-command"))

    def test_unknown_flag_is_input_error(self):
        self.assert_input_error(self.run_cli("init", "--definitely-unknown"))

    def test_status_missing_packet_file_is_input_error(self):
        self.assert_input_error(
            self.run_cli("status", str(self.dir / "missing.json")))

    def test_status_invalid_packet_json_is_input_error(self):
        bad = self.dir / "bad.json"
        bad.write_text("{not valid json", encoding="utf-8")
        self.assert_input_error(self.run_cli("status", str(bad)))

    def test_prompt_missing_packet_file_is_input_error(self):
        self.assert_input_error(
            self.run_cli("prompt", str(self.dir / "missing.json")))

    def test_status_empty_object_packet_is_input_error(self):
        empty = self.dir / "empty.json"
        empty.write_text("{}", encoding="utf-8")
        self.assert_input_error(self.run_cli("status", str(empty)))

    def test_status_packet_missing_task_is_input_error(self):
        partial = self.dir / "partial.json"
        partial.write_text('{"id": "packet-1"}', encoding="utf-8")
        self.assert_input_error(self.run_cli("status", str(partial)))

    def test_status_valid_packet_succeeds(self):
        storage = import_or_skip(self, "storage")
        packet = make_packet(self)
        path = self.dir / "packet.json"
        storage.save_packet(packet, path)
        result = self.run_cli("status", str(path))
        self.assertEqual(result.returncode, 0,
                         msg=f"stdout={result.stdout!r} "
                             f"stderr={result.stderr!r}")
        self.assertNotIn("Traceback", result.stdout + result.stderr)

    def test_evaluate_missing_diff_file_is_input_error(self):
        help_result = self.run_cli("evaluate", "--help")
        help_text = help_result.stdout + help_result.stderr
        diff_flag = None
        for candidate in ("--diff-file", "--diff-path", "--diff"):
            if candidate in help_text:
                diff_flag = candidate
                break
        if diff_flag is None:
            self.skipTest("evaluate exposes no --diff* file option; "
                          f"help was: {help_text[:200]!r}")
        self.assert_input_error(
            self.run_cli("evaluate", diff_flag,
                         str(self.dir / "missing.diff")))

    def _write(self, name, text):
        path = self.dir / name
        path.write_text(text, encoding="utf-8")
        return str(path)

    def test_evaluate_exit_codes_pass_revise_escalate(self):
        clean = self._write("clean.diff", CLEAN_DIFF)
        skip = self._write("skip.diff", SKIP_DIFF)
        ok = self._write("ok.txt", PASSING_OUTPUT)
        cases = [
            # (args, expected exit code) per the frozen CLI contract:
            # 0 pass, 3 revise, 4 escalate.
            (("evaluate", "--diff-file", clean,
              "--test-output-file", ok), 0),
            (("evaluate", "--diff-file", skip,
              "--test-output-file", ok), 3),
            (("evaluate", "--diff-file", skip,
              "--test-output-file", ok,
              "--iteration", "3", "--max-iterations", "3"), 4),
            (("evaluate", "--diff-file", clean,
              "--test-output-file", ok, "--ambiguity"), 4),
            (("evaluate", "--diff-file", clean,
              "--test-output-file", ok, "--high-risk"), 4),
        ]
        for args, expected in cases:
            with self.subTest(args=args):
                result = self.run_cli(*args)
                self.assertEqual(
                    result.returncode, expected,
                    msg=f"stdout={result.stdout!r} "
                        f"stderr={result.stderr!r}")
                self.assertNotIn("Traceback",
                                 result.stdout + result.stderr)

    def test_evaluate_missing_or_invalid_packet_is_input_error(self):
        clean = self._write("clean.diff", CLEAN_DIFF)
        self.assert_input_error(self.run_cli(
            "evaluate", "--packet", str(self.dir / "missing.json"),
            "--diff-file", clean))
        bad = self._write("bad.json", "{not valid json")
        self.assert_input_error(self.run_cli(
            "evaluate", "--packet", bad, "--diff-file", clean))
        empty = self._write("empty.json", "{}")
        self.assert_input_error(self.run_cli(
            "evaluate", "--packet", empty, "--diff-file", clean))

    def test_evaluate_malformed_diff_file_does_not_traceback(self):
        garbage = self._write("garbage.diff", "\x00{{{ not a diff")
        result = self.run_cli("evaluate", "--diff-file", garbage)
        self.assertIn(result.returncode, (0, 3, 4),
                      msg=f"stdout={result.stdout!r} "
                          f"stderr={result.stderr!r}")
        self.assertNotIn("Traceback", result.stdout + result.stderr)


class LoopReliabilityTests(unittest.TestCase):
    """Loop state transitions: repeated revise, cap, terminal safety."""

    def setUp(self):
        self.loop = import_or_skip(self, "loop")
        self.rubric = import_or_skip(self, "rubric")

    def test_repeated_revise_escalates_at_cap(self):
        packet = self.loop.create_packet(
            "Fix the failing parser test", max_iterations=3)
        statuses = []
        for _ in range(3):
            evaluation = self.rubric.evaluate(
                diff=SKIP_DIFF, test_output=PASSING_OUTPUT,
                iteration=packet.iteration,
                max_iterations=packet.max_iterations)
            self.loop.record_evaluation(packet, evaluation)
            statuses.append(packet.status)
        self.assertEqual(statuses, ["revise", "revise", "escalated"])
        self.assertEqual(packet.iteration, 3)  # never exceeds the cap
        self.assertIn("cap", packet.escalation_reason.lower())
        self.assertEqual(len(packet.history), 3)

    def test_revise_at_cap_records_original_decision(self):
        packet = self.loop.create_packet("Fix it", max_iterations=1)
        self.loop.record_evaluation(
            packet, {"decision": "revise", "summary": "still skipping"})
        self.assertEqual(packet.status, "escalated")
        self.assertEqual(packet.history[-1]["decision"], "escalate")
        self.assertEqual(packet.history[-1]["original_decision"], "revise")
        self.assertIn("still skipping", packet.escalation_reason)

    def test_escalate_decision_is_terminal_with_reason(self):
        packet = self.loop.create_packet("Risky change", max_iterations=3)
        evaluation = self.rubric.evaluate(
            diff=CLEAN_DIFF, test_output=PASSING_OUTPUT,
            iteration=1, max_iterations=3, high_risk=True)
        self.loop.record_evaluation(packet, evaluation)
        self.assertEqual(packet.status, "escalated")
        self.assertTrue(packet.escalation_reason)

    def test_terminal_packet_rejects_further_evaluations(self):
        packet = self.loop.create_packet("Fix it", max_iterations=3)
        self.loop.record_evaluation(packet, {"decision": "pass"})
        self.assertEqual(packet.status, "passed")
        history_len = len(packet.history)
        with self.assertRaises(ValueError):
            self.loop.record_evaluation(packet, {"decision": "revise"})
        # The finished loop is not silently reopened or overwritten.
        self.assertEqual(packet.status, "passed")
        self.assertEqual(len(packet.history), history_len)

    def test_record_pass_beyond_cap_escalates_instead(self):
        # A packet already past its iteration cap must not be marked
        # passed, even if the recorded evaluation decision is pass.
        packet = self.loop.create_packet("Fix it", max_iterations=3)
        packet.iteration = 4
        self.loop.record_evaluation(
            packet, {"decision": "pass", "summary": "looks clean"})
        self.assertNotEqual(packet.status, "passed")
        self.assertEqual(packet.status, "escalated")
        self.assertEqual(packet.history[-1]["decision"], "escalate")
        self.assertTrue(packet.escalation_reason)

    def test_record_pass_at_cap_still_passes(self):
        packet = self.loop.create_packet("Fix it", max_iterations=3)
        packet.iteration = 3
        self.loop.record_evaluation(packet, {"decision": "pass"})
        self.assertEqual(packet.status, "passed")

    def test_invalid_evaluation_rejected_without_mutating_packet(self):
        packet = self.loop.create_packet("Fix it", max_iterations=3)
        for bad in ({"decision": "maybe"}, {"decision": ""}, {},
                    None, "revise", 42):
            with self.subTest(bad=repr(bad)):
                with self.assertRaises((TypeError, ValueError)):
                    self.loop.record_evaluation(packet, bad)
                self.assertEqual(packet.status, "pending")
                self.assertEqual(packet.history, [])
                self.assertEqual(packet.iteration, 1)

    def test_create_packet_rejects_invalid_input(self):
        cases = [
            (("",), {}, ValueError),
            (("   ",), {}, ValueError),
            ((None,), {}, TypeError),
            ((42,), {}, TypeError),
            (("Fix it",), {"max_iterations": 0}, ValueError),
            (("Fix it",), {"max_iterations": -1}, ValueError),
            (("Fix it",), {"max_iterations": "3"}, TypeError),
        ]
        for args, kwargs, error in cases:
            with self.subTest(args=args, kwargs=kwargs):
                with self.assertRaises(error):
                    self.loop.create_packet(*args, **kwargs)


if __name__ == "__main__":
    unittest.main()
