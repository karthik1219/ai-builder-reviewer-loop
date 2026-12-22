"""Orchestration for the builder -> reviewer -> fix loop.

This module owns packet creation and loop state transitions only. It does
not build, review, merge, or publish anything: the builder produces
evidence, a separate reviewer panel judges it (see ``rubric.evaluate``),
and this module records the decision and decides what happens next.

Decisions are ``pass`` / ``revise`` / ``escalate``; packet statuses use
the canonical ``models.TASK_STATUSES`` vocabulary. State machine
(``TaskPacket.status``)::

    pending --pass--> passed      (terminal)
    pending --revise--> revise    (iteration + 1, while below the cap)
    revise  --pass--> passed      (terminal)
    revise  --revise--> revise    (iteration + 1, while below the cap)
    any non-terminal --revise at cap--> escalated  (terminal)
    any non-terminal --escalate--> escalated       (terminal)
    iteration > cap --any decision--> escalated    (terminal)

A clean pass exactly at the cap still passes; only a pass recorded
after the cap has already been exceeded is converted to an escalation.
Legacy ``"pass"`` / ``"escalate"`` statuses on an incoming packet are
still recognized as terminal, but are never written.

The packet is the authority on the current iteration. An evaluation's own
``iteration``/``max_iterations`` fields are evidence from the reviewer,
but the recorded history entry is stamped with the packet's iteration and
cap so the persisted record cannot disagree with the loop state.
"""

from __future__ import annotations

import copy
import hashlib
import re
from collections.abc import Iterable, Mapping
from typing import Any
from uuid import uuid4

from .experts import select_experts
from .models import Evaluation, TaskPacket
from .provenance import chain_entry, finding_fingerprint, utc_now

__all__ = ["create_packet", "record_evaluation", "record_decision", "next_action"]

_DECISIONS = ("pass", "revise", "escalate")
# Decision -> canonical packet status (models.TASK_STATUSES).
_STATUS_FOR_DECISION = {
    "pass": "passed",
    "revise": "revise",
    "escalate": "escalated",
}
# Includes legacy "pass"/"escalate" so packets written before the status
# vocabulary was canonicalized are still treated as finished.
_TERMINAL_STATUSES = frozenset(
    {"pass", "passed", "escalate", "escalated", "failed", "cancelled"}
)
_TITLE_LIMIT = 80


def _clean_str_list(value: Any, name: str) -> list[str]:
    """Normalize a constraint/criteria argument to a list of strings."""
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, Iterable):
        raise TypeError(
            f"{name} must be a string or an iterable of strings, "
            f"got {type(value).__name__}"
        )
    items: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise TypeError(
                f"{name} items must be strings, got {type(item).__name__}"
            )
        text = item.strip()
        if text:
            items.append(text)
    return items


def _derive_title(task: str) -> str:
    """First non-empty line of the task, collapsed and truncated."""
    for line in task.splitlines():
        text = " ".join(line.split())
        if text:
            if len(text) > _TITLE_LIMIT:
                text = text[: _TITLE_LIMIT - 3].rstrip() + "..."
            return text
    return "Untitled task"


def _packet_id(title: str, task: str) -> str:
    """Readable id: slug + content hash + random suffix.

    The slug/hash part is deterministic for a given task, so ids are
    recognizable in filenames and reports; the random suffix keeps two
    packets created from the same task text from colliding.
    """
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:40].strip("-")
    digest = hashlib.sha256(f"{title}\n{task}".encode("utf-8")).hexdigest()[:8]
    suffix = uuid4().hex[:8]
    parts = [part for part in (slug, digest, suffix) if part]
    return "-".join(parts)


