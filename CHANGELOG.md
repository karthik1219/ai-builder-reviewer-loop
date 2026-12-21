# Changelog

## 0.2.0 — Master-repo upgrade (100-expert review)

- Schema-v2 task packet: provenance, actors, scope/protected paths,
  accountable human, recorded human decisions, timestamps, lossless
  unknown-field preservation.
- Evidence binding: SHA-256 of diff/test output per evaluation,
  hash-chained history, `verify` and `validate` commands.
- Guardrails: protected-path, secret, and out-of-scope detection;
  self-review escalation; risk derived from the diff.
- Positive pass evidence required; deselected tests cannot pass.
- Closed revise loop (findings reach the next builder prompt);
  repeated-finding no-progress escalation.
- Human `decide` command (approve/reject/waive/resume);
  packet-authoritative iteration limits.
- Structured reviewer verdicts (`--reviewer-verdict`), most-severe-wins.
- `init` flags: `--constraint`, `--criterion`, `--scope`,
  `--protected`, `--accountable-human`, `--builder-actor`,
  `--reviewer-actor`. `--version` added.
- SPEC.md, JSON Schemas, Start Here adoption levels, master guide,
  15-year roadmap, 100-expert review summary, templates, GOVERNANCE.md.

## 0.1.0 — Initial release

- Builder–reviewer loop CLI with 20 expert roles, task packets,
  builder/reviewer prompts, deterministic test-integrity rubric,
  `demo` command, skill package, examples, CI on Python 3.10–3.13.
