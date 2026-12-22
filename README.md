# ai-builder-reviewer-loop

![ai-builder-reviewer-loop banner](docs/assets/ai-builder-reviewer-loop.svg)

**The master repository for the builder–reviewer approach** — the one
place to go through if you want agents to build code that a separate
reviewer actually checks. Start with [docs/start-here.md](docs/start-here.md).

A builder–reviewer loop with expert roles, test-integrity checks,
evidence-bound provenance, guardrails, and human escalation gates.
Normative contract in [SPEC.md](SPEC.md), schemas in
[schemas/](schemas/), copyable adoption kit in [templates/](templates/).

`ai-builder-reviewer-loop` is a standard-library-only Python 3.10+ command-line tool
for running one piece of work through a simple loop: a builder does the work,
a separate reviewer checks it against evidence, rejected work goes back with
specific findings, and only genuine human decisions escalate to the human lead.

The tool prepares task packets, prompts, and evaluations. It does not call a
model API, merge code, publish anything, or approve its own work. State is
local JSON, and the core tool and tests need no network access.

## The problem

When one agent both writes code and judges it, routine recommendations get
rubber-stamped and shortcuts slip through. A common example: a builder makes
a failing test pass by skipping the test instead of fixing the bug. Without a
separate reviewer checking the diff and the test output, that shortcut looks
like success.

This tool separates the roles:

- The **builder** works from a task packet that states the goal and constraints.
- The **reviewer** judges the resulting diff and test output, not the builder's
  summary of them.
- **Rejected work returns with findings**, so the next attempt fixes named
  problems instead of starting over.
- **The human lead decides only what needs a human**: work flagged as
  ambiguous or high risk, or work that still has not passed at the
  iteration cap.

## How it works

1. **Create a task packet.** Record the goal, task type, selected experts,
   constraints, and iteration cap in a local JSON file.
2. **Prompt the builder.** Generate a builder prompt from the packet and give
   it to whichever coding agent or person is doing the work.
3. **Collect evidence.** Save the resulting diff and test output to files.
4. **Prompt the reviewer.** Generate a reviewer prompt that includes the diff
   and test output.
5. **Evaluate.** Run the deterministic CLI checks on the diff and test
   output: test integrity, failing or skipped test output, missing
   evidence, ambiguity/high-risk flags, and the iteration cap. The decision
   is `pass`, `revise`, or `escalate`. Judging whether the change actually
   fits the task is the reviewer prompt / manual review step, not something
   the CLI decides on its own.
6. **Loop or escalate.** On `revise`, send the findings back to the builder
   and repeat. On `pass`, the human lead makes the final call. On `escalate`,
   the human lead decides how to proceed.

```mermaid
flowchart TD
    A["Human defines task packet"] --> B["Builder produces diff and test output"]
    B --> C["Independent reviewers assess evidence"]
    C --> D["Deterministic gate evaluates rules and verdicts"]
    D --> E{"Decision"}
    E -->|pass| F["Human reviews evidence"]
    E -->|revise| G["Return findings within iteration limit"]
    G --> B
    E -->|escalate| H["Human decides how to proceed"]
    classDef human fill:#dbeafe,stroke:#2563eb,color:#172554
    classDef gate fill:#e0e7ff,stroke:#4f46e5,color:#1e1b4b
    classDef revise fill:#fef3c7,stroke:#b45309,color:#78350f
    classDef stop fill:#fee2e2,stroke:#b91c1c,color:#7f1d1d
    class A,F,H human
    class D,E gate
    class G revise
```

## Master-repo map

- [Start Here](docs/start-here.md) — 5-minute, 30-minute, and adoption-level routes (L0 method → L4 fleet)
- [SPEC.md](SPEC.md) — normative contract; [schemas/](schemas/) — packet/evaluation/verdict JSON Schemas
- [Master guide](docs/master-guide.md) — principles and operating model
- [Roadmap](docs/roadmap.md) — where this approach goes next
- [Templates](templates/) — CI gate/shadow, decision record, waiver, AGENTS.md

New in v0.2: schema-v2 packets with provenance and actor identity,
evidence hashes with hash-chained history (`verify`), guardrails that
auto-escalate protected-path/secret/out-of-scope changes, positive
pass evidence, closed revise loop, structured reviewer verdicts, and
recorded human decisions (`decide`).

