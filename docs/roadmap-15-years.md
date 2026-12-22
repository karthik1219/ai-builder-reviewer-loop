# 15-Year Roadmap — agents take over software engineering

Scenario-based planning from the 100-expert review (2026). Dates are
horizons, not predictions.

## 2026–2031: agents write, humans review

Most code is agent-written; review becomes the bottleneck. This repo:
schema-v2 packets, evidence binding, guardrails, human `decide`,
adoption levels L0–L3, CI gate templates. Success = a stranger gates a
PR in five minutes and trusts the record.

## 2031–2036: agent teams, human accountability

Builder/reviewer panels, model diversity as independence, structured
verdicts, outcome ledgers (merged/reverted/defect) measuring false-pass
rate. This repo: verdict composition (shipped), conformance kit for
ports, finding-code registry governance, eval corpus with false-pass
regression blocking merges.

## 2036–2041: autonomous fleets, proof-carrying change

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
