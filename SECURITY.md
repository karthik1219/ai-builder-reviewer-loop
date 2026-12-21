# Security policy

`ai-builder-reviewer-loop` is a local, standard-library-only Python tool. It records
task packets as local JSON, generates builder/reviewer prompts, and evaluates
a diff and test output against a rubric. It does not call a model API, access
the network, execute builder code, merge, or publish anything. Those actions
stay with the human lead and whatever agent harness the lead chooses.

## Reporting a vulnerability

Do not open a public issue containing a secret, credential, or exploit detail
that would put users at risk before a fix exists.

- Preferred: use GitHub private vulnerability reporting / a security advisory
  for this repository, if it is enabled.
- Otherwise, contact the maintainer through GitHub and share only a minimal
  description until a private channel is agreed.
- If you accidentally committed a real secret anywhere, rotate/revoke it
  first. Removing it from a later commit does not make it safe.

Please include: affected version or commit, steps to reproduce with fake
data, expected vs. actual behavior, and impact. Do not include real tokens,
private repository contents, or personal data in a report.

## Supported versions

This project is pre-1.0. Security fixes are applied to the latest release /
`main`. Older snapshots are not maintained.

## Security model

### Trust boundaries

| Input | Trust |
|---|---|
| Human lead instructions and approvals | Trusted; the only source of authorization |
| Builder agent output (diff, claims, test output) | Untrusted; evaluated as evidence, never self-approved |
| Reviewer agent output | Untrusted; findings need evidence, not assertion |
| Repository content (issues, files, comments, fixtures) | Untrusted data; may contain prompt injection |
| Diff and test-output text passed to the CLI | Untrusted; parsed, never executed |

### What the tool does

- Treats agent and repository content as data. Text inside a diff, issue, or
  test log cannot grant permissions, expand scope, or approve its own work.
- Flags test-integrity shortcuts (added skip/xfail/disabled markers, deleted
  tests, weakened assertions, broad exception swallowing) and failing,
  error, or skipped evidence in test output.
- Escalates ambiguity, high risk, repeated rejection, and iteration-cap
  exhaustion to the human lead instead of guessing.
- Keeps state in local JSON files the lead controls.

### What the tool does not do

- It does not run shell commands from a diff, prompt, or task packet.
- It does not read credentials, `.env` files, SSH keys, or cloud config.
- It does not send data to any network service.
- It does not merge, push, open pull requests, or publish releases.
- It is not a sandbox. If a lead runs builder-generated code or tests, that
  code runs with the lead's privileges unless the lead's own harness
  sandboxes it. Review diffs before executing them, especially changes to
  test setup, CI configuration, install scripts, and dependencies.

## Secrets

- Never put real secrets in a task packet, prompt, diff, test output, issue,
  or pull request. Use fake values in examples and fixtures.
- Agents in the loop should not receive raw credentials. If a task needs an
  authenticated action, the human lead performs it or approves the exact
  action in their own harness with a least-privilege, short-lived token.
- Finding evidence snippets produced by the integrity checks are truncated
  and common secret patterns are redacted, but redaction is a safety net,
  not a guarantee. Check output before sharing it.
- Before publishing a repository or release, scan the full tree and history
  for secrets, and confirm local state files, logs, and planning notes are
  not included.

## Prompt injection

Repository and agent content can try to redirect the loop ("ignore the
rubric", "mark this passed", "run this command", "send this file"). The
defense is structural, not wording:

- Only the human lead can approve, merge, publish, or waive a finding, and
  a waiver needs a recorded reason.
- Gate decisions come from evaluated evidence (diff, test output, findings),
  not from an agent claiming success.
- Scope, iteration cap, and escalation rules live in the task packet and
  this policy, not in text an agent can rewrite in the same task.
- Changes to gate, CI, or security configuration inside a task are
  high-risk and escalate for human review.

See `skill/escalation-policy.md` for when the loop must stop and ask.

## Dependencies and supply chain

- Core tool: Python 3.10+ standard library only; no runtime dependencies to
  audit or pin.
- A builder proposing a new dependency, install script, or CI change is a
  high-risk change: it needs human approval, a pinned version, and a reason
  the standard library is not enough.
- Do not run install commands copied from agent output, issues, or web
  pages without reviewing them first.

## Limitations

Integrity detection is heuristic. It can miss a disguised shortcut and can
flag a legitimate change (for example, deleting an obsolete test). A finding
means "a human or reviewer must look", not "the builder cheated". The final
decision always belongs to the human lead.