## Quickstart

Requires Python 3.10 or later. No third-party packages are needed.

Install the tool in editable mode from the repository root:

```bash
python -m pip install -e .
```

List the expert roles:

```bash
ai-builder-reviewer-loop experts
```

Run the built-in demo. A builder skips a failing login test instead of
fixing it, and the reviewer sends the work back:

```bash
ai-builder-reviewer-loop demo
```

The demo returns a `revise` decision and exit code **3**. That is the loop
working as intended.

Create a task packet for a testing task:

```bash
ai-builder-reviewer-loop init "Fix the failing login test" --title "Fix login test" --type testing --output packet.json
```

Generate the builder prompt:

```bash
ai-builder-reviewer-loop prompt packet.json --role builder
```

After the builder has done the work, generate a reviewer prompt from the
evidence. This example uses the sample files in `examples/`, where the
builder skipped the failing test instead of fixing it:

```bash
ai-builder-reviewer-loop prompt packet.json --role reviewer --diff-file examples/skipped-test.diff --test-output-file examples/failing-test-output.txt
```

Evaluate that evidence against the rubric:

```bash
ai-builder-reviewer-loop evaluate --packet packet.json --diff-file examples/skipped-test.diff --test-output-file examples/failing-test-output.txt
```

This evaluation is expected to return a `revise` decision and exit with
code **3**: skipping the test is a test-integrity finding, not a fix. That is
the loop working as intended — the findings go back to the builder.

Check the packet state at any point:

```bash
ai-builder-reviewer-loop status packet.json
```

### Exit codes

| Code | Meaning |
| ---: | --- |
| 0 | Success, or evaluation decision `pass` |
| 2 | Usage or input error |
| 3 | Evaluation decision `revise` |
| 4 | Evaluation decision `escalate` |

Scripts can branch on these codes. In particular, do not treat exit code 3
as a crash: it means the reviewer rejected the work and it needs another
iteration.

## Use it in Claude Code or ChatGPT / Codex

There is no one-click plugin install yet. Integration is copy-the-instructions
plus the CLI gate below.

### Claude Code

Copy this repo's `skill/` folder into your Claude skills directory:

```bash
git clone https://github.com/karthik1219/ai-builder-reviewer-loop.git
mkdir -p ~/.claude/skills/ai-builder-reviewer-loop
cp -R ai-builder-reviewer-loop/skill/. ~/.claude/skills/ai-builder-reviewer-loop/
```

For one project only, use `.claude/skills/ai-builder-reviewer-loop/` inside
that project instead of `~/.claude/skills/`. Then ask Claude Code to use the
ai-builder-reviewer-loop skill for the task: one agent builds, a separate
reviewer judges the diff and test output, and rejected work loops back.

### ChatGPT / Codex

Copy `templates/AGENTS.md` into your project root as `AGENTS.md`. The agent
reads it as standing instructions: it is the builder, it never approves its
own work, and it returns evidence (diff, exact test commands, real output,
exit codes) for a separate reviewer.

### Any agent, with the CLI as the gate

```bash
git clone https://github.com/karthik1219/ai-builder-reviewer-loop.git
cd ai-builder-reviewer-loop
python -m pip install -e .
ai-builder-reviewer-loop demo
```

`demo` should return `revise` with exit code 3 — that is the loop catching a
builder that skipped a failing test. For real work: `init` a packet, give the
builder prompt to one agent, give the reviewer prompt plus evidence (diff,
test output, acceptance criteria) to a different agent, then `evaluate`
decides pass / revise / escalate. The reviewer never sees the builder's
summary — that wall is the point.

## Step-by-step usage

### 1. See the expert roles

```bash
ai-builder-reviewer-loop experts
```

This lists the registry of expert roles. Roles are selected by
task type when a packet is created, so a testing task gets testing and review
roles rather than, for example, packaging roles.

### 2. Create a task packet

```bash
ai-builder-reviewer-loop init "Fix the failing login test" --title "Fix login test" --type testing --output packet.json
```

The packet is a JSON file that records the goal, constraints, selected
experts, iteration cap, current state, findings, and escalation reason if one
is set. Keep it with the work it describes; it is the record of the loop.
Run `ai-builder-reviewer-loop init --help` for the supported task types and options.

