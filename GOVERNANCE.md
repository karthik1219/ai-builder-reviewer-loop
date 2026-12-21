# Governance

This repository aims to be the canonical reference for the
builder–reviewer approach. Canonical status is conferred by adopters,
not declared here.

- **Spec first.** `SPEC.md` and `schemas/` are the contract; the Python
  package is the reference implementation.
- **Dogfooding.** Changes to gate files (rubric, guardrails, integrity,
  skill, CI) are protected-path changes: they escalate to a human
  decision, exactly as the gate requires of adopters.
- **Compatibility.** Schema changes are additive within a major
  version; unknown fields round-trip losslessly; finding codes are
  never renamed.
- **Honest claims.** No invented adoption, download, or contributor
  metrics. Limitations are stated where the claim is made.
- **Decisions.** Maintainer decisions on escalations are recorded with
  the `decide` command on the relevant packet.
