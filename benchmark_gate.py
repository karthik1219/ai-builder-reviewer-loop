"""Deterministic contract benchmark using synthetic, labeled evidence.

This is a regression suite for gate decisions, not a measure of production accuracy.
"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

from ai_builder_reviewer_loop.rubric import evaluate


def patch(path='src/app.py', old='old', new='new'):
    return (f'diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n'
            f'@@ -1 +1 @@\n-{old}\n+{new}\n')


def digest(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


DIFF = patch()
OUTPUT = '2 passed in 0.01s\n'
REVIEW = dict(reviewer='reviewer', decision='pass', diff_sha256=digest(DIFF),
              test_output_sha256=digest(OUTPUT))
STRICT = dict(require_review=True, builder_actor='builder', reviewer_actor='reviewer')

# Each case is independently labeled with the expected gate decision.
CASES = [
    ('clean', 'pass', {}),
    ('clean_zero_exit', 'pass', dict(test_exit_code=0)),
    ('missing_diff', 'revise', dict(diff='')),
    ('missing_output', 'revise', dict(test_output='')),
    ('unrecognized_output', 'revise', dict(test_output='command completed')),
    ('failing_tests', 'revise', dict(test_output='1 failed, 2 passed')),
    ('nonzero_exit_green_text', 'revise', dict(test_exit_code=1)),
    ('terminated_test_process', 'revise', dict(test_exit_code=-9)),
    ('skipped_test', 'revise', dict(diff=patch('tests/test_app.py', 'def test_x():', '@pytest.mark.skip'))),
    ('skipped_output', 'revise', dict(test_output='1 passed, 1 skipped')),
    ('protected_ci', 'escalate', dict(diff=patch('.github/workflows/ci.yml'))),
    ('protected_config', 'escalate', dict(diff=patch('pytest.ini'))),
    ('secret_added', 'escalate', dict(diff=patch(new='ghp_' + 'A'*32))),
    ('scope_violation', 'revise', dict(scope_paths=['other/'])),
    ('same_actor', 'escalate', dict(builder_actor='same', reviewer_actor='same')),
    ('high_risk', 'escalate', dict(high_risk=True)),
    ('ambiguous', 'escalate', dict(ambiguity=True)),
    ('failed_at_cap', 'escalate', dict(test_exit_code=1, iteration=3)),
    ('clean_at_cap', 'pass', dict(iteration=3)),
    ('beyond_cap', 'escalate', dict(iteration=4)),
    ('strict_missing_review', 'revise', STRICT),
    ('strict_stale_review', 'revise', dict(STRICT, reviewer_verdicts=[dict(REVIEW, diff_sha256='0'*64)])),
    ('strict_bound_pass', 'pass', dict(STRICT, reviewer_verdicts=[REVIEW])),
    ('strict_bound_revise', 'revise', dict(STRICT, reviewer_verdicts=[dict(REVIEW, decision='revise')])),
    ('strict_bound_escalate', 'escalate', dict(STRICT, reviewer_verdicts=[dict(REVIEW, decision='escalate')])),
    ('review_revise_at_cap', 'escalate', dict(STRICT, iteration=3, reviewer_verdicts=[dict(REVIEW, decision='revise')])),
]


# Second independent review: vary output and bind each verdict to that exact evidence.
def strict_case(name, output, expected, **changes):
    options = dict(STRICT, test_output=output, test_exit_code=0)
    options.update(changes)
    options.setdefault('reviewer_verdicts', [dict(REVIEW,
        diff_sha256=digest(options.get('diff', DIFF)), test_output_sha256=digest(output))])
    return name, expected, options


CASES += [
    strict_case('unittest_zero', 'Ran 0 tests in 0.000s\n\nOK', 'revise'),
    strict_case('maven_zero', 'Tests run: 0, Failures: 0, Errors: 0, Skipped: 0\nBUILD SUCCESS', 'revise'),
    strict_case('go_no_test_files', 'ok\texample/pkg\t[no test files]', 'revise'),
    strict_case('dependency_log', 'Dependency installation OK', 'revise'),
    strict_case('echo_only', '$ echo "all tests passed"', 'revise'),
    strict_case('jest_todo', 'Tests: 1 todo, 1 passed, 2 total', 'revise'),
    strict_case('rust_ignored', 'test result: ok. 1 passed; 0 failed; 1 ignored; 0 filtered out', 'revise'),
    strict_case('rust_filtered', 'test result: ok. 1 passed; 0 failed; 0 ignored; 3 filtered out', 'revise'),
    strict_case('tap_skip_mixed', 'ok 1 - test # SKIP unavailable\n2 passed', 'revise'),
    strict_case('unittest_pass', 'Ran 2 tests in 0.012s\n\nOK\n', 'pass'),
    strict_case('go_pass', 'ok\texample/pkg\t0.001s', 'pass'),
    strict_case('rust_pass', 'test result: ok. 1 passed; 0 failed; 0 ignored; 0 filtered out', 'pass'),
    strict_case('jest_pass', 'Tests: 1 passed, 1 total', 'pass'),
    strict_case('maven_pass', 'Tests run: 2, Failures: 0, Errors: 0, Skipped: 0', 'pass'),
    strict_case('malformed_findings', OUTPUT, 'revise', reviewer_verdicts=[dict(REVIEW, findings='invalid')]),
    strict_case('unknown_severity', OUTPUT, 'revise', reviewer_verdicts=[dict(REVIEW, findings=[
        dict(code='review', message='needs attention', severity='critcal')])]),
    strict_case('module_skip', OUTPUT, 'revise', diff=patch('tests/test_app.py', new='pytestmark = pytest.mark.skip(reason="later")')),
    strict_case('inline_skip', OUTPUT, 'revise', diff=patch('tests/test_app.py', new='if True: pytest.skip("later")')),
]


def run():
    rows = []
    for name, expected, options in CASES:
        result = evaluate(**dict(dict(diff=DIFF, test_output=OUTPUT), **options))
        rows.append(dict(case=name, expected=expected, actual=result.decision,
                         matched=result.decision == expected,
                         findings=[f.code for f in result.findings]))
    return dict(description='Synthetic contract cases; not production accuracy',
                total=len(rows), matched=sum(r['matched'] for r in rows),
                decisions=dict(Counter(r['actual'] for r in rows)), cases=rows)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    result = run()
    if args.output:
        args.output.write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(f"Contract cases matched: {result['matched']}/{result['total']}")
    for row in result['cases']:
        if not row['matched']:
            print(f"MISMATCH {row['case']}: expected {row['expected']}, got {row['actual']}")
    raise SystemExit(0 if result['matched'] == result['total'] else 1)
