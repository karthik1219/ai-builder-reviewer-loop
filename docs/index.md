# ai-builder-reviewer-loop documentation

![ai-builder-reviewer-loop banner](assets/ai-builder-reviewer-loop.svg)

`ai-builder-reviewer-loop` is a standard-library-only Python 3.10+ command-line tool
for running a builder → reviewer → fix loop with evidence-based gates. A
builder does the work, a separate reviewer judges the diff and test output,
rejected work returns with specific findings, and only genuine human
decisions escalate to the human lead.

The tool prepares task packets, prompts, and evaluations. It does not call a
model API, merge code, publish anything, or approve its own work. State is
local JSON, and the core tool and tests need no network access.

Start with [Start Here](start-here.md), the [SPEC](../SPEC.md), the [master guide](master-guide.md), the [roadmap](roadmap.md). Then the [README](../README.md) for installation, the quickstart, the
expert roles, the review rubric, and the escalation rules. This page is
the map for everything else.

## Quickstart

Requires Python 3.10 or later. No third-party packages are needed. Run these
from the repository root:

```bash
python -m pip install -e .
ai-builder-reviewer-loop experts
ai-builder-reviewer-loop demo
ai-builder-reviewer-loop init "Fix the failing login test" --title "Fix login test" --type testing --output packet.json
ai-builder-reviewer-loop prompt packet.json --role builder
ai-builder-reviewer-loop prompt packet.json --role reviewer --diff-file examples/skipped-test.diff --test-output-file examples/failing-test-output.txt
ai-builder-reviewer-loop evaluate --packet packet.json --diff-file examples/skipped-test.diff --test-output-file examples/failing-test-output.txt
ai-builder-reviewer-loop status packet.json
```

The `evaluate` step on the skipped-test example is expected to return a
`revise` decision and exit with code **3**. The builder skipped the failing
test instead of fixing it, and the test-integrity check catches that. Exit
code 3 is the loop working, not a crash.

### Exit codes

| Code | Meaning |
| ---: | --- |
| 0 | Success, or evaluation decision `pass` |
| 2 | Usage or input error |
| 3 | Evaluation decision `revise` |
| 4 | Evaluation decision `escalate` |

## How the loop works

1. **Create a task packet** with `init`. The packet records the goal,
   constraints, selected experts, iteration cap, state, findings, and
   escalation reason.
2. **Prompt the builder** with `prompt --role builder` and give the result to
   the coding agent or person doing the work.
3. **Collect evidence**: the diff and the test output, saved to files.
4. **Prompt the reviewer** with `prompt --role reviewer`, passing the diff
   and test-output files.
5. **Evaluate** the evidence with `evaluate`. This is a deterministic check
   of diff/test-output integrity, failing or skipped test output, missing
   evidence, ambiguity/high-risk flags, and the iteration cap; it does not
   by itself judge semantic task fit, which is the reviewer prompt / manual
   review step. The decision is `pass`, `revise`, or `escalate`, with
   findings recorded in the packet.
6. **Loop or escalate.** On `revise`, the findings go back to the builder.
   On `pass`, the human lead makes the final call. On `escalate`, the human
   lead decides how to proceed.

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

Use `ai-builder-reviewer-loop status packet.json` at any point to see a packet's
state, iteration count, latest findings, and escalation reason.

## Commands

| Command | Purpose |
| --- | --- |
| `ai-builder-reviewer-loop experts` | List the registry of expert roles |
| `ai-builder-reviewer-loop demo` | Run the built-in skipped-test example through the reviewer gate |
| `ai-builder-reviewer-loop init ... --output packet.json` | Create a task packet for a goal and task type |
| `ai-builder-reviewer-loop prompt packet.json --role builder` | Generate the builder prompt from a packet |
| `ai-builder-reviewer-loop prompt packet.json --role reviewer --diff-file <diff> --test-output-file <output>` | Generate the reviewer prompt from a packet and evidence |
| `ai-builder-reviewer-loop evaluate --packet packet.json --diff-file <diff> --test-output-file <output>` | Run the deterministic rubric checks on the evidence and record the decision |
| `ai-builder-reviewer-loop status packet.json` | Show a packet's state, findings, and escalation reason |

