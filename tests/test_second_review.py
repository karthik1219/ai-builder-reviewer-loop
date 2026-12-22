"""Independent panel regression scenarios, including genuine clean controls."""
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from ai_builder_reviewer_loop.loop import create_packet, record_decision, record_evaluation
from ai_builder_reviewer_loop.rubric import evaluate

DIFF = '--- a/src/app.py\n+++ b/src/app.py\n@@ -1 +1 @@\n-old\n+new\n'
def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


def strict(output, findings=None, diff=DIFF):
    v = dict(reviewer='qa', decision='pass', diff_sha256=digest(diff),
             test_output_sha256=digest(output))
    if findings is not None:
        v['findings'] = findings
    return evaluate(diff=diff, test_output=output, builder_actor='builder',
                    reviewer_actor='qa', reviewer_verdicts=[v],
                    require_review=True, test_exit_code=0)


class SecondReviewTests(unittest.TestCase):
    def test_zero_tests_and_non_test_messages(self):
        for output in (
            'Ran 0 tests in 0.000s\n\nOK',
            'Tests run: 0, Failures: 0, Errors: 0, Skipped: 0\nBUILD SUCCESS',
            'ok\texample/pkg\t[no test files]',
            'Dependency installation OK',
            '$ echo "all tests passed"',
        ):
            with self.subTest(output=output):
                self.assertEqual(strict(output).decision, 'revise')

    def test_ignored_filtered_todo_counts(self):
        for output in (
            'Tests: 1 todo, 1 passed, 2 total',
            'test result: ok. 1 passed; 0 failed; 1 ignored; 0 filtered out',
            'test result: ok. 1 passed; 0 failed; 0 ignored; 3 filtered out',
            'ok 1 - test # SKIP unavailable\n2 passed',
        ):
            with self.subTest(output=output):
                self.assertEqual(strict(output).decision, 'revise')

    def test_clean_runner_controls(self):
        for output in (
            '3 passed in 0.1s',
            'Ran 2 tests in 0.012s\n\nOK\n',
            'ok\texample/pkg\t0.001s\n',
            'test result: ok. 1 passed; 0 failed; 0 ignored; 0 filtered out',
            'Tests: 1 passed, 1 total',
            'Tests run: 2, Failures: 0, Errors: 0, Skipped: 0',
        ):
            with self.subTest(output=output):
                self.assertEqual(strict(output).decision, 'pass')

    def test_invalid_reviewer_findings(self):
        for findings in ('invalid', 1, [None], [{}], [
            {'code': 'review', 'message': 'needs attention', 'severity': 'critcal'}]):
            with self.subTest(findings=findings):
                self.assertEqual(strict('2 passed', findings).decision, 'revise')

    def test_new_test_skip_markers(self):
        for line in ('pytestmark = pytest.mark.skip(reason="later")',
                     'if True: pytest.skip("later")'):
            diff = DIFF.replace('src/app.py', 'tests/test_app.py').replace('+new', '+' + line)
            with self.subTest(line=line):
                self.assertEqual(strict('2 passed', diff=diff).decision, 'revise')

    def test_duplicate_findings_do_not_accelerate_escalation(self):
        packet = create_packet('task', max_iterations=5)
        finding = {'code':'needs-fix','severity':'major','message':'fix'}
        for findings in ([finding,finding], [finding]):
            record_evaluation(packet, dict(decision='revise', findings=findings))
            self.assertEqual(packet.status, 'revise')
        record_evaluation(packet, dict(decision='revise', findings=[finding]))
        self.assertEqual(packet.status, 'escalated')

    def test_rejected_resume_does_not_modify_record(self):
        packet = create_packet('task')
        with self.assertRaises(ValueError):
            record_decision(packet, 'resume', by='human')
        self.assertEqual(packet.decisions, [])

    def test_cli_reports_final_escalation(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            packet = root/'packet.json'
            (root/'test.diff').write_text(DIFF)
            (root/'test.txt').write_text('1 failed, 1 passed')
            cmd = [sys.executable, '-m', 'ai_builder_reviewer_loop']
            subprocess.run(cmd+['init','task','--max-iterations','5','--output',str(packet)], check=True, capture_output=True)
            for code in (3,3,4):
                result = subprocess.run(cmd+['evaluate','--packet',str(packet),
                    '--diff-file',str(root/'test.diff'),'--test-output-file',str(root/'test.txt'),'--json'],
                    capture_output=True,text=True)
                self.assertEqual(result.returncode,code,result.stdout+result.stderr)
                self.assertEqual(json.loads(result.stdout)['decision'], 'escalate' if code==4 else 'revise')
            self.assertEqual(json.loads(packet.read_text())['status'],'escalated')
