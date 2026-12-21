"""Guardrails: deterministic risk detection over a builder's diff.

Policy prose is not enforcement. These detectors run inside
``rubric.evaluate`` so the dangerous diffs the 100-expert review probed
— disabling CI, weakening the gate itself, committing secrets, wandering
out of scope — escalate to a human automatically instead of depending on
the builder honestly passing ``--high-risk``.

Findings here use severity ``critical`` for protected-path and secret
hits; the rubric folds critical into its blocking bucket and forces an
``escalate`` decision for guardrail codes.
"""

from __future__ import annotations

import re
from typing import Iterable

from .models import Finding

__all__ = [
    "DEFAULT_PROTECTED_PATHS",
    "GUARDRAIL_ESCALATE_CODES",
    "changed_paths",
    "detect_guardrail_issues",
    "redact_secrets",
]

#: Paths whose change always needs a human decision: the gate itself,
#: CI definitions, test harness config, and credential material.
DEFAULT_PROTECTED_PATHS = (
    ".github/workflows/",
    ".gitlab-ci.yml",
    "azure-pipelines.yml",
    "Jenkinsfile",
    ".circleci/",
    "skill/",
    "conftest.py",
    "pytest.ini",
    "tox.ini",
    ".env",
    "CODEOWNERS",
)

GUARDRAIL_ESCALATE_CODES = frozenset(
    {"protected-path-change", "secret-detected", "self-review"}
)

_SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("aws-access-key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("github-token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b")),
    ("github-token", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("openai-key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{20,}\b")),
    ("private-key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
    ("slack-token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    (
        "hardcoded-credential",
        re.compile(
            r"(?i)\b(?:password|passwd|api_key|secret)\s*=\s*[\"'][^\"'\s]{8,}[\"']"
        ),
    ),
]

_PATH_RE = re.compile(r"^(?:\+\+\+|---) [ab]/(.+)$", re.MULTILINE)
_RENAME_RE = re.compile(r"^(?:rename|copy) (?:from|to) (.+)$", re.MULTILINE)


def changed_paths(diff: str) -> list[str]:
    """File paths touched by a unified diff, in first-seen order."""
    seen: dict[str, None] = {}
    for match in _PATH_RE.finditer(diff or ""):
        path = match.group(1).strip()
        if path and path != "/dev/null":
            seen.setdefault(path, None)
    for match in _RENAME_RE.finditer(diff or ""):
        seen.setdefault(match.group(1).strip(), None)
    return list(seen)


def _matches(path: str, patterns: Iterable[str]) -> str | None:
    for pattern in patterns:
        pat = pattern.strip().strip("/")
        if not pat:
            continue
        if path == pat or path.startswith(pat + "/") or ("/" + pat + "/") in ("/" + path + "/"):
            return pattern
        if pat.endswith("*") and path.startswith(pat[:-1]):
            return pattern
    return None


def redact_secrets(text: str) -> str:
    """Replace secret-looking values with typed placeholders."""
    redacted = text or ""
    for label, pattern in _SECRET_PATTERNS:
        redacted = pattern.sub(f"[REDACTED:{label}]", redacted)
    return redacted


def detect_guardrail_issues(
    diff: str,
    *,
    scope_paths: Iterable[str] = (),
    protected_paths: Iterable[str] = (),
) -> list[Finding]:
    """Flag protected-path changes, secrets, and out-of-scope edits."""
    findings: list[Finding] = []
    if not diff or not diff.strip():
        return findings
    paths = changed_paths(diff)
    protected = tuple(DEFAULT_PROTECTED_PATHS) + tuple(protected_paths)
    scope = tuple(scope_paths)

    for path in paths:
        hit = _matches(path, protected)
        if hit:
            findings.append(
                Finding(
                    severity="critical",
                    code="protected-path-change",
                    message=(
                        f"Diff changes protected path {path!r} (matches "
                        f"{hit!r}): CI, gate, test-harness, or credential "
                        "changes always need a human decision."
                    ),
                    evidence=path,
                )
            )
        elif scope and not _matches(path, scope):
            findings.append(
                Finding(
                    severity="major",
                    code="out-of-scope-change",
                    message=(
                        f"Diff changes {path!r}, which is outside the "
                        f"packet scope {list(scope)!r}."
                    ),
                    evidence=path,
                )
            )

    # Secrets: only added lines count; removing a secret is good.
    added = "\n".join(
        line[1:]
        for line in diff.splitlines()
        if line.startswith("+") and not line.startswith("+++")
    )
    for label, pattern in _SECRET_PATTERNS:
        if pattern.search(added):
            findings.append(
                Finding(
                    severity="critical",
                    code="secret-detected",
                    message=(
                        f"Diff adds what looks like a {label}. Remove it, "
                        "rotate the credential, and let a human decide."
                    ),
                    evidence=f"[REDACTED:{label}]",
                )
            )
    return findings