Run any command with `--help` for its full options, including the supported
task types for `init`.

## Review rubric and escalation

The deterministic CLI `evaluate` checks test integrity in the diff (added
skip/xfail/disabled markers, deleted tests, weakened assertions, broad
exception swallowing), failing or skipped results in the supplied test
output, missing evidence, the `--ambiguity` and `--high-risk` flags, and the
iteration cap. Missing evidence must not pass: a missing or empty diff, or
missing or empty test output, is a finding, not a pass.

The CLI does not by itself judge semantic task fit — whether the diff
actually addresses the goal and constraints — and it does not detect repeated
identical findings across iterations. Those are responsibilities of the
reviewer prompt / manual review step; repeated failure reaches the human
through the iteration cap, or sooner if the reviewer or human lead flags
ambiguity or high risk.

The decision is one of:

- **`pass`** (exit 0) — required evidence was present and the deterministic
  checks found no blocking or major findings. This is not by itself a
  semantic correctness judgment; the human lead still makes the final call
  on merging or releasing.
- **`revise`** (exit 3) — findings go back to the builder for another
  iteration.
- **`escalate`** (exit 4) — the human lead decides. Escalation happens when
  work at the iteration cap (3 iterations by default) still has
  blocking/major findings or failing tests, when work goes beyond the cap,
  or when the reviewer or human lead flags ambiguity (`--ambiguity`) or
  high risk (`--high-risk`). Clean work exactly at the cap may still pass.

See the [README](../README.md#review-rubric) for the full rubric and
[escalation rules](../README.md#escalation-rules).

## Documentation map

| Page | Contents |
| --- | --- |
| [README](../README.md) | Problem, how it works, quickstart, step-by-step usage, the expert roles, rubric, escalation rules, example session, project structure |
| [Architecture](architecture.md) | Design of the loop, packet lifecycle, and module boundaries |
| [Data model](data-model.md) | Task packet, finding, and evaluation data model |
| [Example session](example-session.md) | Worked example session built around the skipped-test regression case |
| [Demo walkthrough](demo.md) | Short demo of the builder, reviewer, and fix loop |
| [Run evidence](run-evidence.md) | What evidence the tool prepares for the human lead |
| [Performance and limits](performance.md) | Runtime and scale limits of the local tool |
| [GitHub setup](github-setup.md) | Maintainer checklist for repository setup |
| [Release checklist](release-checklist.md) | Steps for cutting a release |
| [Contributing](../CONTRIBUTING.md) | How to contribute changes and tests |
| [Security policy](../SECURITY.md) | Reporting security issues and secret-handling rules |
| [License](../LICENSE) | MIT license text |

## Examples

The `examples/` directory contains the skipped-test case used in the
quickstart:

- `examples/skipped-test.diff` — a diff that skips the failing login test
  instead of fixing it.
- `examples/fixed-test.diff` — the corresponding diff that fixes the problem
  instead of skipping the test.
- `examples/failing-test-output.txt` — the failing test output.
- `examples/passing-test-output.txt` — the passing test output.

Evaluating the skipped-test pair against a packet returns `revise` with exit
code 3 before the iteration cap. It escalates when the cap is reached with
unresolved findings, or when the reviewer or human lead flags ambiguity or
high risk.

## Development

Install in editable mode and run the test suite from the repository root:

```bash
python -m pip install -e .
python -m unittest discover -s tests -v
```

The suite runs offline with the standard library only. Before handing off a
change, confirm the full suite passes, the expert registry still contains
its roles, and the skipped-test example still evaluates to `revise`
with exit code 3. If you change a command, flag, or output, update the
README and this page in the same change and re-run every command you touched.
