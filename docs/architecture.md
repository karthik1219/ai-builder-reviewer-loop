# Architecture

`ai-builder-reviewer-loop` is a standard-library-only Python 3.10+ command-line tool
for running one builder and a separate reviewer panel through a bounded fix
loop. It records the task, the evidence, and the decision at each step. A
human lead is brought in only when the loop cannot settle the work on its
own.

The tool prepares evidence for a decision. It does not write code itself,
call a model, merge changes, or publish anything.

## The loop

```text
Human lead
    |  goal, constraints, iteration cap
    v
Task packet ----> Builder prompt ----> Builder (external agent or person)
    ^                                        |
    |                                        | diff + test output
    |                                        v
    |                              Reviewer panel
    |                              - expert prompts
    |                              - rubric evaluation
    |                              - test-integrity checks
    |                                        |
    |                    +-------------------+-------------------+
    |                    |                   |                   |
    |                  pass               revise             escalate
    |                    |                   |                   |
    |                    v                   v                   v
    +-- fix prompt with findings     ready for human     human decision
        (next iteration,             approval            required
         if under the cap)
```

One pass through the loop works like this:

1. **Define the task.** The human lead records a goal, constraints, an
   iteration cap, and the expert roles selected for the task type. This is
   stored as a task packet (local JSON).
2. **Build.** The tool generates a builder prompt from the packet. The
   builder — an external coding agent or a person — does the work outside
   this tool and returns a diff and test output as evidence.
3. **Review.** The tool generates reviewer prompts for the selected expert
   roles and evaluates the submitted diff and test output against a rubric.
   Test-integrity checks look for shortcuts such as added skip/xfail or
   disabled markers, deleted tests, weakened assertions, and broad exception
   swallowing where those patterns can be detected from the diff.
4. **Decide.** Every evaluation ends in exactly one decision:
   - `pass` — the evidence meets the rubric. The work is ready for the human
     lead to approve; the tool does not approve or merge it.
   - `revise` — findings go back to the builder with critique, and the loop
     runs another iteration if it is under the cap.
   - `escalate` — the loop stops and the human lead decides.
5. **Escalate when needed.** Repeated rejection, ambiguity in the task,
   high risk, or reaching the iteration cap escalates to the human lead
   instead of looping further. The packet records the escalation reason.

The example this design is built around: a builder makes a failing test pass
by skipping it. The reviewer panel flags the added skip marker, the decision
is `revise` with that finding attached, and the builder has to fix the code
or the test properly. If the same shortcut keeps coming back until the
iteration cap, the decision becomes `escalate` and a person looks at it.

## Why builder and reviewer are separate

The builder is rewarded for finishing. The reviewer is only rewarded for
finding problems in the evidence. Keeping those roles in separate prompts,
with the reviewer judging the diff and test output rather than the builder's
summary of them, is what makes the `revise` decision meaningful. A reviewer
that only reads the builder's own account of the work would rubber-stamp it,
which is the failure this loop exists to prevent.

## Components

The package is `src/ai_builder_reviewer_loop/`. Each module has one job, and the
boundaries below are the integration contract between them.

| Module | Responsibility | Does not do |
| --- | --- | --- |
| `experts.py` | Registry of exactly 20 expert roles (`Expert`, `EXPERTS`, `list_experts()`, `get_expert(id)`, `select_experts(task_type)`) | Run agents or hold task state |
| `models.py` | `Finding`, `Evaluation`, and `TaskPacket` dataclasses, with `to_dict()` / `from_dict()` for persisted state | File I/O or decision logic |
| `prompts.py` | `builder_prompt(packet)` and `reviewer_prompt(packet, diff="", test_output="")` | Call a model; prompts are text for an external builder/reviewer |
| `integrity.py` | `detect_test_integrity_issues(diff)` and `detect_test_output_issues(test_output)`, returning `Finding` objects | Decide pass/revise/escalate on its own |
| `rubric.py` | `evaluate(diff="", test_output="", iteration=1, max_iterations=3, ambiguity=False, high_risk=False)` returning an `Evaluation` | Read or write task packets |
| `loop.py` | Packet creation, recording an evaluation, iteration-cap and escalation transitions | Prompt wording or storage format details |
| `storage.py` | Atomic JSON save/load for task packets | Interpret packet contents beyond serialization |
| `report.py` | Plain-text and accessible HTML run reports from packet state | Change state; reports are read-only views |
| `cli.py` | `argparse` CLI: `experts`, `init`, `prompt`, `evaluate`, `status` | Business logic beyond wiring inputs to the modules above |

Dependency direction is one-way: the CLI calls the loop, prompts, rubric,
and report modules; those depend on the models and the expert registry;
nothing depends on the CLI. The rubric and integrity checks are pure
functions of their inputs, so they can be tested without files, a network,
or a model.

