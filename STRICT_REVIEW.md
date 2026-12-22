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

Run `python3 check_blind_spot.py` followed by `python3 demo_required_review.py`. The latter exercises missing, stale and rejecting verdicts against the same sample evidence. Run the full suite with `PYTHONPATH=src python3 -m unittest discover -s tests -v`.

## Test process exit status and benchmark

Pass `--test-exit-code` with the actual test process exit status. A nonzero status now prevents a pass even if the supplied output contains a success message. Omitting the flag preserves the existing output-based behavior.

Run `PYTHONPATH=src python3 benchmark_gate.py --output benchmark-results.json` to check 26 labeled synthetic cases. The benchmark exits nonzero on a decision mismatch. Cases cover missing evidence, skipped tests, process failures, protected paths, review binding and iteration limits. These are contract checks with constructed inputs. They do not measure production precision, recall or independent reviewer quality.
