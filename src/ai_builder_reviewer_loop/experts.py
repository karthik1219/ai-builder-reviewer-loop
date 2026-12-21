"""Registry of the 20 expert roles used by the builder/reviewer loop.

The registry is plain data plus three lookup helpers. It does not call a
model, touch the network, or approve any work: selection only says which
expert should build and which different experts should review.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Expert:
    """One expert role.

    Attributes:
        id: Stable kebab-case identifier. Never reuse an id for a new role.
        name: Human-readable role name.
        focus: One sentence describing what this expert owns.
        reviewer_for: Task types this expert is suited to review. A builder
            is never selected as a reviewer of its own work.
    """

    id: str
    name: str
    focus: str
    reviewer_for: tuple[str, ...] = ()


EXPERTS: tuple[Expert, ...] = (
    Expert(
        id="product-architecture",
        name="Product and Architecture",
        focus="Product scope, system design, and module boundaries.",
        reviewer_for=("architecture", "documentation", "feature"),
    ),
    Expert(
        id="python-core-engine",
        name="Python Core Engine",
        focus="Core Python package design and implementation quality.",
        reviewer_for=("architecture", "coding", "data", "performance"),
    ),
    Expert(
        id="cli-ux",
        name="CLI UX",
        focus="Command-line interface, help text, and exit-code behaviour.",
        reviewer_for=("cli", "dashboard", "documentation"),
    ),
    Expert(
        id="agent-registry-prompts",
        name="Agent Registry and Prompts",
        focus="Expert registry, role definitions, and prompt contracts.",
        reviewer_for=("prompts", "orchestration", "coding"),
    ),
    Expert(
        id="orchestration-scheduling",
        name="Orchestration and Scheduling",
        focus="Task sequencing, iteration caps, and loop state transitions.",
        reviewer_for=("orchestration", "reliability", "coding"),
    ),
    Expert(
        id="coding-workflow",
        name="Coding Workflow",
        focus="General feature and bug-fix implementation workflow.",
        reviewer_for=("coding", "prompts", "testing"),
    ),
    Expert(
        id="code-review-workflow",
        name="Code Review Workflow",
        focus="Correctness and readability review against a stated rubric.",
        reviewer_for=("coding", "testing", "security", "review"),
    ),
    Expert(
        id="testing-qa",
        name="Testing and QA",
        focus="Test strategy, coverage of changed behaviour, and test integrity.",
        reviewer_for=("coding", "cli", "reliability", "performance", "review"),
    ),
    Expert(
        id="security-secrets",
        name="Security and Secrets",
        focus="Secret handling, unsafe input, and least-privilege defaults.",
        reviewer_for=("security", "ci-cd", "git-github", "packaging", "data"),
    ),
    Expert(
        id="git-github-integration",
        name="Git and GitHub Integration",
        focus="Repository hygiene, issue and pull-request templates, and handoff.",
        reviewer_for=("git-github", "ci-cd", "packaging"),
    ),
    Expert(
        id="ci-cd",
        name="CI/CD",
        focus="Continuous integration checks and build automation.",
        reviewer_for=("ci-cd", "git-github", "packaging", "testing"),
    ),
    Expert(
        id="readme-documentation",
        name="README and Documentation",
        focus="Accurate, plain documentation with commands that actually run.",
        reviewer_for=("documentation", "presentation", "packaging"),
    ),
    Expert(
        id="presentation-demo-assets",
        name="Presentation and Demo Assets",
        focus="Demo walkthroughs and diagrams that match the real behaviour.",
        reviewer_for=("presentation", "documentation", "dashboard"),
    ),
    Expert(
        id="data-models-storage",
        name="Data Models and Storage",
        focus="Data models, persisted state, and storage schema safety.",
        reviewer_for=("data", "orchestration", "reliability"),
    ),
    Expert(
        id="observability-logging",
        name="Observability and Logging",
        focus="Run evidence, logging, and reports that show what happened.",
        reviewer_for=("observability", "reliability", "security"),
    ),
    Expert(
        id="reliability-error-handling",
        name="Reliability and Error Handling",
        focus="Failure paths, retries, and recovery from bad input or state.",
        reviewer_for=("reliability", "orchestration", "data", "ci-cd"),
    ),
    Expert(
        id="performance",
        name="Performance",
        focus="Runtime and scale limits, with measurements instead of guesses.",
        reviewer_for=("performance", "coding", "data"),
    ),
    Expert(
        id="dashboard-ux-accessibility",
        name="Dashboard UX and Accessibility",
        focus="Readable, accessible reports and user-facing output.",
        reviewer_for=("dashboard", "cli", "presentation", "documentation"),
    ),
    Expert(
        id="packaging-release",
        name="Packaging and Release",
        focus="Package metadata, versioning, and the release checklist.",
        reviewer_for=("packaging", "ci-cd", "documentation"),
    ),
    Expert(
        id="final-adversarial-reviewer",
        name="Final Adversarial Reviewer",
        focus="Independent final check that tries to break the claimed result.",
        reviewer_for=("coding", "review", "security", "testing", "release"),
    ),
)

_BY_ID: dict[str, Expert] = {expert.id: expert for expert in EXPERTS}

# Task type -> (builder id, reviewer ids). Reviewers are always different
# experts from the builder, and code-producing tasks always get a QA review.
_SELECTIONS: dict[str, tuple[str, tuple[str, ...]]] = {
    "architecture": (
        "product-architecture",
        ("python-core-engine", "final-adversarial-reviewer"),
    ),
    "product": (
        "product-architecture",
        ("readme-documentation", "final-adversarial-reviewer"),
    ),
    "planning": (
        "product-architecture",
        ("orchestration-scheduling", "final-adversarial-reviewer"),
    ),
    "python": (
        "python-core-engine",
        ("code-review-workflow", "testing-qa"),
    ),
    "core": (
        "python-core-engine",
        ("code-review-workflow", "testing-qa"),
    ),
    "engine": (
        "python-core-engine",
        ("code-review-workflow", "testing-qa"),
    ),
    "cli": ("cli-ux", ("testing-qa", "dashboard-ux-accessibility")),
    "prompts": (
        "agent-registry-prompts",
        ("coding-workflow", "code-review-workflow"),
    ),
    "registry": (
        "agent-registry-prompts",
        ("coding-workflow", "testing-qa"),
    ),
    "agents": (
        "agent-registry-prompts",
        ("orchestration-scheduling", "code-review-workflow"),
    ),
    "skill": (
        "agent-registry-prompts",
        ("readme-documentation", "final-adversarial-reviewer"),
    ),
    "orchestration": (
        "orchestration-scheduling",
        ("reliability-error-handling", "testing-qa"),
    ),
    "scheduling": (
        "orchestration-scheduling",
        ("reliability-error-handling", "testing-qa"),
    ),
    "loop": (
        "orchestration-scheduling",
        ("reliability-error-handling", "testing-qa"),
    ),
    "coding": (
        "coding-workflow",
        ("code-review-workflow", "testing-qa"),
    ),
    "feature": (
        "coding-workflow",
        ("code-review-workflow", "testing-qa"),
    ),
    "bugfix": (
        "coding-workflow",
        ("code-review-workflow", "testing-qa"),
    ),
    "implementation": (
        "coding-workflow",
        ("code-review-workflow", "testing-qa"),
    ),
    "review": (
        "code-review-workflow",
        ("testing-qa", "final-adversarial-reviewer"),
    ),
    "code-review": (
        "code-review-workflow",
        ("testing-qa", "final-adversarial-reviewer"),
    ),
    "testing": (
        "testing-qa",
        ("code-review-workflow", "final-adversarial-reviewer"),
    ),
    "qa": (
        "testing-qa",
        ("code-review-workflow", "final-adversarial-reviewer"),
    ),
    "test": (
        "testing-qa",
        ("code-review-workflow", "final-adversarial-reviewer"),
    ),
    "security": (
        "security-secrets",
        ("code-review-workflow", "final-adversarial-reviewer"),
    ),
    "secrets": (
        "security-secrets",
        ("code-review-workflow", "final-adversarial-reviewer"),
    ),
    "git": ("git-github-integration", ("ci-cd", "security-secrets")),
    "github": ("git-github-integration", ("ci-cd", "security-secrets")),
    "git-github": ("git-github-integration", ("ci-cd", "security-secrets")),
    "ci": ("ci-cd", ("security-secrets", "reliability-error-handling")),
    "cd": ("ci-cd", ("security-secrets", "reliability-error-handling")),
    "ci-cd": ("ci-cd", ("security-secrets", "reliability-error-handling")),
    "pipeline": ("ci-cd", ("security-secrets", "reliability-error-handling")),
    "readme": (
        "readme-documentation",
        ("product-architecture", "dashboard-ux-accessibility"),
    ),
    "documentation": (
        "readme-documentation",
        ("product-architecture", "dashboard-ux-accessibility"),
    ),
    "docs": (
        "readme-documentation",
        ("product-architecture", "dashboard-ux-accessibility"),
    ),
    "presentation": (
        "presentation-demo-assets",
        ("readme-documentation", "dashboard-ux-accessibility"),
    ),
    "demo": (
        "presentation-demo-assets",
        ("readme-documentation", "dashboard-ux-accessibility"),
    ),
    "assets": (
        "presentation-demo-assets",
        ("readme-documentation", "dashboard-ux-accessibility"),
    ),
    "data": (
        "data-models-storage",
        ("python-core-engine", "reliability-error-handling"),
    ),
    "models": (
        "data-models-storage",
        ("python-core-engine", "testing-qa"),
    ),
    "storage": (
        "data-models-storage",
        ("reliability-error-handling", "security-secrets"),
    ),
    "database": (
        "data-models-storage",
        ("reliability-error-handling", "security-secrets"),
    ),
    "observability": (
        "observability-logging",
        ("reliability-error-handling", "security-secrets"),
    ),
    "logging": (
        "observability-logging",
        ("reliability-error-handling", "security-secrets"),
    ),
    "reliability": (
        "reliability-error-handling",
        ("testing-qa", "observability-logging"),
    ),
    "error-handling": (
        "reliability-error-handling",
        ("testing-qa", "observability-logging"),
    ),
    "performance": ("performance", ("python-core-engine", "testing-qa")),
    "dashboard": (
        "dashboard-ux-accessibility",
        ("cli-ux", "testing-qa"),
    ),
    "ux": ("dashboard-ux-accessibility", ("cli-ux", "testing-qa")),
    "accessibility": (
        "dashboard-ux-accessibility",
        ("presentation-demo-assets", "testing-qa"),
    ),
    "a11y": (
        "dashboard-ux-accessibility",
        ("presentation-demo-assets", "testing-qa"),
    ),
    "report": (
        "dashboard-ux-accessibility",
        ("observability-logging", "testing-qa"),
    ),
    "packaging": ("packaging-release", ("ci-cd", "security-secrets")),
    "release": (
        "packaging-release",
        ("ci-cd", "readme-documentation", "final-adversarial-reviewer"),
    ),
    "adversarial": (
        "final-adversarial-reviewer",
        ("testing-qa", "security-secrets"),
    ),
    "final-review": (
        "final-adversarial-reviewer",
        ("testing-qa", "security-secrets"),
    ),
    "audit": (
        "final-adversarial-reviewer",
        ("testing-qa", "security-secrets"),
    ),
}

# Unknown or empty task types fall back to a general coding builder with an
# independent review panel, rather than failing or self-approving.
_FALLBACK: tuple[str, tuple[str, ...]] = (
    "coding-workflow",
    ("code-review-workflow", "testing-qa", "final-adversarial-reviewer"),
)


def list_experts() -> tuple[Expert, ...]:
    """Return all registered experts, in registry order."""
    return EXPERTS


def get_expert(id: str) -> Expert:
    """Return the expert with this id.

    Raises:
        KeyError: If no expert is registered under ``id``.
    """
    try:
        return _BY_ID[id]
    except KeyError:
        raise KeyError(f"unknown expert id: {id!r}") from None


def _normalize(task_type: str | None) -> str:
    if not task_type:
        return ""
    return task_type.strip().lower().replace("_", "-").replace(" ", "-")


def select_experts(task_type: str) -> tuple[Expert, tuple[Expert, ...]]:
    """Select a builder and a reviewer panel for a task type.

    Matching is case-insensitive and treats underscores and spaces as
    hyphens. An exact expert id selects that expert as the builder. Unknown
    or empty task types use the general coding fallback. Reviewers never
    include the builder.

    Returns:
        A ``(builder, reviewers)`` pair, where ``reviewers`` is a tuple of
        one or more experts different from the builder.
    """
    key = _normalize(task_type)

    if key in _SELECTIONS:
        builder_id, reviewer_ids = _SELECTIONS[key]
    elif key in _BY_ID:
        builder_id = key
        reviewer_ids = tuple(
            reviewer_id
            for reviewer_id in _FALLBACK[1]
            if reviewer_id != builder_id
        ) or ("testing-qa",)
    else:
        builder_id, reviewer_ids = _FALLBACK

    builder = _BY_ID[builder_id]
    reviewers = tuple(
        _BY_ID[reviewer_id]
        for reviewer_id in dict.fromkeys(reviewer_ids)
        if reviewer_id != builder_id
    )
    return builder, reviewers


__all__ = ["Expert", "EXPERTS", "list_experts", "get_expert", "select_experts"]