### CLI exit codes

Scripts and CI can act on the decision without parsing output:

| Exit code | Meaning |
| --- | --- |
| 0 | Success, or an evaluation decision of `pass` |
| 2 | Usage or input error |
| 3 | Evaluation decision of `revise` |
| 4 | Evaluation decision of `escalate` |

## State and transitions

State is a single task packet stored as local JSON. The packet records the
goal, constraints, selected experts, iteration cap, current state, findings,
and escalation reason. Saving is atomic, so an interrupted write does not
leave a half-written packet behind.

Conceptually, a packet moves through these states:

```text
created --> awaiting_build --> awaiting_review --+--> passed
                ^                                  |
                |                                  +--> revise
                |                                  |    (iteration < cap)
                +----------------------------------+
                                                   |
                                                   +--> escalated
                                                        (cap reached,
                                                         ambiguity, or
                                                         high risk)
```

Transition rules:

- A packet starts when the task is defined; no evaluation exists yet.
- Submitting a diff and test output moves the packet to review. The
  evaluation, its findings, and its decision are recorded on the packet.
- `pass` is terminal for the loop. The next step — approval, merge,
  release — belongs to the human lead and happens outside this tool.
- `revise` increments the iteration and returns the packet to the builder
  with the findings attached, provided the iteration cap has not been
  reached.
- `escalate` is terminal for the loop. It happens when the iteration cap is
  reached without a pass, or when the evaluation is marked ambiguous or
  high risk. The escalation reason is recorded so the human lead can see
  why the loop stopped instead of guessing.
- There is no transition that skips review, and no way for the builder's
  own output to mark a packet as passed. Only a recorded evaluation can do
  that.

The exact persisted state values are defined by `models.py` and `loop.py`;
this document describes the transitions those values must support.

## Evidence, not summaries

Decisions are based on artifacts a reviewer can check: the diff and the
test output. Findings name the specific problem found in that evidence.
This has two consequences:

- If there is no diff or no test output, there is nothing to pass. Missing
  evidence is a finding, not a pass.
- The integrity checks are pattern-based and deliberately narrow. They
  catch known shortcuts in a diff — added skip markers, deleted tests,
  weakened assertions, swallowed exceptions — and report them as findings.
  They do not prove a change is correct, and a clean integrity result does
  not override other rubric findings.

## Trust and safety boundaries

- **No network, no model API, no GitHub writes.** The core tool and its
  tests run fully offline. Builders and reviewers are external; this tool
  only generates their prompts and judges the evidence they return.
- **Local state only.** Task packets are JSON files the user controls.
  Nothing is uploaded anywhere.
- **No self-approval.** The tool never merges, publishes, or marks its own
  output as approved. `pass` means "ready for a human to approve."
- **Bounded loops.** The iteration cap is part of the packet, so a loop
  that is not converging stops and escalates instead of running
  indefinitely.
- **Secrets stay out.** Diffs and test output are evidence the user
  supplies; users should not paste credentials into a packet, a diff, or a
  report. Reports reproduce packet contents, so treat a report with the
  same care as the packet it came from.

## Non-goals

This project deliberately does not:

- Write, edit, or execute code. Builders and test runners are external.
- Call any AI model or require an API key.
- Merge pull requests, publish packages, or change repository settings.
- Replace code review by people. It structures the review loop and records
  evidence; the human lead still approves the result.
- Guarantee that a change is correct or secure. The rubric and integrity
  checks catch specific, detectable problems; they are not a proof.
- Support multi-user hosting, accounts, or a web service. State is local
  JSON for one lead running one loop at a time per packet.
- Claim adoption, users, or results it does not have. Documentation states
  what the code does today; anything else is labeled as future work.

## Extension points

These are possible later additions, not current behavior. Each one fits
behind an existing boundary so the core loop does not change:

- **More rubric checks** behind `rubric.evaluate()`, as long as they return
  findings with evidence and keep the three-decision contract.
- **More integrity patterns** in `integrity.py`, each with a test diff that
  triggers it and one that does not.
- **Additional expert roles** would change the registry size, which is
  currently fixed at exactly 20 and covered by a test; that is a deliberate
  product decision, not a casual edit.
- **Report formats** in `report.py`, keeping the plain-text and accessible
  HTML outputs working.
- **Automation around the CLI** (for example in CI) using the documented
  exit codes, without giving the tool itself merge or publish rights.

## Design principles

1. The reviewer judges evidence, not the builder's summary.
2. Every evaluation ends in `pass`, `revise`, or `escalate` — never a
   silent default.
3. Loops are bounded; non-convergence escalates to a person with the
   reason recorded.
4. The tool prepares decisions; humans make them.
5. Offline, standard-library-only, and testable without credentials.
