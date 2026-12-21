# Master Guide

## The problem

Coding agents are fast and confident. The failure mode is not slowness;
it is rubber-stamping: a human (or the same agent) approving work whose
evidence was never independently checked. The canonical example: a
builder makes a failing test pass by skipping it, and the summary says
"all tests pass."

## The approach

1. **Packet first.** Goal, constraints, acceptance criteria, scope,
   protected paths, accountable human, builder/reviewer actors — written
   before code, so review has something to judge against.
2. **Builder builds, returns evidence.** Diff + real test output +
   exact commands. Summaries are not evidence.
3. **Reviewer judges independently.** A different actor checks the diff
   and output against the packet. The deterministic gate catches
   test-integrity cheating, protected-path changes, secrets,
   out-of-scope edits, missing/junk evidence, and self-review.
4. **Revise loops with findings.** Findings reach the next builder
   prompt verbatim. Repeated findings with no progress escalate.
5. **Humans decide.** Ambiguity, high risk, cap exhaustion, and
   guardrail hits escalate. The human records approve/reject/waive/
   resume with `decide`. A gate `pass` is never merge approval.

## Operating rules that survive 15 years

- Keep the gate deterministic, offline, and model-free. Models change
  every year; the contract must not.
- Bind every decision to evidence hashes and actor identity from day
  one. Provenance cannot be backfilled.
- Derive risk from the diff, never from the builder's self-declaration.
- Version the packet format; preserve unknown fields losslessly.
- Dogfood: this repository's own changes go through its own gate.

## What this is not

Not an agent runtime, orchestrator, hosted platform, auto-merger, or
LLM judge. Those layers will be rebuilt many times over 15 years. The
durable asset is the standard + gate + reference implementation.
