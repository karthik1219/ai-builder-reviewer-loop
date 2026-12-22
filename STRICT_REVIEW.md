# Optional strict review

The `--require-review` option prevents a passing gate decision without a named reviewer verdict bound to the supplied diff and test output. Existing behavior remains available when the flag is absent. Use the flag on every CI evaluation where review is required.

Provide distinct `--builder-actor` and `--reviewer-actor` values and a JSON verdict using `--reviewer-verdict`. The verdict must contain `reviewer`, `decision`, `diff_sha256`, and `test_output_sha256`. The reviewer name must match the reviewer actor. Decisions are `pass`, `revise`, or `escalate`.

The hashes are SHA-256 of the UTF-8 text as read by Python with universal newline handling. Generate them after capturing the evidence, and have the reviewer assess that exact evidence before issuing a verdict.

```python
import hashlib
import json
from pathlib import Path

def digest(path):
    return hashlib.sha256(Path(path).read_text(encoding='utf-8').encode('utf-8')).hexdigest()

# Example only. Record the actual reviewer's decision after review.
verdict = {
    'reviewer': 'reviewer',
    'decision': 'revise',
    'diff_sha256': digest('change.diff'),
    'test_output_sha256': digest('test-output.txt'),
    'findings': [{'code': 'missing-case', 'severity': 'major',
                  'message': 'Add a test for another input.'}],
}
Path('review.json').write_text(json.dumps(verdict, indent=2), encoding='utf-8')
```

```bash
PYTHONPATH=src python3 -m ai_builder_reviewer_loop evaluate \
  --diff-file change.diff --test-output-file test-output.txt \
  --builder-actor builder --reviewer-actor reviewer \
  --reviewer-verdict review.json --require-review
```

Actor names and hashes are caller supplied. This option does not authenticate the reviewer, prove the review happened independently, or guarantee correct code. A trusted CI integration should control identities and verdict issuance. Strong tests and human judgment remain necessary.

## Reproduce the strict-mode demonstration

Run the full suite, including missing, stale and rejecting verdicts, with `PYTHONPATH=src python3 -m unittest discover -s tests -v`.

## Test process exit status and benchmark

Pass `--test-exit-code` with the actual test process exit status. A nonzero status now prevents a pass even if the supplied output contains a success message. Omitting the flag preserves the existing output-based behavior.

Run `PYTHONPATH=src python3 benchmark_gate.py --output benchmark-results.json` to check 44 labeled synthetic cases. The benchmark exits nonzero on a decision mismatch. Cases cover missing evidence, skipped tests, process failures, protected paths, review binding and iteration limits. These are contract checks with constructed inputs. They do not measure production precision, recall or independent reviewer quality.

## Additional regression review

Strict mode requires a recognized runner-shaped positive test summary, not just an isolated success word. Explicit zero-test runs, reported skips, TODOs, ignored or filtered tests and invalid structured findings prevent a pass. Positive controls cover pytest, unittest, Go, Rust, Jest and Maven summaries. The no-test-file marker is treated conservatively, including mixed Go runs; human review may be needed for intentionally test-free packages. TAP is recognized for skipped-test indications but is not a supported positive strict-mode summary.

The CLI now reports the recorded escalation decision when the packet lifecycle detects repeated findings. Duplicate findings in a single iteration count only once toward repeat detection. Rejected attempts to resume non-escalated packets leave the decision record unchanged.

These checks are heuristic, not guarantees of semantic correctness or complete test execution. Early returns, changed discovery conventions, reduced parameter coverage, forged output and reviewer identity verification still require independent review, trusted execution or a baseline test inventory.