### 3. Prompt the builder

```bash
ai-builder-reviewer-loop prompt packet.json --role builder
```

Give the generated prompt to the builder — a coding agent, a model session,
or a person. The prompt carries the goal and constraints from the packet, so
the builder and reviewer are working from the same statement of the task.

### 4. Collect the evidence

When the builder finishes, save two things to files:

- the diff of the change, and
- the test output from running the relevant tests.

The reviewer judges this evidence. A builder summary that says "tests pass"
is not evidence; the test output is.

### 5. Prompt the reviewer

```bash
ai-builder-reviewer-loop prompt packet.json --role reviewer --diff-file examples/skipped-test.diff --test-output-file examples/failing-test-output.txt
```

Replace the example paths with your own diff and test-output files. The
reviewer prompt includes the packet, the diff, and the test output, and asks
for findings against the rubric below. Semantic judgment — whether the diff
actually addresses the goal and constraints, without unrelated changes — is
the reviewer's job in this step (a model session or a person), because the
deterministic CLI evaluation does not judge task fit by itself.

### 6. Evaluate

```bash
ai-builder-reviewer-loop evaluate --packet packet.json --diff-file examples/skipped-test.diff --test-output-file examples/failing-test-output.txt
```

Evaluation runs deterministic checks only: diff/test-output integrity,
failing or skipped test output, missing evidence, the `--ambiguity` and
`--high-risk` flags, and the iteration cap. It records the findings and
decision in the packet and exits with the code for that decision (see the
exit-code table above). Missing evidence must not pass: an empty or absent
diff, or empty or absent test output, is a finding, not a pass. The CLI does
not by itself judge semantic task fit, and it does not detect repeated
identical findings across iterations — that judgment belongs to the reviewer
step, and repeated failure reaches the human through the iteration cap.

### 7. Act on the decision

- **`pass` (exit 0):** the deterministic checks found no blocking or major
  findings and the required evidence was present. That is not by itself a
  judgment that the change is semantically correct; the reviewer step and
  the human lead still make the final call on merging or releasing, and the
  tool does not do that.
- **`revise` (exit 3):** send the findings back to the builder, let it fix
  the named problems, then collect fresh evidence and evaluate again. Each
  round counts toward the iteration cap.
- **`escalate` (exit 4):** stop the loop and put the decision to the human
  lead, with the packet as the record of what was tried and found.

### 8. Check status

```bash
ai-builder-reviewer-loop status packet.json
```

Use this to see where a packet stands: its state, iteration count, latest
findings, and escalation reason if it has one.

## Expert roles

Run `ai-builder-reviewer-loop experts` for the authoritative list,
including the identifier for each role.

| # | ID | Role | Focus |
| ---: | --- | --- | --- |
| 1 | `product-architecture` | Product and Architecture | Product scope, system design, and module boundaries |
| 2 | `python-core-engine` | Python Core Engine | Core Python package design and implementation quality |
| 3 | `cli-ux` | CLI UX | Command-line interface, help text, and exit-code behaviour |
| 4 | `agent-registry-prompts` | Agent Registry and Prompts | Expert registry, role definitions, and prompt contracts |
| 5 | `orchestration-scheduling` | Orchestration and Scheduling | Task sequencing, iteration caps, and loop state transitions |
| 6 | `coding-workflow` | Coding Workflow | General feature and bug-fix implementation workflow |
| 7 | `code-review-workflow` | Code Review Workflow | Correctness and readability review against a stated rubric |
| 8 | `testing-qa` | Testing and QA | Test strategy, coverage of changed behaviour, and test integrity |
| 9 | `security-secrets` | Security and Secrets | Secret handling, unsafe input, and least-privilege defaults |
| 10 | `git-github-integration` | Git and GitHub Integration | Repository hygiene, issue and pull-request templates, and handoff |
| 11 | `ci-cd` | CI/CD | Continuous integration checks and build automation |
| 12 | `readme-documentation` | README and Documentation | Accurate, plain documentation with commands that actually run |
| 13 | `presentation-demo-assets` | Presentation and Demo Assets | Demo walkthroughs and diagrams that match the real behaviour |
| 14 | `data-models-storage` | Data Models and Storage | Data models, persisted state, and storage schema safety |
| 15 | `observability-logging` | Observability and Logging | Run evidence, logging, and reports that show what happened |
| 16 | `reliability-error-handling` | Reliability and Error Handling | Failure paths, retries, and recovery from bad input or state |
| 17 | `performance` | Performance | Runtime and scale limits, with measurements instead of guesses |
| 18 | `dashboard-ux-accessibility` | Dashboard UX and Accessibility | Readable, accessible reports and user-facing output |
| 19 | `packaging-release` | Packaging and Release | Package metadata, versioning, and the release checklist |
| 20 | `final-adversarial-reviewer` | Final Adversarial Reviewer | Independent final check that tries to break the claimed result |

