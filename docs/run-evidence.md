# Run evidence

`ai-builder-reviewer-loop` prepares evidence for a human lead. It does not publish,
merge, or approve its own work. This page explains the artifacts a run
produces, what each one proves, and what to check before sharing any of them.

## Artifacts

### Task packet (JSON)

The packet is the state of one task: the goal, constraints, selected expert
roles, iteration cap, current state, findings, and the escalation reason when
one applies. It is saved as local JSON through `storage.save_packet`, which
writes atomically (temporary file in the same directory, then rename), so an
interrupted save cannot leave a half-written packet behind. Parent
directories are created as needed.

`storage.load_packet` reads a packet back. It fails with a clear error when
the file is missing or is not valid JSON. A persisted packet file must
contain non-empty string `id` and `task` fields: a missing, blank, or
wrong-type `id` or `task` raises `ValueError`, so an empty or partial file
such as `{}` never loads as a draft packet with substituted defaults. Other
missing fields may default, so packets saved by a slightly older version
still load; fields that are present but invalid still fail validation.

### History inside the packet

Each builder → reviewer iteration is recorded in the packet: the evaluation
decision (`pass`, `revise`, or `escalate`), the findings behind it, and the
iteration count against the cap. This history is what lets the lead see *why*
work was sent back or escalated, instead of only seeing the final state. A
`revise` decision with findings is evidence the loop caught a problem; an
`escalate` decision means a human decision is required and the loop has
stopped.

### Run reports (plain text and HTML)

Reports are a readable rendering of the packet and its history for review or
attachment to a change request. A report is derived from the packet — if the
two disagree, the packet JSON is the source of truth and the report should be
regenerated. Reports should state plainly what was checked, what failed, and
what was not run; a skipped or failed check must never be presented as a
pass.

### Inputs kept as evidence

The diff and test output given to `evaluate` are the inputs the rubric judged.
Keep them with the packet when the decision may need to be audited later, so a
reviewer can confirm the findings match the code and test results that were
actually submitted — for example, that a skipped or weakened test was really
present in the diff.

## Redaction caution

Packets, history, reports, diffs, and test output can contain whatever was put
into them: file paths, environment details, internal hostnames, or secrets
pasted into a goal, constraint, or test log. The tool stores this evidence
locally and does not redact packet or report contents for you. The
secret-redaction applied to integrity-check evidence snippets is separate
and narrow: it covers those snippets only, not the packet, its history, or
any report rendered from them.

Before committing or sharing any artifact:

- Search it for API keys, tokens, passwords, and private URLs, and remove
  anything found. Rotate any credential that was exposed.
- Check test output and diffs for personal data and internal-only details.
- Prefer sharing the report over the raw packet and inputs when the audience
  only needs the decision and findings.
- Keep run artifacts out of version control unless they have been reviewed;
  a sanitized report may be committed by explicit decision, raw packets and
  test output should not be committed by default.

If a secret is found in evidence that was already shared, treat it as
compromised: revoke or rotate it first, then clean the artifact.
