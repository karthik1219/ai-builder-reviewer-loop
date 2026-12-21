# The 100-Expert Review (Dec 2026)

Before the v0.2 master-repo upgrade, 100 expert agents reviewed this
repository as developers and senior architects, through the lens of the
next 15 years of agents taking over software engineering: architecture
(10), agent systems (10), senior developers (10), QA/verification
(10), security (10), data/AI (10), DevOps/SRE (10), product (10),
governance (10), and future scenarios (10). Each produced a written
report; each group produced a synthesis.

## Consensus verdict

The kernel is durable; the record was not. Author/judge separation,
evidence over summaries, missing-evidence-never-passes, bounded
iterations, human escalation, and the deterministic offline core
survive every scenario. But a `pass` was an assertion, not a checkable
claim: no schema version, timestamps, actor identity, or evidence
binding; reviewer findings never reached the next builder prompt;
escalation was terminal with no recorded human decision; and probes
showed CI-disabling, rubric-weakening, secret-bearing, and junk-evidence
diffs could pass.

## What changed in v0.2 because of the review

- Schema-v2 packet: provenance, actors, scope/protected paths,
  accountable human, decisions, timestamps, lossless unknown fields.
- Evidence SHA-256 binding + hash-chained history + `verify`.
- Guardrails: protected-path/secret/out-of-scope detection deriving
  risk from the diff; self-review escalation.
- Positive pass evidence required; deselected tests cannot pass.
- Closed revise loop; repeated-finding no-progress escalation.
- Human `decide` (approve/reject/waive/resume); packet-authoritative
  iteration limits.
- Structured reviewer verdicts, most-severe-wins.
- SPEC + JSON Schemas, Start Here adoption levels, templates,
  15-year roadmap, governance.

## Consensus: what not to build

No model-API judge in the gate, no auto-merge, no hosted platform, no
agent runtime/orchestrator, no telemetry, no certification before
conformance is mechanically checkable, no role-count expansion.