Not every task uses every role. The packet records which experts were
selected for that task type, and the reviewer side of the loop should not be
the same role that built the work.

## Review rubric

Evaluation produces findings and one of three decisions: `pass`, `revise`, or
`escalate`. Findings are specific enough for the builder to act on; a bare
"looks wrong" is not a finding.

There are two distinct parts to review, and they should not be confused:

**What the deterministic CLI `evaluate` checks:**

- **Test integrity in the diff.** Added skip, xfail, or disabled markers on
  tests; deleted tests; weakened assertions; and broad exception swallowing
  that hides failures. Making a red test disappear is a finding, not a fix.
- **Test output.** Failing, erroring, or skipped results in the supplied
  test output.
- **Missing evidence.** A missing or empty diff, or missing or empty test
  output, is a finding and must not pass. No evidence is not a pass.
- **Ambiguity and high-risk flags.** The `--ambiguity` and `--high-risk`
  flags, set by the reviewer or human lead, escalate to a human decision.
  The CLI does not infer ambiguity or risk from the diff on its own.
- **Iteration cap.** Work that still has blocking/major findings or failing
  tests at the cap escalates; clean work exactly at the cap may still pass,
  and work beyond the cap always escalates.

**What the reviewer prompt / manual review is responsible for:**

- **Semantic task fit.** Whether the diff actually addresses the goal and
  constraints in the packet, is correct, and avoids unrelated changes. The
  CLI does not judge this by itself.
- **Repeated identical findings.** The CLI does not compare findings across
  iterations. If the same finding keeps coming back, the reviewer or human
  lead should say so, flag ambiguity or high risk where that applies, or let
  the iteration cap escalate the packet.

A `pass` means the required evidence was present and the deterministic checks
found no blocking or major findings. It is evidence for the human lead's
decision, not a merge approval or a semantic correctness judgment by itself.

## Escalation rules

The loop escalates to the human lead — decision `escalate`, exit code 4 —
when any of the following holds:

- **Iteration cap reached with unresolved findings.** The work is at the
  packet's cap (3 iterations by default) and still has blocking/major
  findings or failing tests, or it has gone beyond the cap. Clean work
  exactly at the cap may still pass. More automated rounds are unlikely to
  help; a human should look at why it keeps failing. This is also how
  repeated rejection reaches the human: the CLI does not detect repeated
  identical findings directly, so repeated failure escalates through the
  cap, or sooner if the reviewer or human lead flags it.
- **Ambiguity flagged.** The reviewer or human lead passes `--ambiguity`
  because the goal or constraints admit more than one reasonable reading,
  and picking one is a product decision, not a coding detail.
- **High risk flagged.** The reviewer or human lead passes `--high-risk`
  because the change touches security, data loss, credentials, or other
  areas where a wrong automatic pass costs more than a human review.

Escalation is a normal outcome, not a failure of the tool. The packet records
the escalation reason, the findings, and the iteration history so the human
lead can decide without reconstructing the loop from chat logs.

Routine work that passes the deterministic checks and the reviewer step does
not need the human lead's attention beyond the final call. That is the point:
human judgment goes to the decisions that need it.

## Example session

The sample in `examples/` is the skipped-test case: the login test was
failing, and the builder's diff skips it instead of fixing the underlying
problem.

