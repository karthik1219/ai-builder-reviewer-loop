import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from ai_builder_reviewer_loop.rubric import evaluate

DIFF = '--- a/src/app.py\n+++ b/src/app.py\n@@ -1 +1 @@\n-old\n+new\n'
OUTPUT = '2 passed in 0.01s\n'


class TestExitCodeTests(unittest.TestCase):
    def test_nonzero_cannot_pass_even_with_green_output(self):
        for code in (1, 2, -9):
            with self.subTest(code=code):
                result = evaluate(diff=DIFF, test_output=OUTPUT, test_exit_code=code)
                self.assertEqual(result.decision, 'revise')
                self.assertIn('test-command-failed', [f.code for f in result.findings])

    def test_failure_at_cap_escalates(self):
        self.assertEqual(evaluate(diff=DIFF, test_output=OUTPUT, test_exit_code=1,
                                  iteration=3, max_iterations=3).decision, 'escalate')

    def test_zero_does_not_override_red_output(self):
        self.assertNotEqual(evaluate(diff=DIFF, test_output='1 failed, 2 passed',
                                     test_exit_code=0).decision, 'pass')

    def test_invalid_api_exit_code(self):
        with self.assertRaises(TypeError):
            evaluate(diff=DIFF, test_output=OUTPUT, test_exit_code='0')

    def test_cli_honors_exit_code(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder)
            (p/'diff').write_text(DIFF)
            (p/'output').write_text(OUTPUT)
            env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1]/'src'))
            run = subprocess.run([sys.executable, '-m', 'ai_builder_reviewer_loop', 'evaluate',
                                  '--diff-file', str(p/'diff'), '--test-output-file', str(p/'output'),
                                  '--test-exit-code', '1', '--json'], env=env, capture_output=True, text=True)
            self.assertEqual(run.returncode, 3, run.stderr)
            self.assertEqual(json.loads(run.stdout)['decision'], 'revise')
