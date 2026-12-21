# Performance and limits

`ai-builder-reviewer-loop` is a local, standard-library-only Python 3.10+ tool.
The core package makes no network calls and no model API calls: it builds
task packets and prompts, evaluates a diff and test output you supply, and
records the decision (`pass`, `revise`, or `escalate`) as local JSON.
Running the builder and reviewer agents themselves — and paying for any
model calls they make — happens outside this tool, in whatever agent
harness you use.

Because the core is local text processing, its performance profile is
simple: cost scales with the size of the diff and test output you pass in,
not with the size of your repository or the number of agents.

## What the core does, and its cost

| Operation | Cost driver | Notes |
|---|---|---|
| Expert registry lookup / selection | Fixed 20-role registry | Selecting experts by task type scans a small in-memory tuple. It is cheap enough to call per task or per iteration without caching. |
| Prompt generation | Size of the task packet, plus any diff/test output embedded in a reviewer prompt | Pure string assembly. Generating the same prompt repeatedly produces the same output; there is no accumulated state. |
| Diff / test-output evaluation | Number of lines in the diff and test output | Line-oriented scanning for test-integrity markers and rubric signals. Expected to stay roughly linear in input size; the guardrail tests evaluate multi-megabyte inputs against a generous time budget. |
| State storage | Size of one task packet | One small JSON document per task, written atomically. Findings and history grow with iterations, which the iteration cap bounds. |
| Report generation | Size of the recorded run | Plain-text/HTML rendering of stored evidence; linear in findings and iterations. |

These are design expectations, not benchmark claims. The performance
tests in `tests/test_performance.py` act as guardrails: they evaluate
large synthetic diffs and test output, call registry selection many
thousands of times, and generate prompts repeatedly, each with a
deliberately generous time budget. Their job is to catch accidental
quadratic behavior or unbounded state growth, not to measure precise
speed, so the thresholds are set far above expected runtimes to avoid
flaky failures on slow or shared CI machines.

## Input-size guidance

- **Diffs:** evaluation handles large diffs, but a reviewer *prompt*
  embeds what you give it. For very large changes, pass the relevant
  hunks (or a per-file summary plus the test-file hunks) to the reviewer
  prompt instead of the entire diff, and keep the full diff for local
  evaluation. Prompt size is usually the real cost, because it becomes
  model input tokens in your harness.
- **Test output:** full test logs can be megabytes. Evaluation scans
  them line by line, but for prompts, the failing-test section and the
  final summary line carry most of the signal. Trim passing-test noise
  before embedding output in a prompt; keep the untrimmed log as a local
  artifact if you need it for evidence.
- **Findings:** a diff that adds many skip/xfail markers will produce
  many findings. That is linear and intended — each marker is evidence —
  but it is another reason to fix integrity findings early instead of
  letting them accumulate across iterations.

## Iteration guidance

- The default iteration cap is 3 (`max_iterations`). Each iteration is
  a full builder → reviewer cycle in your harness, so the cap is the
  main bound on total model cost and wall-clock time for a task.
- Raise the cap only for tasks where progress is visible in the
  findings (fewer or narrower findings each round). If the same finding
  repeats, more iterations rarely help; the loop escalates to the human
  lead instead, which is the cheaper outcome.
- Re-evaluating an unchanged diff and test output returns the same
  decision. If neither input changed, do not spend another reviewer
  cycle — check the recorded packet state first.
- Ambiguity and high-risk flags escalate immediately rather than
  burning iterations. Use them early for decisions only a human should
  make.

## Concurrency guidance

The core tool is single-process and does no parallel work itself; the
operations above are fast enough that threading them would add
complexity without benefit. Concurrency lives in your harness, where
the builder and reviewer agents run:

- **Reviewer panel:** selected experts can review in parallel because
  they read the same frozen diff. Cap parallel reviewers at what your
  model provider's rate limits and your budget allow — a small panel
  (for example 3–5 reviewers) usually covers the relevant expertise;
  all 20 roles are a registry to select from, not a panel to run on
  every task.
- **Builders:** run one builder per task packet. Parallel builders on
  the same files create merge conflicts that cost more iterations than
  they save. If you parallelize across tasks, give each builder its own
  worktree or branch.
- **Gates:** evaluation is cheap and local, so run it after every
  builder attempt rather than batching. Catching a skipped test in the
  first iteration is far cheaper than after a full panel review.
- **Shared state:** task packets are individual JSON files. Avoid
  having two processes write the same packet at the same time; one
  orchestrator per packet keeps the recorded history trustworthy.

## Limits summary

- Python 3.10+, standard library only; no third-party runtime
  dependencies to install or audit.
- No network, model API, GitHub write, or publishing from the core
  tool or its tests. The full test suite runs offline.
- No background processes, daemons, or caches to manage. State is the
  JSON packet files you can read, diff, and delete.
- Memory use is proportional to the diff and test output held in
  memory. Extremely large inputs (tens of megabytes and up) should be
  trimmed as described above, mainly to keep reviewer prompts usable.
- Timing guardrails live in `tests/test_performance.py`. Run them from
  the repository root with `python -m unittest tests.test_performance
  -v`, or as part of the full suite with `python -m unittest discover
  -s tests -v`.
