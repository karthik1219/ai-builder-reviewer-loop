# Demo walkthrough (60–90 seconds)

A short, honest demo of `ai-builder-reviewer-loop`: a builder does the work, a
separate reviewer panel checks the evidence, and only real decisions reach
the human lead.

![Diagram: human lead assigns a task to a builder, a reviewer panel of 20 expert roles checks the work, and the result is pass, revise, or escalate.](assets/ai-builder-reviewer-loop.svg)

## What this tool does — and does not do

- It records a task packet, generates builder and reviewer prompts, and
  evaluates a diff and test output against a rubric.
- It checks test integrity: added skip/xfail/disabled markers, deleted
  tests, weakened assertions, and similar shortcuts.
- Every evaluation ends in one decision: `pass`, `revise`, or `escalate`.
- It does **not** call a model, merge code, publish anything, or approve
  its own work. State is local JSON. A human makes the final call.
- It is standard-library-only Python 3.10+. No network is needed.

## Before recording

The CLI has five commands: `experts`, `init`, `prompt`, `evaluate`, and
`status`. Exit codes are part of the contract:

| Exit code | Meaning |
|---|---|
| 0 | Pass / success |
| 2 | Usage or input error |
| 3 | Revise |
| 4 | Escalate |

Install the project first (editable install from the repository root),
then use the `ai-builder-reviewer-loop` console script:

```bash
pip install -e .
ai-builder-reviewer-loop --help
ai-builder-reviewer-loop experts --help
ai-builder-reviewer-loop init --help
ai-builder-reviewer-loop prompt --help
ai-builder-reviewer-loop evaluate --help
ai-builder-reviewer-loop status --help
```

This is a src-layout package, so `python -m ai_builder_reviewer_loop` does not
work from an uninstalled checkout; it needs the install above or
`PYTHONPATH=src`. The commands in this walkthrough use the console
script. Never record a command that was not run verbatim first.

Use a clean terminal: no personal paths, usernames, tokens, or private
repository names on screen.

## The example: a skipped failing test

The builder was asked to fix the failing login test. Instead of fixing
the code, it marked the test as skipped so the suite goes green. That
change is in `examples/skipped-test.diff`, with the failing output in
`examples/failing-test-output.txt`.

The suite passes. The work is still wrong. This is the shortcut the
reviewer is there to catch.

## Script

### 0–10s — The problem

On screen: the banner diagram above.

> "When an AI builder reports back, the easy move is to rubber-stamp it.
> This loop makes a separate reviewer check the evidence first."

### 10–25s — Set up the task

On screen: list the expert registry, then create a task packet for the
login-test fix.

```bash
ai-builder-reviewer-loop experts
ai-builder-reviewer-loop init "Fix the failing login test" --title "Fix login test" --type testing --output packet.json
```

> "There are 20 expert roles in the registry. The ones relevant to this
> task type are selected, and the goal, constraints, and iteration cap
> are recorded in a task packet."

### 25–40s — Builder and reviewer prompts

On screen: generate the prompts from the packet.

```bash
ai-builder-reviewer-loop prompt packet.json --role builder
ai-builder-reviewer-loop prompt packet.json --role reviewer --diff-file examples/skipped-test.diff --test-output-file examples/failing-test-output.txt
```

> "The builder gets its instructions. The reviewer gets a separate
> prompt, with the diff and test output as evidence — not the builder's
> summary of itself."

### 40–65s — The reviewer catches the skip

On screen: evaluate the diff containing the added skip marker. Show the
decision and the exit code.

```bash
ai-builder-reviewer-loop evaluate --packet packet.json --diff-file examples/skipped-test.diff --test-output-file examples/failing-test-output.txt
echo $?
```

Expected result: decision `revise`, exit code `3`, with a finding that
names the added skip marker.

> "The tests are green, but a test was skipped to get there. The
> decision is revise, and the critique goes back to the builder. It
> does not reach the human as a routine approval."

### 65–85s — Fix, re-check, status

On screen: evaluate the fixed version in `examples/fixed-test.diff`
(skip removed, test passing for real, output in
`examples/passing-test-output.txt`), then show the packet status.

```bash
ai-builder-reviewer-loop evaluate --packet packet.json --diff-file examples/fixed-test.diff --test-output-file examples/passing-test-output.txt
echo $?
ai-builder-reviewer-loop status packet.json
```

Expected result: decision `pass`, exit code `0`. The status view shows
the recorded iterations and findings.

> "Now the test passes without the shortcut, so the decision is pass —
> ready for a human to approve. If the builder kept failing, or the
> task hit its iteration cap, the decision would be escalate, exit
> code 4, and the human would get the evidence and the reason."

### 85–90s — Close

> "Builder, reviewer, human. In that order, every time."

## Recording checklist

- [ ] Every command above was run verbatim, exactly as written, before
      recording.
- [ ] The skipped-test evaluation really returned `revise` (exit 3) and
      the fixed version really returned `pass` (exit 0). Do not stage
      output the tool did not produce.
- [ ] Captions are burned in or provided as a transcript; most viewers
      watch muted.
- [ ] No tokens, emails, personal paths, or private code in any frame.
- [ ] Total runtime is 60–90 seconds; idle terminal time is trimmed.
- [ ] No claims about users, downloads, speed, or replacing engineers.
      The claim is narrow: shortcuts get caught and sent back, and only
      genuine decisions escalate.
