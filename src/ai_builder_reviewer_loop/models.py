"""Data models for ai-builder-reviewer-loop task packets and evaluations.

These dataclasses are the persisted state of the builder -> reviewer loop.
Every field is a JSON-safe type (``str``, ``int``, ``float``, ``bool``,
``None``, ``list``, or ``dict`` with string keys) so a packet can be saved
as plain JSON with no custom encoder, and loaded back losslessly.

Design notes:

- ``Finding`` is one piece of reviewer/integrity evidence.
- ``Evaluation`` is one reviewer-panel decision for one iteration.
- ``TaskPacket`` is the full record of a task: goal, selected experts,
  constraints, acceptance criteria, iteration state, evaluation history,
  and the escalation reason when a human decision is required.

Validation is deliberately narrow. Decisions are checked against the
frozen set (``pass`` / ``revise`` / ``escalate``), scores and iteration
counts are range-checked, and types are enforced. Task ``status`` is
normalized (lowercase, underscores) and must be non-empty, but is not
restricted to a fixed set, so the orchestration layer can add states
without a schema change. ``TASK_STATUSES`` lists the recommended values.

``TaskPacket.history`` holds evaluation records as plain dicts (the same
shape as ``Evaluation.to_dict()``). Passing ``Evaluation`` objects is
accepted and normalized to dicts, which keeps the stored form identical
to the in-memory form.
"""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field
from typing import Any, Mapping
from uuid import uuid4

__all__ = [
    "DECISIONS",
    "SEVERITIES",
    "TASK_STATUSES",
    "Evaluation",
    "Finding",
    "TaskPacket",
]

#: The only decisions an evaluation may record.
DECISIONS = ("pass", "revise", "escalate")

#: Recommended finding severities, weakest to strongest. Other non-empty
#: severity strings are accepted and normalized, not rejected.
SEVERITIES = ("info", "low", "medium", "high", "critical")

#: Recommended task packet statuses. Other non-empty status strings are
#: accepted and normalized, not rejected, so new states do not break
#: packets saved by older or newer versions of the tool.
TASK_STATUSES = (
    "pending",
    "in_progress",
    "in_review",
    "revise",
    "passed",
    "escalated",
    "failed",
    "cancelled",
)


def _require_str(value: Any, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string, got {type(value).__name__}")
    return value


def _normalize_token(value: Any, name: str) -> str:
    """Normalize a short label: stripped, lowercase, underscores for gaps."""
    text = _require_str(value, name).strip().lower()
    text = "_".join(text.replace("-", " ").split())
    if not text:
        raise ValueError(f"{name} must not be empty")
    return text


def _positive_int(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer, got {type(value).__name__}")
    if value < 1:
        raise ValueError(f"{name} must be at least 1, got {value}")
    return value


def _expert_id(value: Any, name: str) -> str:
    """Accept an expert id string, or an object with a string ``id``."""
    if isinstance(value, str):
        text = value.strip()
        if not text:
            raise ValueError(f"{name} must not be empty")
        return text
    expert_id = getattr(value, "id", None)
    if isinstance(expert_id, str) and expert_id.strip():
        return expert_id.strip()
    raise TypeError(
        f"{name} must be an expert id string, got {type(value).__name__}"
    )


def _str_list(value: Any, name: str, *, expert_ids: bool = False) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str) or (
        expert_ids and isinstance(getattr(value, "id", None), str)
    ):
        value = [value]
    if not isinstance(value, (list, tuple)):
        raise TypeError(
            f"{name} must be a list of strings, got {type(value).__name__}"
        )
    if expert_ids:
        return [_expert_id(item, f"{name} item") for item in value]
    return [_require_str(item, f"{name} item") for item in value]


def _validate_json_safe(value: Any, name: str) -> None:
    """Reject values that cannot round-trip through JSON unchanged."""
    if value is None or isinstance(value, (str, bool)):
        return
    if isinstance(value, int):
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"{name} must be a finite number, got {value!r}")
        return
    if isinstance(value, list):
        for index, item in enumerate(value):
            _validate_json_safe(item, f"{name}[{index}]")
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError(
                    f"{name} keys must be strings, got {type(key).__name__}"
                )
            _validate_json_safe(item, f"{name}[{key!r}]")
        return
    raise TypeError(
        f"{name} must contain JSON-safe types only, "
        f"got {type(value).__name__}"
    )