def create_packet(
    task: str,
    title: str | None = None,
    task_type: str = "general",
    max_iterations: int = 3,
    constraints: Iterable[str] | str | None = None,
    acceptance_criteria: Iterable[str] | str | None = None,
    scope_paths: Iterable[str] | str | None = None,
    protected_paths: Iterable[str] | str | None = None,
    accountable_human: str = "",
    builder_actor: str = "",
    reviewer_actor: str = "",
) -> TaskPacket:
    """Create a pending task packet with builder/reviewer experts selected.

    Args:
        task: What the builder must do. Must be non-empty text.
        title: Short label; derived from the task's first line if omitted.
        task_type: Passed to ``experts.select_experts``; unknown types use
            that function's general fallback. Empty means ``"general"``.
        max_iterations: Iteration cap, at least 1. A ``revise`` decision
            on the final iteration escalates to the human lead instead of
            looping again.
        constraints: One constraint string or an iterable of them.
        acceptance_criteria: One criterion string or an iterable of them.

    Returns:
        A ``TaskPacket`` at iteration 1 with status ``"pending"``, the
        selected builder/reviewer expert ids, and empty history.

    Raises:
        TypeError: If ``task``/``title``/list items are not strings.
        ValueError: If ``task`` is empty or ``max_iterations`` is below 1.
    """
    if not isinstance(task, str):
        raise TypeError(f"task must be a string, got {type(task).__name__}")
    task_text = task.strip()
    if not task_text:
        raise ValueError("task must not be empty")

    if title is not None and not isinstance(title, str):
        raise TypeError(f"title must be a string, got {type(title).__name__}")
    title_text = " ".join(title.split()) if title and title.strip() else ""
    if not title_text:
        title_text = _derive_title(task_text)

    if task_type is not None and not isinstance(task_type, str):
        raise TypeError(
            f"task_type must be a string, got {type(task_type).__name__}"
        )
    type_text = (task_type or "").strip() or "general"

    if isinstance(max_iterations, bool) or not isinstance(max_iterations, int):
        raise TypeError(
            "max_iterations must be an integer, "
            f"got {type(max_iterations).__name__}"
        )
    if max_iterations < 1:
        raise ValueError(f"max_iterations must be at least 1, got {max_iterations}")

    builder, reviewers = select_experts(type_text)
    reviewer_ids = [expert.id for expert in reviewers if expert.id != builder.id]

    return TaskPacket(
        id=_packet_id(title_text, task_text),
        title=title_text,
        task=task_text,
        task_type=type_text,
        builder=builder.id,
        reviewers=reviewer_ids,
        constraints=_clean_str_list(constraints, "constraints"),
        acceptance_criteria=_clean_str_list(
            acceptance_criteria, "acceptance_criteria"
        ),
        max_iterations=max_iterations,
        iteration=1,
        status="pending",
        history=[],
        escalation_reason="",
        scope_paths=_clean_str_list(scope_paths, "scope_paths"),
        protected_paths=_clean_str_list(protected_paths, "protected_paths"),
        accountable_human=str(accountable_human or ""),
        builder_actor=str(builder_actor or ""),
        reviewer_actor=str(reviewer_actor or ""),
        created_at=utc_now(),
        updated_at=utc_now(),
    )


def _evaluation_fields(evaluation: Any) -> tuple[str, str, str, dict[str, Any]]:
    """Extract (decision, summary, escalation_reason, history entry).

    Accepts an ``Evaluation`` or a mapping with the same fields (for
    example a history entry loaded from JSON). The returned history entry
    is a deep copy; the caller's evaluation is never mutated.
    """
    if isinstance(evaluation, Evaluation):
        entry = copy.deepcopy(evaluation.to_dict())
        decision = evaluation.decision
        summary = evaluation.summary or ""
        reason = ""
    elif isinstance(evaluation, Mapping):
        entry = copy.deepcopy(dict(evaluation))
        decision = entry.get("decision", "")
        summary = entry.get("summary") or ""
        reason = entry.get("escalation_reason") or ""
        if not isinstance(summary, str):
            raise TypeError("evaluation summary must be a string")
        if not isinstance(reason, str):
            raise TypeError("evaluation escalation_reason must be a string")
    else:
        raise TypeError(
            "evaluation must be an Evaluation or a mapping with a "
            f"'decision' field, got {type(evaluation).__name__}"
        )

    if not isinstance(decision, str):
        raise TypeError("evaluation decision must be a string")
    decision = decision.strip().lower()
    if decision not in _DECISIONS:
        raise ValueError(
            f"evaluation decision must be one of {list(_DECISIONS)}, "
            f"got {decision!r}"
        )
    return decision, summary.strip(), reason.strip(), entry


