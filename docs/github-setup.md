# GitHub setup (maintainer checklist)

Status: setup steps for the maintainer. Nothing in this document has been
applied automatically, and nothing here publishes the repository. The
maintainer confirms the repository name, visibility, and license, creates the
repository, and applies these settings manually (or approves each step before
it is done on their behalf).

## Proposed repository settings

These are proposals from the build plan, to confirm at creation time:

- **Name:** `ai-builder-reviewer-loop`
- **Visibility:** public (confirm before creating)
- **License:** MIT (confirm before creating; the `LICENSE` file must match)
- **Description:**
  > Builder–reviewer loop with 20 expert roles, test-integrity checks, and human escalation gates.
- **Topics:**
  `ai-agents`, `code-review`, `developer-tools`, `python`, `qa`, `sdet`,
  `test-automation`, `claude-code`, `evaluator-optimizer`
- **Features:** Issues on. Discussions, Wiki, and Projects off unless there
  is a stated need for them.
- **Default branch:** `main`

Do not add download counts, contributor counts, user claims, or adoption
claims to the description or README. State only what the tool does today.

## Before the first push

- [ ] Confirm name, visibility, and license.
- [ ] Run the full test suite locally and record the command and result.
- [ ] Run the README commands exactly as written from a clean checkout.
- [ ] Check the tree for secrets, credentials, tokens, and private planning
      files. None of these belong in the publishable repository.
- [ ] Confirm `LICENSE`, `README.md`, `CONTRIBUTING.md`, and `SECURITY.md`
      are present and consistent with each other.

## Branch protection for `main`

Recommended settings (Settings → Branches → branch protection rule, or a
ruleset targeting `main`):

- [ ] Require a pull request before merging.
- [ ] Require at least 1 approving review from a human maintainer.
- [ ] Dismiss stale approvals when new commits are pushed.
- [ ] Require review from Code Owners, if a `CODEOWNERS` file is added later.
- [ ] Require conversation resolution before merging.
- [ ] Require branches to be up to date before merging.
- [ ] Require status checks to pass (see below).
- [ ] Block force pushes and branch deletion.
- [ ] Do not allow bypassing these rules, except for the maintainer acting
      manually in an emergency.

Automated checks and agent reviews are evidence for the human reviewer. They
do not approve or merge anything on their own.

## Required status checks

The CI workflow lives in `.github/workflows/ci.yml` and runs the full test
suite (`python -m unittest discover -s tests -v`) on Python 3.10, 3.11,
3.12, and 3.13. After the first CI run on GitHub, confirm the exact check
names shown on a pull request, then mark them as required in the branch
protection rule. Based on the current workflow, the expected check names are:

- [ ] `Python 3.10` — required.
- [ ] `Python 3.11` — required.
- [ ] `Python 3.12` — required.
- [ ] `Python 3.13` — required.
- [ ] Any lint, type-check, or secret-scanning job added to the workflow
      later — required, once it exists and has run.

Do not mark a check as required before it has run at least once, or pull
requests will block on a check name that never reports. If a job name in the
workflow changes, update the required-check list in the same change.

## Merge settings

Recommended (Settings → General → Pull Requests):

- [ ] Allow squash merging; use the pull request title as the commit subject.
- [ ] Disable merge commits and rebase merging, to keep `main` history linear.
- [ ] Automatically delete head branches after merge.

## Security settings

Recommended (Settings → Security / Code security):

- [ ] Enable secret scanning and push protection.
- [ ] Enable Dependabot alerts and security updates.
- [ ] Enable private vulnerability reporting, so security issues are not
      filed as public issues. Keep this consistent with `SECURITY.md`.

## Labels

The issue templates apply the `bug` and `enhancement` labels, so confirm
those labels exist (GitHub creates them by default). Suggested additions,
created only if they will actually be used:

- `documentation`, `tests`, `ci`
- `good first issue`, `help wanted` — only on issues that genuinely fit
- `needs-decision` — for issues waiting on a human call
- `blocked` — for work waiting on something else

## Issue templates

This repository ships two issue forms under `.github/ISSUE_TEMPLATE/`:
`bug_report.yml` and `feature_request.yml`. After the first push, open the
"New issue" page once and confirm both forms render and submit correctly.
Blank issues are left enabled unless the maintainer decides to disable them
with a template `config.yml`.

## After the first push

- [ ] Clone the repository fresh from GitHub and run the README commands
      exactly as written.
- [ ] Confirm CI runs on `main` and on a test pull request, and that the
      required checks match the real check names.
- [ ] Confirm the description, topics, and license shown on GitHub match
      what was approved.
- [ ] Open seed issues only for real, scoped work. No duplicate issues, and
      no issues opened just to make the repository look active.

## Releases

Releases are a separate, manual maintainer decision. Before tagging any
release, confirm the package version, changelog entry, and release notes
agree with each other, and that the install instructions work from a clean
clone. Nothing in this setup publishes a release automatically.