```bash
python -m pip install -e .
ai-builder-reviewer-loop experts
ai-builder-reviewer-loop demo
ai-builder-reviewer-loop init "Fix the failing login test" --title "Fix login test" --type testing --output packet.json
ai-builder-reviewer-loop prompt packet.json --role builder
ai-builder-reviewer-loop prompt packet.json --role reviewer --diff-file examples/skipped-test.diff --test-output-file examples/failing-test-output.txt
ai-builder-reviewer-loop evaluate --packet packet.json --diff-file examples/skipped-test.diff --test-output-file examples/failing-test-output.txt
echo $?
ai-builder-reviewer-loop status packet.json
```

What to expect:

- `init` writes `packet.json` with the goal and the experts selected for a
  testing task.
- The builder prompt states the goal and constraints from the packet.
- The reviewer prompt includes the example diff and test output.
- `evaluate` reports a test-integrity finding for the skipped test, returns
  the `revise` decision, and exits with code **3** (shown by `echo $?`).
- `status` shows the packet state after that evaluation, including the
  recorded findings.

From there, the findings go back to the builder: fix the login bug, un-skip
the test, re-run the tests, and evaluate the new diff and output. If the
builder keeps skipping the test until the iteration cap is reached, the
decision becomes `escalate` and the human lead decides.

## Project structure

```text
ai-builder-reviewer-loop/
├── README.md
├── CONTRIBUTING.md
├── LICENSE
├── SECURITY.md
├── pyproject.toml
├── .gitignore
├── .github/
│   ├── ISSUE_TEMPLATE/
│   │   ├── bug_report.yml
│   │   └── feature_request.yml
│   ├── pull_request_template.md
│   └── workflows/
│       └── ci.yml
├── docs/
│   ├── index.md
│   ├── architecture.md
│   ├── data-model.md
│   ├── demo.md
│   ├── example-session.md
│   ├── github-setup.md
│   ├── performance.md
│   ├── release-checklist.md
│   ├── run-evidence.md
│   └── assets/
│       └── ai-builder-reviewer-loop.svg
├── examples/
│   ├── skipped-test.diff
│   ├── fixed-test.diff
│   ├── failing-test-output.txt
│   └── passing-test-output.txt
├── src/
│   └── ai_builder_reviewer_loop/
│       ├── __init__.py
│       ├── __main__.py
│       ├── cli.py          # argparse CLI: experts, init, prompt, evaluate, status
│       ├── experts.py      # registry of expert roles
│       ├── models.py       # Finding, Evaluation, TaskPacket
│       ├── prompts.py      # builder and reviewer prompt generation
│       ├── integrity.py    # test-integrity and test-output checks
│       ├── rubric.py       # pass / revise / escalate evaluation
│       ├── loop.py         # packet lifecycle and escalation transitions
│       ├── storage.py      # atomic JSON save/load for packets
│       └── report.py       # plain-text and accessible HTML run reports
├── skill/                  # skill package
│   ├── SKILL.md
│   ├── escalation-policy.md
│   ├── rubric.md
│   └── templates/
│       ├── builder.md
│       └── reviewer.md
└── tests/
    ├── test_adversarial.py
    ├── test_cli.py
    ├── test_core.py
    ├── test_loop.py
    ├── test_performance.py
    ├── test_reliability.py
    └── test_report.py
```

## Development

Install in editable mode, then run the test suite:

```bash
python -m pip install -e .
python -m unittest discover -s tests -v
```

The test suite runs offline with the standard library only; no network,
model API, or credentials are required. Before handing off a change:

1. Run the full test suite and confirm it passes.
2. Confirm the expert registry still lists its roles.
3. Run the skipped-test example evaluation and confirm it returns `revise`
   with exit code 3.
4. If you changed a command, flag, or output, update this README and
   `docs/index.md` in the same change, and re-run every command you touched.

## Contributing

Contributions are welcome. To keep the loop honest:

- Keep the builder and reviewer roles separate: the person or agent that
  writes a change should not be the only one who reviews it.
- Add or update tests for behavior changes, especially around the rubric,
  test-integrity checks, and escalation transitions.
- Do not weaken, skip, or delete a failing test to make a change pass. If a
  test is wrong, say why in the pull request and fix it openly.
- Keep the tool standard-library-only and offline-capable unless a change is
  explicitly agreed otherwise.
- Keep documentation commands accurate: every command in the README should
  run as written.
- Do not commit secrets, credentials, or personal data. See `SECURITY.md`
  for reporting security issues.

## License

MIT. See [LICENSE](LICENSE) for the full text.
