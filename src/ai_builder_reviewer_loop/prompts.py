"""Builder and reviewer prompt generation.

The prompts produced here are the contract for the evaluator-optimizer loop:

* the builder implements one scoped task and returns evidence, and
* a separate, independent reviewer judges that evidence and returns exactly
  one decision: ``pass``, ``revise``, or ``escalate``.

``packet`` may be a ``TaskPacket`` dataclass (see ``models.py``) or a plain
``dict`` with the same field names, so prompts can be generated from a packet
loaded from JSON without constructing model objects first. Unknown or missing
optional fields degrade to explicit "not specified" text rather than raising,
because a prompt that silently drops scope or criteria is worse than one that
says they are missing.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

__all__ = ["builder_prompt", "reviewer_prompt"]


# --------------------------------------------------------------------------
# Packet access helpers
# --------------------------------------------------------------------------

# Field aliases, in priority order. The first name is the canonical one from
# the build plan; the rest tolerate packets written by other tools.
_ALIASES: dict[str, tuple[str, ...]] = {
    "title": ("title", "name"),
    "goal": ("goal", "description", "task", "objective"),
    "constraints": ("constraints", "constraint"),
    "acceptance_criteria": (
        "acceptance_criteria",
        "criteria",
        "acceptance",
    ),
    "scope": ("scope", "scope_paths", "allowed_paths", "files_owned"),
    "out_of_scope": ("out_of_scope", "non_goals", "exclusions"),
    "experts": ("selected_experts", "experts", "expert_ids", "roles"),
    "task_type": ("task_type", "type", "kind"),
    "iteration": ("iteration", "current_iteration", "attempt"),
    "max_iterations": ("max_iterations", "iteration_cap", "max_attempts"),
    "state": ("state", "status"),
    "findings": ("findings", "review_findings", "critique"),
    "escalation_reason": ("escalation_reason",),
}


def _get(packet: Any, field: str, default: Any = None) -> Any:
    """Read ``field`` (or an alias) from a dataclass-like object or a dict."""
    for name in _ALIASES.get(field, (field,)):
        if isinstance(packet, Mapping):
            if name in packet and packet[name] not in (None, "", [], ()):
                return packet[name]
        elif hasattr(packet, name):
            value = getattr(packet, name)
            if value not in (None, "", [], ()):
                return value
    return default


def _as_list(value: Any) -> list[str]:
    """Normalise a scalar/iterable packet field to a list of strings."""
    if value is None:
        return []
    if isinstance(value, str):
        # A single string may be one item or a newline-separated list.
        return [line.strip() for line in value.splitlines() if line.strip()]
    if isinstance(value, Iterable):
        return [_describe(item) for item in value if _describe(item)]
    return [_describe(value)]


def _describe(item: Any) -> str:
    """Render one list item (string, expert, finding, ...) as plain text."""
    if item is None:
        return ""
    if isinstance(item, str):
        return item.strip()
    if isinstance(item, Mapping):
        # Expert dicts and finding dicts both occur in persisted packets.
        label = item.get("name") or item.get("title") or item.get("id") or ""
        detail = (
            item.get("message")
            or item.get("description")
            or item.get("role")
            or item.get("focus")
            or ""
        )
        severity = item.get("severity")
        prefix = f"[{severity}] " if severity else ""
        if label and detail and str(detail) not in str(label):
            return f"{prefix}{label}: {detail}".strip()
        return f"{prefix}{label or detail}".strip()
    # Dataclass-like objects: Expert, Finding, ...
    label = getattr(item, "name", None) or getattr(item, "title", None)
    ident = getattr(item, "id", None)
    detail = (
        getattr(item, "message", None)
        or getattr(item, "description", None)
        or getattr(item, "role", None)
        or getattr(item, "focus", None)
    )
    severity = getattr(item, "severity", None)
    prefix = f"[{severity}] " if severity else ""
    head = label or ident
    if head and detail and str(detail) not in str(head):
        return f"{prefix}{head}: {detail}".strip()
    if head or detail:
        return f"{prefix}{head or detail}".strip()
    return str(item).strip()


def _bullets(items: list[str], empty: str) -> str:
    if not items:
        return f"- {empty}"
    return "\n".join(f"- {item}" for item in items)


def _fenced(text: str, language: str = "") -> str:
    """Wrap ``text`` in a code fence longer than any fence inside it."""
    longest = 0
    run = 0
    for char in text:
        run = run + 1 if char == "`" else 0
        longest = max(longest, run)
    fence = "`" * max(3, longest + 1)
    return f"{fence}{language}\n{text.rstrip()}\n{fence}"


def _header(packet: Any) -> list[str]:
    title = _get(packet, "title")
    goal = _get(packet, "goal")
    lines: list[str] = []
    if title:
        lines += [f"Task: {title}", ""]
    lines += ["## Goal", "", str(goal) if goal else "(no goal recorded in the packet)", ""]
    task_type = _get(packet, "task_type")
    if task_type:
        lines += [f"Task type: {task_type}", ""]
    return lines


def _scope_block(packet: Any) -> list[str]:
    scope = _as_list(_get(packet, "scope"))
    out_of_scope = _as_list(_get(packet, "out_of_scope"))
    constraints = _as_list(_get(packet, "constraints"))
    lines = [
        "## Scope",
        "",
        "In scope:",
        _bullets(scope, "only what the goal above requires; nothing else"),
        "",
        "Out of scope (do not change, even if it looks like an improvement):",
        _bullets(
            out_of_scope,
            "unrelated files, drive-by refactors, and formatting-only changes",
        ),
        "",
        "Constraints:",
        _bullets(constraints, "none recorded in the packet"),
        "",
    ]
    return lines


def _criteria_block(packet: Any) -> list[str]:
    criteria = _as_list(_get(packet, "acceptance_criteria"))
    lines = ["## Acceptance criteria", ""]
    if criteria:
        lines.append(_bullets(criteria, ""))
    else:
        lines += [
            "- (none recorded in the packet) Before changing code, state the",
            "  testable criteria you will be judged against. Work with no stated",
            "  criteria cannot pass review.",
        ]
    lines.append("")
    return lines


def _iteration_block(packet: Any) -> list[str]:
    iteration = _get(packet, "iteration", 1)
    max_iterations = _get(packet, "max_iterations", 3)
    experts = _as_list(_get(packet, "experts"))
    lines = [f"Iteration: {iteration} of {max_iterations} (cap).", ""]
    if experts:
        lines += [
            "Selected expert roles for this task (context only; they are not",
            "approval of the work):",
            _bullets(experts, ""),
            "",
        ]
    return lines


_NO_SHORTCUTS = """\
## Rules: no shortcuts