@dataclass
class Finding:
    """One piece of evidence from a reviewer or an integrity check.

    ``severity`` is normalized to lowercase (see ``SEVERITIES`` for the
    recommended values). ``code`` is a short stable identifier such as
    ``"test-skipped"`` that tests and reports can match on. ``evidence``
    carries the supporting detail, for example the offending diff line.
    """

    severity: str
    code: str
    message: str
    evidence: str = ""

    def __post_init__(self) -> None:
        self.severity = _normalize_token(self.severity, "severity")
        code = _require_str(self.code, "code").strip()
        if not code:
            raise ValueError("code must not be empty")
        self.code = code
        self.message = _require_str(self.message, "message")
        self.evidence = _require_str(self.evidence, "evidence")

    def to_dict(self) -> dict[str, Any]:
        return {
            "severity": self.severity,
            "code": self.code,
            "message": self.message,
            "evidence": self.evidence,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "Finding":
        if not isinstance(data, Mapping):
            raise TypeError(
                f"finding data must be a mapping, got {type(data).__name__}"
            )
        missing = [key for key in ("severity", "code", "message") if key not in data]
        if missing:
            raise ValueError(f"finding is missing required field(s): {missing}")
        return cls(
            severity=data["severity"],
            code=data["code"],
            message=data["message"],
            evidence=data.get("evidence", ""),
        )


@dataclass
class Evaluation:
    """One reviewer-panel decision for one iteration of a task.

    ``decision`` must be one of ``pass``, ``revise``, or ``escalate``.
    ``score`` is a number from 0 to 100. ``findings`` may be given as
    ``Finding`` objects or as plain dicts and is stored as ``Finding``
    objects. ``iteration`` may exceed ``max_iterations`` in stored data;
    deciding what that means (normally escalation) is the loop's job,
    not the model's.
    """

    decision: str
    score: float
    findings: list[Finding] = field(default_factory=list)
    summary: str = ""
    iteration: int = 1
    max_iterations: int = 3

    def __post_init__(self) -> None:
        decision = _normalize_token(self.decision, "decision")
        if decision not in DECISIONS:
            raise ValueError(
                f"decision must be one of {list(DECISIONS)}, got {decision!r}"
            )
        self.decision = decision

        if isinstance(self.score, bool) or not isinstance(
            self.score, (int, float)
        ):
            raise TypeError(
                f"score must be a number, got {type(self.score).__name__}"
            )
        if not math.isfinite(self.score) or not 0 <= self.score <= 100:
            raise ValueError(
                f"score must be between 0 and 100, got {self.score!r}"
            )

        if self.findings is None:
            self.findings = []
        if not isinstance(self.findings, (list, tuple)):
            raise TypeError(
                "findings must be a list of Finding objects or dicts, "
                f"got {type(self.findings).__name__}"
            )
        self.findings = [
            item if isinstance(item, Finding) else Finding.from_dict(item)
            for item in self.findings
        ]

        self.summary = _require_str(self.summary, "summary")
        self.iteration = _positive_int(self.iteration, "iteration")
        self.max_iterations = _positive_int(
            self.max_iterations, "max_iterations"
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "decision": self.decision,
            "score": self.score,
            "findings": [finding.to_dict() for finding in self.findings],
            "summary": self.summary,
            "iteration": self.iteration,
            "max_iterations": self.max_iterations,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "Evaluation":
        if not isinstance(data, Mapping):
            raise TypeError(
                f"evaluation data must be a mapping, got {type(data).__name__}"
            )
        missing = [key for key in ("decision", "score") if key not in data]
        if missing:
            raise ValueError(
                f"evaluation is missing required field(s): {missing}"
            )
        return cls(
            decision=data["decision"],
            score=data["score"],
            findings=data.get("findings") or [],
            summary=data.get("summary", ""),
            iteration=data.get("iteration", 1),
            max_iterations=data.get("max_iterations", 3),
        )


@dataclass
class TaskPacket:
    """The full, persisted record of one builder-reviewer task.

    ``builder`` and each entry in ``reviewers`` are expert id strings
    (objects with a string ``id`` attribute are accepted and reduced to
    that id). ``history`` holds one evaluation dict per completed
    iteration, in order; ``Evaluation`` objects are accepted and
    normalized to dicts. ``escalation_reason`` is empty unless the task
    has been escalated to the human lead.

    All fields have defaults so a packet can be created incrementally,
    but callers that create real tasks should set at least ``title``,
    ``task``, ``task_type``, ``builder``, and ``reviewers``. ``id``
    defaults to a fresh UUID string.
    """

    schema_version: int = 2
    id: str = field(default_factory=lambda: str(uuid4()))
    title: str = ""
    task: str = ""
    task_type: str = "general"
    builder: str = ""
    reviewers: list[str] = field(default_factory=list)
    constraints: list[str] = field(default_factory=list)
    acceptance_criteria: list[str] = field(default_factory=list)
    max_iterations: int = 3
    iteration: int = 1
    status: str = "pending"
    history: list[dict[str, Any]] = field(default_factory=list)
    escalation_reason: str = ""
    # Schema v2 record fields (100-expert review): provenance, actors,
    # scope, accountable human, recorded human decisions, and lossless
    # preservation of fields written by newer versions.
    scope_paths: list[str] = field(default_factory=list)
    protected_paths: list[str] = field(default_factory=list)
    accountable_human: str = ""
    builder_actor: str = ""
    reviewer_actor: str = ""
    decisions: list[dict[str, Any]] = field(default_factory=list)
    created_at: str = ""
    updated_at: str = ""
    extensions: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.schema_version = _positive_int(self.schema_version, "schema_version")
        if isinstance(self.id, int) and not isinstance(self.id, bool):
            self.id = str(self.id)
        packet_id = _require_str(self.id, "id").strip()
        if not packet_id:
            raise ValueError("id must not be empty")
        self.id = packet_id

        self.title = _require_str(self.title, "title")
        self.task = _require_str(self.task, "task")
        self.task_type = _normalize_token(self.task_type, "task_type")
        # An empty builder is allowed for a draft packet; a set builder
        # must be a usable expert id.
        if isinstance(self.builder, str) and not self.builder.strip():
            self.builder = ""
        else:
            self.builder = _expert_id(self.builder, "builder")

        self.reviewers = _str_list(
            self.reviewers, "reviewers", expert_ids=True
        )
        self.constraints = _str_list(self.constraints, "constraints")
        self.acceptance_criteria = _str_list(
            self.acceptance_criteria, "acceptance_criteria"
        )

        self.max_iterations = _positive_int(
            self.max_iterations, "max_iterations"
        )
        self.iteration = _positive_int(self.iteration, "iteration")
        self.status = _normalize_token(self.status, "status")

        if self.history is None:
            self.history = []
        if not isinstance(self.history, (list, tuple)):
            raise TypeError(
                "history must be a list of evaluation dicts, "
                f"got {type(self.history).__name__}"
            )
        history: list[dict[str, Any]] = []
        for index, entry in enumerate(self.history):
            if isinstance(entry, Evaluation):
                entry = entry.to_dict()
            if not isinstance(entry, Mapping):
                raise TypeError(
                    f"history[{index}] must be an evaluation dict, "
                    f"got {type(entry).__name__}"
                )
            entry = dict(entry)
            _validate_json_safe(entry, f"history[{index}]")
            history.append(copy.deepcopy(entry))
        self.history = history

        self.escalation_reason = _require_str(
            self.escalation_reason, "escalation_reason"
        )
        self.scope_paths = _str_list(self.scope_paths, "scope_paths")
        self.protected_paths = _str_list(self.protected_paths, "protected_paths")
        self.accountable_human = _require_str(
            self.accountable_human, "accountable_human"
        )
        self.builder_actor = _require_str(self.builder_actor, "builder_actor")
        self.reviewer_actor = _require_str(self.reviewer_actor, "reviewer_actor")
        self.created_at = _require_str(self.created_at, "created_at")
        self.updated_at = _require_str(self.updated_at, "updated_at")
        if self.decisions is None:
            self.decisions = []
        if not isinstance(self.decisions, (list, tuple)):
            raise TypeError("decisions must be a list of decision dicts")
        decisions: list[dict[str, Any]] = []
        for index, entry in enumerate(self.decisions):
            if not isinstance(entry, Mapping):
                raise TypeError(f"decisions[{index}] must be a mapping")
            entry = dict(entry)
            _validate_json_safe(entry, f"decisions[{index}]")
            decisions.append(copy.deepcopy(entry))
        self.decisions = decisions
        if self.extensions is None:
            self.extensions = {}
        if not isinstance(self.extensions, Mapping):
            raise TypeError("extensions must be a mapping")
        _validate_json_safe(dict(self.extensions), "extensions")
        self.extensions = copy.deepcopy(dict(self.extensions))

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-safe dict. The result is a copy; mutating it
        does not change the packet."""
        data: dict[str, Any] = {
            "schema_version": self.schema_version,
            "id": self.id,
            "title": self.title,
            "task": self.task,
            "task_type": self.task_type,
            "builder": self.builder,
            "reviewers": list(self.reviewers),
            "constraints": list(self.constraints),
            "acceptance_criteria": list(self.acceptance_criteria),
            "max_iterations": self.max_iterations,
            "iteration": self.iteration,
            "status": self.status,
            "history": copy.deepcopy(self.history),
            "escalation_reason": self.escalation_reason,
            "scope_paths": list(self.scope_paths),
            "protected_paths": list(self.protected_paths),
            "accountable_human": self.accountable_human,
            "builder_actor": self.builder_actor,
            "reviewer_actor": self.reviewer_actor,
            "decisions": copy.deepcopy(self.decisions),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }
        # Unknown fields from newer versions round-trip losslessly.
        for key, value in self.extensions.items():
            data.setdefault(key, copy.deepcopy(value))
        return data

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "TaskPacket":
        """Build a packet from a dict, for example loaded JSON.

        Missing fields fall back to the dataclass defaults. Unknown
        fields are preserved in ``extensions`` and written back by
        ``to_dict``, so a newer packet never loses data when an older
        tool re-saves it. Legacy packets without ``schema_version``
        load as schema 1.
        """
        if not isinstance(data, Mapping):
            raise TypeError(
                f"task packet data must be a mapping, got {type(data).__name__}"
            )
        kwargs: dict[str, Any] = {}
        known = (
            "schema_version",
            "id",
            "title",
            "task",
            "task_type",
            "builder",
            "reviewers",
            "constraints",
            "acceptance_criteria",
            "max_iterations",
            "iteration",
            "status",
            "history",
            "escalation_reason",
            "scope_paths",
            "protected_paths",
            "accountable_human",
            "builder_actor",
            "reviewer_actor",
            "decisions",
            "created_at",
            "updated_at",
        )
        for name in known:
            if name in data and data[name] is not None:
                kwargs[name] = data[name]
        if "schema_version" not in kwargs:
            kwargs["schema_version"] = 1
        extensions = {
            key: copy.deepcopy(value)
            for key, value in data.items()
            if key not in known and key != "extensions"
        }
        if isinstance(data.get("extensions"), Mapping):
            for key, value in data["extensions"].items():
                extensions.setdefault(key, copy.deepcopy(value))
        kwargs["extensions"] = extensions
        return cls(**kwargs)