def record_evaluation(packet: TaskPacket, evaluation: Any) -> TaskPacket:
    """Record one reviewer evaluation on ``packet`` and advance the loop.

    The evaluation is appended to ``packet.history`` as a dict stamped
    with the packet's current iteration and cap. History decisions keep
    the decision vocabulary (``pass``/``revise``/``escalate``); packet
    status uses the canonical ``models.TASK_STATUSES`` vocabulary.
    Transitions:

    - ``pass`` at or below the cap: status becomes ``"passed"``
      (terminal); iteration unchanged. A clean pass exactly at the cap
      still passes.
    - ``revise`` below the cap: status becomes ``"revise"`` and the
      iteration increments by one for the builder's next attempt.
    - ``revise`` at the cap: converted to an escalation, status
      ``"escalated"`` (terminal); the history entry records both the
      final decision and ``original_decision: "revise"``, and the
      escalation reason names the cap and preserves the reviewer's
      summary.
    - ``escalate``: status becomes ``"escalated"`` (terminal); the
      escalation reason is preserved from the evaluation's
      ``escalation_reason``/``summary``, or from the packet if the
      evaluation carries neither.
    - Iteration already over the cap (``iteration > max_iterations``):
      any decision, including ``pass``, ends ``"escalated"``. A late
      pass never passes; the history entry preserves
      ``original_decision`` when the decision was converted, and the
      escalation reason names the cap breach.

    The caller's ``evaluation`` object is not mutated. The packet is
    mutated in place and returned for convenience.

    Raises:
        TypeError: If ``packet`` is not a ``TaskPacket`` or the
            evaluation has the wrong shape.
        ValueError: If the decision is unknown, or the packet is already
            in a terminal status (``passed``/``escalated``/``failed``/
            ``cancelled``, or legacy ``pass``/``escalate``), so a
            finished loop cannot be silently reopened or overwritten.
    """
    if not isinstance(packet, TaskPacket):
        raise TypeError(
            f"packet must be a TaskPacket, got {type(packet).__name__}"
        )
    status = str(packet.status).strip().lower()
    if status in _TERMINAL_STATUSES:
        raise ValueError(
            f"task packet {packet.id!r} is already {status!r}; "
            "record no further evaluations on a finished loop"
        )

    decision, summary, eval_reason, entry = _evaluation_fields(evaluation)
    current = packet.iteration
    cap = packet.max_iterations
    over_cap = current > cap
    at_cap = current == cap

    final_decision = decision
    escalation_reason = ""
    if over_cap:
        # The cap was already exceeded before this evaluation arrived,
        # so no decision -- including a late pass -- can close the loop
        # as passed or send it around again. Escalate and name the
        # breach, preserving the reviewer's own words after it.
        final_decision = "escalate"
        detail = eval_reason or summary or packet.escalation_reason
        escalation_reason = (
            f"Iteration cap exceeded ({current} of {cap}); escalating "
            f"to the human lead instead of accepting a late {decision}."
        )
        if detail and detail not in escalation_reason:
            escalation_reason = f"{escalation_reason} {detail}"
    elif decision == "escalate":
        # Preserve the most specific reason available; never drop one
        # that is already recorded on the packet.
        escalation_reason = eval_reason or summary or packet.escalation_reason
        if (
            packet.escalation_reason
            and summary
            and summary not in packet.escalation_reason
            and not eval_reason
        ):
            escalation_reason = f"{packet.escalation_reason} {summary}"
        if not escalation_reason:
            escalation_reason = "Escalated to the human lead for a decision."
    elif decision == "revise" and at_cap:
        final_decision = "escalate"
        detail = eval_reason or summary or packet.escalation_reason
        escalation_reason = (
            f"Iteration cap reached ({current} of {cap}) without a pass; "
            "escalating to the human lead instead of looping again."
        )
        if detail and detail not in escalation_reason:
            escalation_reason = f"{escalation_reason} {detail}"

    # No-progress detection: the same finding fingerprint as the
    # previous iteration means the builder did not fix it; escalate
    # instead of burning the remaining iterations.
    if final_decision == "revise" and packet.history:
        previous_counts: dict[str, int] = {}
        for past in packet.history:
            fingerprints = {finding_fingerprint(f) for f in (past.get("findings") or [])
                            if isinstance(f, Mapping)}
            for fp in fingerprints:
                previous_counts[fp] = previous_counts.get(fp, 0) + 1
        # Third occurrence of the same finding = no progress.
        previous = {fp for fp, count in previous_counts.items() if count >= 2}
        current_fps = {
            finding_fingerprint(f)
            for f in (entry.get("findings") or [])
            if isinstance(f, Mapping)
        }
        repeated = previous & current_fps
        if repeated:
            final_decision = "escalate"
            escalation_reason = (
                "Repeated finding(s) with no progress between iterations "
                f"({', '.join(sorted(repeated))}); escalating to the "
                "human lead instead of looping again."
            )
            if summary and summary not in escalation_reason:
                escalation_reason = f"{escalation_reason} {summary}"
    entry["decision"] = final_decision
    if final_decision != decision:
        entry["original_decision"] = decision
    entry["iteration"] = current
    entry["max_iterations"] = cap
    entry.setdefault("summary", summary)
    entry.setdefault("findings", [])
    if final_decision == "escalate":
        entry["escalation_reason"] = escalation_reason
    entry.setdefault("evaluated_at", utc_now())
    prev_hash = ""
    if packet.history:
        prev_hash = str(packet.history[-1].get("entry_hash") or "")
    chain_entry(entry, prev_hash)
    packet.history.append(entry)
    packet.updated_at = utc_now()

    packet.status = _STATUS_FOR_DECISION[final_decision]
    if final_decision == "escalate":
        packet.escalation_reason = escalation_reason
        # Iteration stays where it was: at the cap, or over it as
        # evidence of the breach. It is never incremented past the cap
        # by a revise (revise only increments below the cap).
    elif final_decision == "revise":
        packet.escalation_reason = ""
        packet.iteration = current + 1
    else:  # pass, at or below the cap
        packet.escalation_reason = ""
    return packet