- Do not make a failing check disappear instead of fixing its cause. In
  particular, do not add skip, xfail, or disabled markers to tests; do not
  delete, rename away, or comment out tests; do not weaken assertions (for
  example, replacing an exact expected value with a looser one); and do not
  swallow exceptions with broad handlers to hide a failure.
- If a test is genuinely wrong, say so explicitly, show the evidence, and let
  the reviewer or the human lead decide. Changing a test to match broken
  behaviour is a finding, not a fix.
- Do not mock, stub, or patch away the behaviour under test to get a green run.
- Do not claim a test, build, or check passed unless you ran it and can show
  the command and its output. If you could not run it, say that plainly.
- Stay inside the scope above. If the goal cannot be met inside the scope,
  stop and report the blocker instead of expanding the change silently.
- Do not publish, merge, deploy, or approve your own work. A separate reviewer
  judges this work, and the human lead makes release decisions.
"""

_BUILDER_EVIDENCE = """\
## Evidence required

Return all of the following. Missing evidence is treated as work not done.

1. Summary: what changed and why, mapped to each acceptance criterion.
2. Files changed: the full list, so scope can be checked against the packet.
3. Tests: tests added or changed, the exact commands you ran, and their
   results, including failures. Quote real output; do not paraphrase a pass.
4. Known limitations, risks, and follow-ups, stated plainly.
5. Anything you were unsure about or decided without being asked.
"""

_BUILDER_OUTPUT = """\
## Output format

Respond in exactly this structure:

```
Summary:
- <what changed, mapped to acceptance criteria>

Files changed:
- <path>

Tests:
- Command: <exact command>
  Result: <pass/fail counts and exit status, quoted from real output>

Limitations and open questions:
- <or "none">

Blockers:
- <or "none">
```
"""


def _latest_history_findings(packet: Any) -> list[str]:
    """Findings from the most recent recorded evaluation.

    This closes the revise loop: recorded reviewer findings must reach
    the next builder prompt. (The 100-expert review found they did not.)
    """
    history = packet.get("history") if isinstance(packet, Mapping) else getattr(packet, "history", None)
    if not isinstance(history, (list, tuple)) or not history:
        return []
    latest = history[-1]
    raw = latest.get("findings") if isinstance(latest, Mapping) else getattr(latest, "findings", None)
    lines: list[str] = []
    for item in raw or []:
        if isinstance(item, Mapping):
            code = item.get("code", "finding")
            message = item.get("message", "")
            evidence = item.get("evidence", "")
            text = f"[{code}] {message}".strip()
            if evidence:
                text += f" (evidence: {evidence})"
            lines.append(text)
        elif hasattr(item, "code"):
            lines.append(f"[{item.code}] {item.message}")
        elif str(item).strip():
            lines.append(str(item))
    return lines


def builder_prompt(packet: Any) -> str:
    """Return the prompt for the builder agent working on ``packet``.

    The builder implements one scoped task, fixes causes rather than hiding
    failures, and returns evidence a separate reviewer can check.
    """
    lines: list[str] = [
        "# Builder task",
        "",
        "You are the builder for this task. Implement the goal below, inside",
        "the stated scope, and return evidence. A separate reviewer who did",
        "not write this code will judge the result; write for that reviewer.",
        "",
    ]
    lines += _header(packet)
    lines += _scope_block(packet)
    lines += _criteria_block(packet)
    lines += _iteration_block(packet)

    findings = _as_list(_get(packet, "findings")) or _latest_history_findings(packet)
    if findings:
        lines += [
            "## Reviewer findings to address",
            "",
            "A previous iteration was sent back. Address every finding below;",
            "for any finding you dispute, give evidence instead of ignoring it.",
            "",
            _bullets(findings, ""),
            "",
        ]

    lines += [_NO_SHORTCUTS, "", _BUILDER_EVIDENCE, "", _BUILDER_OUTPUT]
    return "\n".join(lines).rstrip() + "\n"


# --------------------------------------------------------------------------
# Reviewer
# --------------------------------------------------------------------------

_REVIEWER_CHECKLIST = """\
## Review checklist

