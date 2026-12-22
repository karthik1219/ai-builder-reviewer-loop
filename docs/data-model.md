# Data model

`ai-builder-reviewer-loop` keeps its state in three dataclasses defined in
`src/ai_builder_reviewer_loop/models.py`: `Finding`, `Evaluation`, and
`TaskPacket`. Every field is a JSON-safe type (`str`, `int`, `float`,
`bool`, `None`, `list`, or `dict` with string keys), so a task packet can
be saved as plain JSON with no custom encoder and loaded back losslessly.
Saving and loading files is handled by `storage.py`; this document covers
the shape of the data itself.

## Finding

One piece of evidence from a reviewer or an integrity check.

| Field | Type | Notes |
|---|---|---|
| `severity` | `str` | Normalized to lowercase. Recommended values: `info`, `low`, `medium`, `high`, `critical`. Other non-empty values are accepted. |
| `code` | `str` | Short stable identifier, for example `test-skipped`. Tests and reports match on this, so treat codes as an interface. |
| `message` | `str` | Human-readable description of the problem. |
| `evidence` | `str` | Supporting detail, for example the offending diff line. Defaults to `""`. |

`Finding` provides `to_dict()` / `from_dict()` like the other models.

## Evaluation

One reviewer-panel decision for one iteration of a task.

| Field | Type | Notes |
|---|---|---|
| `decision` | `str` | One of `pass`, `revise`, `escalate`. Anything else raises `ValueError`. |
| `score` | `int` or `float` | From 0 to 100 inclusive. |
| `findings` | `list[Finding]` | May be passed as `Finding` objects or plain dicts; stored as `Finding` objects. Defaults to `[]`. |
| `summary` | `str` | Short plain-language summary of the decision. Defaults to `""`. |
| `iteration` | `int` | Iteration this decision belongs to, at least 1. Defaults to `1`. |
| `max_iterations` | `int` | Iteration cap for the task, at least 1. Defaults to `3`. |

`iteration` is allowed to exceed `max_iterations` in stored data.
Deciding what that means — normally escalation to the human lead — is
the loop's job, not the model's.

## TaskPacket

The full, persisted record of one builder–reviewer task.

| Field | Type | Notes |
|---|---|---|
| `id` | `str` | Unique packet id. Defaults to a fresh UUID string. Integer ids are coerced to strings. |
| `title` | `str` | Short task title. |
| `task` | `str` | The full task description given to the builder. |
| `task_type` | `str` | Normalized to lowercase with underscores, for example `bug_fix`. Defaults to `general`. Used to select experts. |
| `builder` | `str` | Expert id of the builder. Empty for a draft packet that has no builder yet. |
| `reviewers` | `list[str]` | Expert ids of the reviewer panel. |
| `constraints` | `list[str]` | Rules the builder must follow. |
| `acceptance_criteria` | `list[str]` | Conditions the work must meet to pass. |
| `max_iterations` | `int` | Iteration cap, at least 1. Defaults to `3`. |
| `iteration` | `int` | Current iteration, at least 1. Defaults to `1`. |
| `status` | `str` | Normalized to lowercase with underscores. Defaults to `pending`. See below. |
| `history` | `list[dict]` | One evaluation dict per completed iteration, in order. |
| `escalation_reason` | `str` | Why the task was escalated to the human lead. Empty unless escalated. |

Notes on individual fields:

- `builder` and each entry in `reviewers` are expert id strings. Objects
  with a string `id` attribute (such as an `Expert`) are accepted and
  reduced to that id, so callers can pass registry entries directly.
- `reviewers`, `constraints`, and `acceptance_criteria` accept a tuple
  or a single string (wrapped into a one-item list) and are always
  stored as `list[str]`.
- `history` entries are plain dicts in the same shape as
  `Evaluation.to_dict()`. Passing `Evaluation` objects is accepted and
  normalized to dicts, so the in-memory form is identical to the stored
  form. Entries must contain JSON-safe types only.
- All fields have defaults so a packet can be created incrementally, but
  code creating a real task should set at least `title`, `task`,
  `task_type`, `builder`, and `reviewers`.

### Status values

Recommended statuses, also exported as `TASK_STATUSES`:

`pending`, `in_progress`, `in_review`, `revise`, `passed`, `escalated`,
`failed`, `cancelled`.

Status is normalized (lowercase, spaces and hyphens become underscores,
so `"In Progress"` becomes `"in_progress"`) and must be non-empty, but
it is not restricted to the list above. That keeps packets loadable when
the orchestration layer adds a state, instead of failing on data the
tool itself wrote. Decisions, by contrast, are a closed set
(`pass` / `revise` / `escalate`) because exit codes and gate behavior
depend on them.

## JSON form

`TaskPacket.to_dict()` returns exactly the fields above, and
`TaskPacket.from_dict()` reads them back. Example:

```json
{
  "id": "3f9c1e2a-0000-4000-8000-000000000000",
  "title": "Fix the failing parser test",
  "task": "Make the parser handle empty input without raising.",
  "task_type": "bug_fix",
  "builder": "python-core",
  "reviewers": ["testing-qa", "code-review"],
  "constraints": ["Do not skip or delete existing tests."],
  "acceptance_criteria": ["Full test suite passes."],
  "max_iterations": 3,
  "iteration": 2,
  "status": "revise",
  "history": [
    {
      "decision": "revise",
      "score": 40,
      "findings": [
        {
          "severity": "high",
          "code": "test-skipped",
          "message": "A failing test was skipped instead of fixed.",
          "evidence": "+@pytest.mark.skip"
        }
      ],
      "summary": "The failing test was skipped, not fixed.",
      "iteration": 1,
      "max_iterations": 3
    }
  ],
  "escalation_reason": ""
}
```

Round-trip guarantees:

- `TaskPacket.from_dict(packet.to_dict()) == packet`, and the same holds
  for `Evaluation` and `Finding`.
- `json.dumps(packet.to_dict())` always succeeds; no custom encoder is
  needed.
- `to_dict()` returns a copy. Mutating the returned dict or its nested
  lists does not change the packet.
- `from_dict()` copies its input, so later mutation of the source dict
  does not change the packet.

## Compatibility rules

Packets are local files that may outlive the version of the tool that
wrote them, so loading is tolerant and writing is strict:

- Missing fields in `from_dict()` fall back to the dataclass defaults.
- Unknown fields are ignored on load. New fields must therefore be
  additive with defaults; renaming or removing a field is a breaking
  change that needs a migration, not a silent edit.
- Present fields are validated the same way as direct construction:
  wrong types raise `TypeError`, invalid values (unknown decision,
  out-of-range score, non-positive iteration counts, empty id/status)
  raise `ValueError`.
- `None` values for packet fields are treated as missing and replaced
  by defaults, which keeps hand-edited JSON loadable.

## What is not stored

- No credentials, tokens, or model API keys. Expert ids and role names
  are labels only.
- No diffs or test output. Those are inputs to evaluation; the packet
  stores the findings and decisions that came from them, with short
  evidence strings.
- No derived claims. Counts shown in reports come from the packet's own
  fields (for example `len(history)`), never from free-text assertions.
