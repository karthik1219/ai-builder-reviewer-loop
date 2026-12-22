import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from ai_builder_reviewer_loop.rubric import evaluate


DIFF = '--- a/src/example.py\n+++ b/src/example.py\n@@ -1 +1 @@\n-old\n+new\n'
OUTPUT = '2 passed in 0.01s\n'


def digest(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def verdict(decision='pass'):
    return {'reviewer': 'reviewer', 'decision': decision,
            'diff_sha256': digest(DIFF), 'test_output_sha256': digest(OUTPUT)}


class RequiredReviewTests(unittest.TestCase):
    def run_gate(self, **kwargs):
        options = dict(diff=DIFF, test_output=OUTPUT, builder_actor='builder',
                       reviewer_actor='reviewer', require_review=True)
        options.update(kwargs)
        return evaluate(**options)

    def test_legacy_mode_remains_optional(self):
        self.assertEqual(self.run_gate(require_review=False).decision, 'pass')

    def test_missing_or_unstructured_review_is_rejected(self):
        for reviews in ([], ['pass'], [{'decision': 'pass'}]):
            with self.subTest(reviews=reviews):
                result = self.run_gate(reviewer_verdicts=reviews)
                self.assertEqual(result.decision, 'revise')
                self.assertIn('required-review-missing', [f.code for f in result.findings])

    def test_stale_or_mismatched_evidence_is_rejected(self):
        for field in ('diff_sha256', 'test_output_sha256', 'reviewer'):
            v = verdict()
            v[field] = 'wrong'
            with self.subTest(field=field):
                self.assertEqual(self.run_gate(reviewer_verdicts=[v]).decision, 'revise')

    def test_actor_names_are_required_and_distinct(self):
        for actors in ({'builder_actor': ''}, {'reviewer_actor': ''},
                       {'builder_actor': 'reviewer'}, {'builder_actor': ' reviewer '}):
            with self.subTest(actors=actors):
                self.assertNotEqual(self.run_gate(reviewer_verdicts=[verdict()], **actors).decision, 'pass')

    def test_bound_verdict_is_respected(self):
        for decision in ('pass', 'revise', 'escalate'):
            with self.subTest(decision=decision):
                self.assertEqual(self.run_gate(reviewer_verdicts=[verdict(decision)]).decision, decision)

    def test_missing_review_at_cap_escalates(self):
        self.assertEqual(self.run_gate(iteration=3, max_iterations=3).decision, 'escalate')

    def test_revision_verdict_at_cap_escalates_without_findings(self):
        self.assertEqual(self.run_gate(iteration=3, max_iterations=3,
                                       reviewer_verdicts=[verdict('revise')]).decision, 'escalate')

    def test_cli_requires_bound_verdict(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            (path/'change.diff').write_text(DIFF)
            (path/'output.txt').write_text(OUTPUT)
            (path/'review.json').write_text(json.dumps(verdict()))
            cmd = [sys.executable, '-m', 'ai_builder_reviewer_loop', 'evaluate',
                   '--diff-file', str(path/'change.diff'), '--test-output-file', str(path/'output.txt'),
                   '--builder-actor', 'builder', '--reviewer-actor', 'reviewer', '--require-review', '--json']
            env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1]/'src'))
            missing = subprocess.run(cmd, capture_output=True, text=True, env=env)
            self.assertEqual(missing.returncode, 3, missing.stderr)
            accepted = subprocess.run(cmd+['--reviewer-verdict', str(path/'review.json')],
                                      capture_output=True, text=True, env=env)
            self.assertEqual(accepted.returncode, 0, accepted.stdout + accepted.stderr)
            self.assertEqual(json.loads(accepted.stdout)['decision'], 'pass')