Check each item against the evidence, not against the builder's claims:

1. Acceptance criteria: each criterion is met, and the diff/tests show it.
2. Scope: only in-scope files and behaviour changed; no drive-by changes.
3. Test integrity: no added skip, xfail, or disabled markers; no deleted,
   renamed-away, or commented-out tests; no weakened assertions; no broad
   exception swallowing hiding a failure; no mocking away the behaviour under
   test. A green run achieved by any of these is a failure, not a pass.
4. Evidence: the commands and output shown actually support the claims made,
   including pass/fail counts. Missing or paraphrased evidence does not pass.
5. Correctness and risk: error handling, input validation at boundaries, and
   no secrets or credentials in the diff. Flag anything touching auth, data
   deletion, migrations, dependencies, or public APIs as high risk.
6. Honesty: limitations and uncertainty are stated, not hidden.
"""

_REVIEWER_DECISIONS = """\
## Decision rules

Return exactly one decision:

- `pass` — every acceptance criterion is met, the evidence supports the
  claims, test integrity is intact, and no high-risk change needs a human.
  Do not pass work you could not verify from the evidence provided.
- `revise` — the work is fixable by the builder: a criterion is unmet, scope
  was exceeded, evidence is missing or does not match the claims, or a
  test-integrity shortcut was taken. List each required change specifically
  enough that the builder can act on it without guessing.
- `escalate` — a human lead must decide: the goal or criteria are ambiguous,
  the change is high risk, findings repeat across iterations, the iteration
  cap is reached, or the builder and reviewer disagree on facts. State the
  exact question the human must answer.

When in doubt between `pass` and `revise`, choose `revise` and say what
evidence would change your mind. Never rubber-stamp.
"""

_REVIEWER_OUTPUT = """\
## Output format

Respond in exactly this structure, with the decision on the first line:

```
Decision: pass | revise | escalate

Findings:
- [severity: low|medium|high] <finding, with file/line or quoted evidence>
  (or "- none")

Evidence checked:
- <diff hunks, commands, and test output you actually inspected>

Required changes (for revise) / question for the human lead (for escalate):
- <specific, actionable item>
  (or "- none")
```
"""


def reviewer_prompt(packet: Any, diff: str = "", test_output: str = "") -> str:
    """Return the prompt for the independent reviewer of ``packet``.

    ``diff`` and ``test_output`` are the builder's evidence. If either is
    empty, the prompt says so explicitly so the reviewer cannot pass work it
    has not seen.
    """
    lines: list[str] = [
        "# Reviewer task",
        "",
        "You are the independent reviewer for this task. You did not write this",
        "code, and you must not assume the builder's summary is true. Verify",
        "every claim against the diff and test output below. Do not edit or fix",
        "the code yourself in this role; judge it and send it back with critique",
        "if it falls short. Approving work you have not verified is a failure",
        "of this role, even if the work later turns out to be fine.",
        "",
    ]
    lines += _header(packet)
    lines += _scope_block(packet)
    lines += _criteria_block(packet)
    lines += _iteration_block(packet)

    escalation_reason = _get(packet, "escalation_reason")
    if escalation_reason:
        lines += [
            "## Escalation context",
            "",
            f"A previous step recorded this escalation reason: {escalation_reason}",
            "",
        ]

    lines += ["## Evidence to inspect", "", "### Diff", ""]
    if diff and diff.strip():
        lines += [_fenced(diff, "diff"), ""]
    else:
        lines += [
            "(no diff provided — there is no code evidence to review, so this",
            "cannot be a `pass`; return `revise` for missing evidence, or",
            "`escalate` if the missing evidence itself needs a human decision)",
            "",
        ]

    lines += ["### Test output", ""]
    if test_output and test_output.strip():
        lines += [_fenced(test_output), ""]
    else:
        lines += [
            "(no test output provided — test claims are unverified, so this",
            "cannot be a `pass` on test evidence)",
            "",
        ]

    lines += [_REVIEWER_CHECKLIST, "", _REVIEWER_DECISIONS, "", _REVIEWER_OUTPUT]
    return "\n".join(lines).rstrip() + "\n"
