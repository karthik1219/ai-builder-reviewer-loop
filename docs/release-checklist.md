# Release checklist

Use this checklist for every release, including the first `0.1.0` release.
Do not publish, push, tag, or create a GitHub release until the human
approval step at the end is complete.

## Scope and metadata

- [ ] Repository name, visibility, description, and topics are confirmed.
- [ ] `LICENSE` is present and matches the license declared in
      `pyproject.toml`.
- [ ] README and release notes make no invented claims about users,
      downloads, contributors, adoption, or capabilities.
- [ ] No private planning files, local task packets, or generated run
      reports are included in the publishable tree.

## Version and tag consistency

- [ ] The version in `pyproject.toml` is the intended release version
      (`0.1.0` for the first release).
- [ ] Any `__version__` exposed by the package matches `pyproject.toml`.
- [ ] The changelog or release notes, if present, name the same version.
- [ ] The Git tag, when created after approval, is exactly `v` followed by
      that version (for example, `v0.1.0`) and points at the tested commit.
- [ ] No existing tag or published version is reused or moved.

## Tests

- [ ] The full test suite passes offline on Python 3.10 or newer.
- [ ] The expert registry contains exactly 20 experts.
- [ ] The skipped-test regression example returns `revise` before the
      iteration cap and `escalate` at the cap or when risk or ambiguity
      requires a human decision.
- [ ] CLI exit codes are verified: `0` for pass/success, `2` for
      usage/input errors, `3` for revise, and `4` for escalate.
- [ ] CI, if configured, is green on the exact commit being released.

## README command verification

- [ ] Every command shown in `README.md` is run verbatim, in order, from a
      clean checkout or clean virtual environment.
- [ ] Installation instructions work as written; the installed
      `ai-builder-reviewer-loop` console script responds to `--help`.
- [ ] Example output in the README matches the actual output, including
      exit codes where they are shown.
- [ ] Links, file paths, Python version requirements, and the stated
      standard-library-only dependency claim are accurate.

## Secret scan

- [ ] `git status` shows only files intended for publication.
- [ ] The tree and full Git history are scanned for secrets, credentials,
      tokens, private keys, `.env` files, and personal data.
- [ ] Example and fixture files contain only clearly fake placeholder data.
- [ ] Build artifacts are inspected so they contain no secrets, caches,
      local configuration, tests, or planning files.

## Build artifacts

- [ ] Source distribution and wheel are built from the tested commit.
- [ ] Artifact file names and embedded metadata show the intended name
      and version.
- [ ] The wheel installs into a fresh virtual environment with no network
      access and no third-party runtime dependencies.
- [ ] A smoke test of the installed wheel (not the source tree) passes:
      `ai-builder-reviewer-loop --help` and at least one documented command.

## Human publish approval

- [ ] Karthik Janapareddi has reviewed the final tree, version, release
      notes, repository name, and visibility.
- [ ] Karthik Janapareddi has given explicit approval to publish this
      exact commit and version.
- [ ] Only after that approval: create the tag, push, and create the
      GitHub release with the verified artifacts and notes.
- [ ] After publishing, verify the public repository renders correctly
      and the documented install and run commands work from the public
      copy.
