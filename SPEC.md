# Builder–Reviewer Loop Specification

Version: schema **2**, rubric **2**. This is the normative contract.
The Python package in this repository is the reference implementation;
other implementations conform by matching this spec and the schemas in
`schemas/`, not by copying the code.

## Principles

1. **Author/judge separation.** The actor that builds never reviews its
   own work. Builder and reviewer identities are recorded; identical
   actors escalate (`self-review`).
2. **Evidence over summaries.** Decisions judge the diff and test
   output, never the builder's claim about them.
3. **Missing evidence never passes.** Empty diff, empty test output, or
   output with no recognizable pass signal is a finding.
4. **Bounded loops.** Iterations are capped by the packet. The packet is
   authoritative; callers cannot override its limits.
5. **Humans decide.** `pass` is gate evidence, not merge approval.
   Approval, rejection, waiver, and resume are recorded human decisions
   with decider, timestamp, and reason.
6. **Deterministic gate.** The gate is offline, standard-library-only in
   the reference implementation, and calls no model API. Semantic
   judgment belongs to reviewer agents/humans, whose structured
   verdicts the gate composes most-severe-wins.
7. **Checkable record.** Every evaluation binds SHA-256 hashes of the
   exact evidence judged. History entries are hash-chained; `verify`
   detects silent edits. Hashes prove the record was not changed after
   the head hash was anchored (PR/commit); they do not prove evidence
   was genuine when first recorded.

## Decisions and exit codes

| Decision | Meaning | Exit |
| --- | --- | ---: |
| `pass` | No blocking/major findings; positive pass evidence present | 0 |
| usage/input error | Bad arguments or unreadable input | 2 |
| `revise` | Fixable findings; work returns to the builder | 3 |
| `escalate` | Human decision required | 4 |

Escalation is mandatory for: ambiguity/high risk, iteration cap reached
with findings, repeated findings with no progress (third occurrence),
protected-path changes (CI, gate, skill, test harness, credentials),
detected secrets, self-review, and any reviewer `escalate` verdict.

## Packet (schema v2)

See `schemas/task-packet.schema.json`. Required record fields include
`schema_version`, identity/title/task, builder/reviewer expert roles,
constraints, acceptance criteria, scope/protected paths, accountable
human, builder/reviewer actors, iteration state, hash-chained
`history`, recorded human `decisions`, and timestamps. Unknown fields
must round-trip losslessly through `extensions` so newer packets never
lose data in older tools.

## Reviewer verdicts

See `schemas/reviewer-verdict.schema.json`. A verdict is
`pass`/`revise`/`escalate` with optional findings. Composition is
most-severe-wins: a reviewer `revise` or `escalate` can never be
overridden by a clean deterministic run. Unparseable verdicts, including empty decisions, never pass.

## Finding codes (registry)

Stable codes include: `missing-diff-evidence`,
`missing-test-output-evidence`, `no-positive-pass-evidence`,
`test-deselected`, `test-failure`, `added-skip-marker`,
`protected-path-change`, `secret-detected`, `out-of-scope-change`,
`self-review`, `unparseable-reviewer-verdict`, plus the test-integrity
codes from the reference implementation. Codes are never renamed;
new codes are additive.

## Compatibility

Schema changes are additive within a major version. A tool must refuse
or clearly report a packet with a newer `schema_version` than it
supports, and must never silently drop unknown fields.
