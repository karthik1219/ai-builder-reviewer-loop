# Contributing

Thanks for your interest in `ai-builder-reviewer-loop`. This project is a
standard-library-only Python 3.10+ CLI and skill package for running a
builder → reviewer-panel → fix loop with evidence-based gates. It prepares
evidence for a human lead; it does not publish, merge, or approve its own work.

Please read this guide before opening an issue or pull request.

## Before you start

- Search existing issues and pull requests to avoid duplicates.
- For a bug, use the bug report template and include steps to reproduce.
- For a new feature or behavior change, open a feature request first so the
  scope can be agreed before code is written.
- For security issues, do not open a public issue. Follow `SECURITY.md`
  instead.
- Do not include secrets, credentials, tokens, or private data in issues,
  pull requests, test fixtures, or commit messages.

## Development setup

- Python 3.10 or newer.
- No third-party runtime dependencies are required for the core tool.
- Follow the install and run commands in `README.md`. If a README command
  does not work as written, that is a bug — please report it with the exact
  command and output.
- Run the full test suite with:

  ```sh
  python -m unittest discover -s tests -v
  ```

## Making a change

1. Create a branch from `main`:
   - `fix/<issue>-<short-slug>` for bug fixes
   - `feat/<issue>-<short-slug>` for features
   - `docs/<short-slug>` for documentation only
   - `test/<short-slug>` for test-only changes
   - `chore/<short-slug>` for maintenance
2. Keep the change scoped to one issue. Unrelated changes belong in a
   separate pull request.
3. Add or update tests for any behavior change. A change without test
   evidence will be sent back for revision.
4. Update documentation when behavior, commands, or output change.
5. Use clear commit messages. Conventional Commit prefixes are preferred
   (`fix:`, `feat:`, `test:`, `docs:`, `chore:`, `ci:`) with a short,
   imperative subject line.

## Test integrity rules

This project exists to catch shortcuts, so its own contributions are held to
that standard:

- Do not skip, disable, xfail, or delete a failing test to make a run pass.
  Fix the code, or explain in the pull request why the test itself is wrong
  and get that agreed in review.
- Do not weaken assertions (for example, replacing an exact check with a
  truthiness check) without a stated reason.
- Do not swallow exceptions broadly to hide failures.
- If a test is flaky, say so in the pull request with evidence. Do not hide
  it.

## Pull requests

Open a draft pull request while work is in progress. Mark it ready for
review only when:

- The full test suite passes locally, offline.
- The pull request template is filled in, including the exact test command
  you ran and its result.
- Documentation is updated, or the template explains why no update is needed.

Every pull request needs:

- A linked issue (`Closes #<number>`), or a clear explanation of why there
  is none.
- A plain summary of what changed and why.
- Test evidence: the command run and the outcome. "Tests pass" without the
  command is not evidence.
- Review from a human maintainer before merge. Automated checks and agent
  reviews support that decision; they do not replace it.

Maintainers squash-merge approved pull requests and delete the branch after
merge. Please do not force-push to a branch once review has started unless a
reviewer asks you to; add new commits so the review history stays readable.

## Review expectations

- Reviewers check the diff, the test evidence, and whether the change matches
  the linked issue.
- A reviewer may request changes (`revise`), approve, or escalate a decision
  to the maintainer when the change is ambiguous or high risk.
- Address review comments with a fix or a clear reply. Do not resolve a
  comment thread you have not addressed.

## Honest status

Do not add claims about users, downloads, contributors, adoption, benchmarks,
or production use unless they are verifiable and a maintainer agrees to
publish them. Describe what the tool does today, not what it might do later.

## License

By contributing, you agree that your contribution is licensed under the
license in the repository's `LICENSE` file.
