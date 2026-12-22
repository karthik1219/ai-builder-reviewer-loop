# Roadmap — agents take over software engineering

Scenario-based planning. Dates are horizons, not predictions.

## Agents write, humans review

Most code is agent-written; review becomes the bottleneck. This repo:
schema-v2 packets, evidence binding, guardrails, human `decide`,
adoption levels L0–L3, CI gate templates. Success = a stranger gates a
PR in five minutes and trusts the record.

## Agent teams, human accountability

Builder/reviewer panels, model diversity as independence, structured
verdicts, outcome ledgers (merged/reverted/defect) measuring false-pass
rate. This repo: verdict composition (shipped), conformance kit for
ports, finding-code registry governance, eval corpus with false-pass
regression blocking merges.

## Autonomous fleets, proof-carrying change

Agents propose, verify, and deploy continuously; humans own policy,
risk appetite, and accountability. This repo: actor identity and
separation of duties at fleet scale, hash-anchored audit trails,
protected-path policy as code, spec-first interoperability so any
harness can produce packets this gate can verify.

## Invariants at every horizon

Author/judge separation. Evidence over summaries. Missing evidence
never passes. Bounded loops. Recorded human decisions. Deterministic
gate with no model API. Honest claims — canonical status is conferred
by adopters, never declared.

## Proposed milestones

These are design goals. They require implementation and independent review
before they can be treated as available capabilities.

| Milestone | Proposed work | Acceptance evidence |
| --- | --- | --- |
| Reliable verdicts | Reject missing or unrecognized reviewer decisions | Regression tests show invalid verdicts cannot produce a pass |
| Interoperability | Publish conformance fixtures for external agent adapters | Independent adapters produce equivalent decisions on the same fixtures |
| Review visibility | Explore a read-only view of packet history and evidence links | A reviewer can trace each decision to its evidence and actor |
| Fleet accountability | Evaluate identity attestation and externally anchored history | Tampering and identity-spoofing tests document the limits of verification |

## Design constraints

- Keep the decision contract versioned and usable without a model API.
- Treat agent identity and evidence authenticity as separate concerns. A
  hash alone cannot establish who produced evidence.
- Make human approval explicit in any future interface.
- Measure false passes against a reproducible test corpus before expanding
  automation. Publish limitations alongside results.
