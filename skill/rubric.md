# Review rubric

How `ai_builder_reviewer_loop.rubric.evaluate()` judges one builder iteration. The
reviewer is separate from the builder: this rubric only reads the diff and
test output it is given, records findings, and returns one decision. It does
not merge, publish, or approve its own work.

## Inputs

```python
evaluate(
    diff="",            # unified diff text for this iteration
    test_output="",     # captured test-runner output for this iteration
    iteration=1,        # current iteration, starting at 1
    max_iterations=3,   # iteration cap for the loop
    ambiguity=False,    # requirements are unclear; a human must decide
    high_risk=False,    # change is high risk; a human must decide
) -> Evaluation         # decision, score, summary, findings
```

`iteration` and `max_iterations` must be integers of at least 1; anything
else raises `ValueError`. `None` for `diff` or `test_output` is treated as
empty text — and empty evidence never passes (see below).

## Evidence collected

Missing evidence is a finding, not a pass. Before any detector runs, the
rubric checks that evidence was actually provided:

- Empty or whitespace-only `diff` produces a **major** finding with code
  `missing-diff-evidence`: "Missing evidence: the diff is empty, so there
  is no change to review. Provide the builder's diff."
- Empty or whitespace-only `test_output` produces a **major** finding with
  code `missing-test-output-evidence`: "Missing evidence: the test output
  is empty, so there is no evidence tests were run. Provide captured test
  output."
- Both missing produces both findings. Each one blocks a pass on its own:
  `revise` before the iteration cap, `escalate` at or after the cap.

An iteration beyond the cap (`iteration > max_iterations`) produces a
**major** finding with code `iteration-cap-exceeded`, naming the iteration
and the cap, and always escalates — even when the work itself is clean.
Clean work exactly at the cap (`iteration == max_iterations`) may still
pass.

The remaining findings come from the integrity detectors, not from the
builder's claims:

- `detect_test_integrity_issues(diff)` — added skip/xfail/disabled markers,
  deleted tests, weakened assertions, and similar shortcuts in the diff.
  Any finding from this detector counts as at least **major**, because
  weakening tests to get a green run is never a minor issue.
- `detect_test_output_issues(test_output)` — problems visible in the test
  run itself.

The rubric also scans the test output directly for failing-test evidence, so
a failing run cannot pass even if a detector misses its format. Failing-test
evidence means any of:

- a non-zero failure/error count (`1 failed`, `2 failures`, `1 error`,
  `failures=1`, `errors=2`);
- a failure marker line (`FAILED ...`, `FAIL: ...`, `--- FAIL ...`,
  `test result: FAILED`);
- `AssertionError` or a Python traceback in the output.

`0 failed` and similar zero counts are not failing-test evidence. Empty
test output is missing evidence (above), never evidence that tests passed.

## Severity

Finding severities are normalized before the decision rules apply:

| Normalized | Accepted severity values | Also counts when |
|---|---|---|
| blocking | `blocking`, `blocker`, `critical`, `fatal`, `s0`, `p0` | the finding's `blocking` attribute is true |
| major | `major`, `high`, `error`, `s1`, `p1` | any diff test-integrity finding (minimum); missing-evidence and iteration-cap-exceeded findings are created as major |
| minor | `minor`, `medium`, `moderate`, `warning`, `warn`, `s2`, `p2`, unknown values | — |
| info | `info`, `nit`, `low`, `trivial`, `s3`, `p3` | — |

Duplicate findings (same severity, category, message, path, line, and
evidence) are counted once.

## Decision rules

Applied in this order; the first matching rule wins.

1. **escalate** — the iteration is beyond the cap
   (`iteration > max_iterations`), even if the work is clean. The
   `iteration-cap-exceeded` finding, the score deduction, and the summary
   all state the breach; the summary never describes a beyond-cap
   iteration as within the cap.
2. **escalate** — `ambiguity` or `high_risk` is set. A human lead decides,
   even if the diff itself looks clean.
3. **escalate** — blocking or major findings (including missing-evidence
   findings), or failing-test evidence, remain at the iteration cap
   (`iteration == max_iterations`). The loop has had its chances; a human
   lead decides what happens next.
4. **revise** — blocking or major findings (including missing-evidence
   findings) exist before the cap, or there is failing-test evidence. The
   work returns to the builder with the findings as critique.
5. **pass** — only when a non-empty diff and non-empty test output were
   provided, there are no blocking or major findings, and there is no
   failing-test evidence. Clean work exactly at the cap may pass. Minor
   and info findings may still be attached; they do not block a pass.

Examples: a builder skips a failing test — the diff detector reports the
added skip marker as a blocking/major finding, so the decision is `revise`
before the cap and `escalate` if it is still there at the cap. A builder
submits no diff, no test output, or neither — each missing input is a
major missing-evidence finding, so the decision is `revise` before the cap
and `escalate` at or after it, never `pass`. Clean work submitted at
iteration 4 with a cap of 3 escalates; the same work at iteration 3
passes.

## Score

The score is a readiness score from 0 to 100. It starts at 100 and loses
points for evidence against readiness:

| Evidence | Deduction |
|---|---|
| Each blocking finding | 40 |
| Each major finding | 25 |
| Each minor finding | 10 |
| Each info finding | 2 |
| Failing-test evidence with no blocking/major finding explaining it | 25 |
| `ambiguity` flag | 15 |
| `high_risk` flag | 15 |

Missing-evidence and iteration-cap-exceeded findings are major findings,
so each deducts 25 like any other major finding, with no extra deduction:
one missing input scores 75, both missing score 50, and clean work beyond
the cap scores 75.

The score never goes below 0. It is a summary signal only; the decision
rules above, not the score, determine pass/revise/escalate. A clean but
high-risk change scores 85 and still escalates.

## Summary

The summary is built from the actual counts and flags: how many
blocking/major/minor findings were found, whether failing-test evidence
was present, the iteration position, and why the decision was made.
Missing inputs are named explicitly ("Missing evidence: the diff is
empty…"), and a beyond-cap iteration is described as beyond the cap,
never as "iteration X of Y". It never claims tests passed when no test
output was provided, and it never invents results.

## Reviewer checklist

When a human or agent reviewer applies this rubric by hand:

- [ ] Confirm evidence exists: a non-empty diff and non-empty test output.
      Missing either one is a major finding, never a pass.
- [ ] Read the diff itself; do not trust the builder's summary.
- [ ] Check for skipped, disabled, or deleted tests and weakened assertions.
- [ ] Confirm the test output shows a real run with no failing-test evidence.
- [ ] Mark ambiguity or high risk honestly instead of guessing; that
      escalates to the human lead.
- [ ] Return blocking/major findings as specific critique the builder can
      act on, with file and line where possible.
- [ ] At the iteration cap, stop looping and escalate with the evidence;
      beyond the cap, always escalate, even if the work looks clean.