DECISION_KINDS = ("approve", "reject", "waive", "resume")


def record_decision(
    packet: TaskPacket,
    kind: str,
    *,
    by: str,
    reason: str = "",
    scope: str = "",
    expires_at: str = "",
) -> TaskPacket:
    """Record a human decision on a packet; the missing human half.

    ``approve`` records merge/publish approval (a gate ``pass`` alone is
    never approval). ``reject`` closes the task as failed. ``waive``
    records an explicit, scoped waiver. ``resume`` reopens an escalated
    packet for another builder iteration without resetting the cap
    history. Every decision is append-only with decider and timestamp.
    """
    if not isinstance(packet, TaskPacket):
        raise TypeError(f"packet must be a TaskPacket, got {type(packet).__name__}")
    kind_text = str(kind or "").strip().lower()
    if kind_text not in DECISION_KINDS:
        raise ValueError(
            f"decision kind must be one of {list(DECISION_KINDS)}, got {kind!r}"
        )
    decider = str(by or "").strip()
    if not decider:
        raise ValueError("a human decision needs a decider ('by')")
    if kind_text == "resume" and packet.status not in ("escalated", "escalate"):
        raise ValueError(f"only an escalated packet can resume; status is {packet.status!r}")
    decision: dict[str, Any] = {
        "kind": kind_text,
        "by": decider,
        "at": utc_now(),
        "reason": str(reason or ""),
        "packet_status": packet.status,
        "history_head": (
            str(packet.history[-1].get("entry_hash") or "") if packet.history else ""
        ),
    }
    if scope:
        decision["scope"] = str(scope)
    if expires_at:
        decision["expires_at"] = str(expires_at)
    packet.decisions.append(decision)
    if kind_text == "reject":
        packet.status = "failed"
    elif kind_text == "resume":
        packet.status = "revise"
        packet.escalation_reason = ""
        if packet.iteration >= packet.max_iterations:
            packet.max_iterations = packet.iteration + 1
    packet.updated_at = utc_now()
    return packet


def next_action(packet: TaskPacket | Mapping[str, Any]) -> str:
    """Plain-language next step for a packet, for CLI/status display.

    Accepts a ``TaskPacket`` or a mapping with the same fields.
    Canonical statuses (``passed``/``revise``/``escalated``) and legacy
    ``pass``/``escalate`` statuses are both recognized. The returned
    text starts with a stable keyword (``build``, ``revise``,
    ``escalate``, ``complete``, or ``stop``) so callers can match on it
    without parsing the full sentence.
    """
    if isinstance(packet, Mapping):
        status = str(packet.get("status") or packet.get("state") or "pending")
        iteration = packet.get("iteration", 1)
        cap = packet.get("max_iterations", 3)
    else:
        status = str(getattr(packet, "status", "pending") or "pending")
        iteration = getattr(packet, "iteration", 1)
        cap = getattr(packet, "max_iterations", 3)
    status = status.strip().lower().replace("-", "_").replace(" ", "_")

    if status in {"pass", "passed"}:
        return (
            "complete: review passed; the human lead decides on "
            "merge or publish."
        )
    if status in {"escalate", "escalated"}:
        return "escalate: human lead decides; do not keep looping."
    if status in {"failed", "cancelled"}:
        return (
            f"stop: task is {status}; the human lead decides whether "
            "to restart it."
        )
    if (
        isinstance(iteration, int)
        and isinstance(cap, int)
        and iteration > cap
    ):
        return (
            "escalate: iteration cap exceeded; human lead decides."
        )
    if status == "revise":
        return (
            "revise: builder addresses the reviewer findings, then "
            "resubmits for review."
        )
    if status in {"pending", "in_progress", "in_review", "created"}:
        return (
            "build: builder implements the task and returns evidence "
            "for review."
        )
    return f"stop: unknown status {status!r}; check with the human lead."
