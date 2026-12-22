"""Command-line interface for ai-builder-reviewer-loop.

Plain-text first, scriptable with ``--json`` where supported, and no
color-only meaning anywhere (this CLI emits no color at all).

Exit codes:
    0  success / evaluation decision is ``pass``
    2  usage or input error
    3  evaluation decision is ``revise``
    4  evaluation decision is ``escalate``

Sibling modules are imported lazily, inside each command, so ``--help``
works even if an optional part of the package is broken, and so the CLI
can be unit-tested against the frozen contracts in isolation:

- ``experts.list_experts()`` / ``experts.select_experts(task_type)``
- ``prompts.builder_prompt(packet)``
- ``prompts.reviewer_prompt(packet, diff="", test_output="")``
- ``rubric.evaluate(diff="", test_output="", iteration=1,
  max_iterations=3, ambiguity=False, high_risk=False)``

For ``loop`` / ``storage`` / ``report`` the build plan froze behavior
(packet creation, recording an evaluation, atomic JSON save/load, text
and HTML reports) but not function names, so small adapters below try
the conventional names and fall back to plain JSON / plain rendering.
"""

from __future__ import annotations

import argparse
import dataclasses
import importlib
import inspect
import json
import sys
from enum import Enum
from pathlib import Path
from typing import Any, Iterable, Optional, Sequence

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_REVISE = 3
EXIT_ESCALATE = 4

_DECISION_EXIT = {"pass": EXIT_OK, "revise": EXIT_REVISE, "escalate": EXIT_ESCALATE}

_EPILOG = """\
exit codes:
  0  success, or evaluation decision is pass
  2  usage or input error
  3  evaluation decision is revise
  4  evaluation decision is escalate

examples:
  ai-builder-reviewer-loop experts
  ai-builder-reviewer-loop demo
  ai-builder-reviewer-loop init "Fix the login redirect" --title "Login fix" \\
      --type bugfix --output packet.json --max-iterations 3
  ai-builder-reviewer-loop prompt packet.json --role builder
  ai-builder-reviewer-loop evaluate --packet packet.json --diff-file change.diff \\
      --test-output-file tests.txt
  ai-builder-reviewer-loop status packet.json --html report.html
"""


class CliError(Exception):
    """An input/usage problem to report plainly, with exit code 2."""


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def _import_sibling(name: str) -> Any:
    """Import a sibling module, or return None if it does not exist yet."""
    candidates = []
    if __package__:
        candidates.append(f"{__package__}.{name}")
    candidates.append(f"ai_builder_reviewer_loop.{name}")
    candidates.append(name)
    for candidate in candidates:
        try:
            return importlib.import_module(candidate)
        except ModuleNotFoundError as exc:
            # Only swallow "this module is missing", not a broken import
            # inside an existing module.
            if exc.name in (candidate, name) or (
                exc.name and candidate.startswith(exc.name)
            ):
                continue
            raise CliError(f"could not import {candidate}: {exc}") from exc
    return None


def _require_sibling(name: str) -> Any:
    module = _import_sibling(name)
    if module is None:
        raise CliError(
            f"the {name!r} module is not available; "
            "this command needs the full ai_builder_reviewer_loop package"
        )
    return module


def _first_attr(module: Any, names: Iterable[str]) -> Optional[Any]:
    for name in names:
        attr = getattr(module, name, None)
        if callable(attr):
            return attr
    return None


def _call_filtered(func: Any, candidates: dict[str, Any]) -> Any:
    """Call ``func`` with the subset of ``candidates`` it accepts by name."""
    try:
        params = inspect.signature(func).parameters
    except (TypeError, ValueError):
        return func(**candidates)
    if any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return func(**candidates)
    kwargs = {k: v for k, v in candidates.items() if k in params}
    return func(**kwargs)


def to_plain(value: Any) -> Any:
    """Convert dataclasses / objects with to_dict() into JSON-safe data."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Enum):
        return to_plain(value.value)
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {str(k): to_plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [to_plain(v) for v in value]
    to_dict = getattr(value, "to_dict", None)
    if callable(to_dict):
        return to_plain(to_dict())
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return to_plain(dataclasses.asdict(value))
    if hasattr(value, "__dict__"):
        return {
            k: to_plain(v) for k, v in vars(value).items() if not k.startswith("_")
        }
    return str(value)


def _get(obj: Any, *names: str, default: Any = None) -> Any:
    """Read the first present field from a dict or object."""
    for name in names:
        if isinstance(obj, dict):
            if name in obj and obj[name] is not None:
                return obj[name]
        elif hasattr(obj, name):
            value = getattr(obj, name)
            if value is not None:
                return value
    return default


def _read_text_file(path_str: str, label: str) -> str:
    if path_str == "-":
        return sys.stdin.read()
    path = Path(path_str)
    if not path.exists():
        raise CliError(f"{label} file not found: {path}")
    if path.is_dir():
        raise CliError(f"{label} path is a directory, not a file: {path}")
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise CliError(f"{label} file is not valid UTF-8 text: {path}") from exc
    except OSError as exc:
        raise CliError(f"could not read {label} file {path}: {exc.strerror or exc}") from exc


def _check_writable_path(path_str: str, label: str) -> Path:
    path = Path(path_str)
    if path.exists() and path.is_dir():
        raise CliError(f"{label} path is a directory, not a file: {path}")
    return path


def _write_text(path: Path, text: str, label: str) -> None:
    try:
        if path.parent and str(path.parent) not in ("", "."):
            path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    except OSError as exc:
        raise CliError(
            f"could not write {label} file {path}: {exc.strerror or exc}"
        ) from exc


def _positive_int(value: str) -> int:
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected a whole number, got {value!r}")
    if number < 1:
        raise argparse.ArgumentTypeError(f"expected a number of at least 1, got {number}")
    return number


def _print_json(data: Any) -> None:
    print(json.dumps(to_plain(data), indent=2, sort_keys=True))


# ---------------------------------------------------------------------------
# Packet storage adapters (storage.py behavior is frozen; names are not)
# ---------------------------------------------------------------------------

def load_packet(path_str: str) -> Any:
    path = Path(path_str)
    if not path.exists():
        raise CliError(
            f"task packet not found: {path} "
            "(create one with: ai-builder-reviewer-loop init \"<task>\" --output "
            f"{path})"
        )
    if path.is_dir():
        raise CliError(f"task packet path is a directory, not a file: {path}")

    storage = _import_sibling("storage")
    if storage is not None:
        loader = _first_attr(
            storage, ("load_packet", "load_task_packet", "read_packet", "load")
        )
        if loader is not None:
            try:
                return loader(path)
            except CliError:
                raise
            except Exception as exc:
                raise CliError(f"could not load task packet {path}: {exc}") from exc

    # Fallback: plain JSON, rehydrated through models.TaskPacket if present.
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise CliError(f"task packet {path} is not valid JSON: {exc}") from exc
    except OSError as exc:
        raise CliError(f"could not read task packet {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise CliError(f"task packet {path} must contain a JSON object")
    models = _import_sibling("models")
    packet_cls = getattr(models, "TaskPacket", None) if models else None
    from_dict = getattr(packet_cls, "from_dict", None)
    if callable(from_dict):
        try:
            return from_dict(data)
        except Exception as exc:
            raise CliError(f"task packet {path} does not match the schema: {exc}") from exc
    return data


def save_packet(packet: Any, path_str: str) -> Path:
    path = _check_writable_path(path_str, "output")
    try:
        if str(path.parent) not in ("", "."):
            path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise CliError(f"could not create output directory {path.parent}: {exc}") from exc
    storage = _import_sibling("storage")
    if storage is not None:
        saver = _first_attr(
            storage, ("save_packet", "save_task_packet", "write_packet", "save")
        )
        if saver is not None:
            # Support both save(packet, path) and save(path, packet).
            try:
                params = list(inspect.signature(saver).parameters)
            except (TypeError, ValueError):
                params = []
            try:
                if params and params[0] in ("path", "file", "filepath", "filename", "output"):
                    saver(path, packet)
                else:
                    saver(packet, path)
            except CliError:
                raise
            except Exception as exc:
                raise CliError(f"could not save task packet to {path}: {exc}") from exc
            return path
    # Fallback: atomic-enough plain JSON write via a temp sibling file.
    text = json.dumps(to_plain(packet), indent=2, sort_keys=True) + "\n"
    tmp = path.with_suffix(path.suffix + ".tmp")
    _write_text(tmp, text, "output")
    try:
        tmp.replace(path)
    except OSError as exc:
        raise CliError(f"could not save task packet to {path}: {exc}") from exc
    return path


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------

def _expert_line(expert: Any) -> str:
    expert_id = _get(expert, "id", "expert_id", "slug", default="?")
    name = _get(expert, "name", "title", "role", default="")
    description = _get(expert, "focus", "description", "responsibility", "summary", default="")
    line = f"{expert_id}"
    if name and str(name) != str(expert_id):
        line += f" - {name}"
    if description:
        line += f": {description}"
    return line


def _finding_line(finding: Any) -> str:
    severity = _get(finding, "severity", "level", default="")
    code = _get(finding, "code", "id", "kind", default="")
    message = _get(
        finding, "message", "title", "description", "detail", default=str(finding)
    )
    prefix = "- "
    tags = [str(t) for t in (severity, code) if t]
    if tags:
        prefix += "[" + ", ".join(tags) + "] "
    return prefix + str(message)


def _render_evaluation(evaluation: Any) -> tuple[str, str]:
    """Return (decision, plain-text rendering)."""
    decision = str(_get(evaluation, "decision", "verdict", "outcome", default="")).lower()
    if decision not in _DECISION_EXIT:
        raise CliError(
            f"evaluation returned an unknown decision: {decision!r} "
            "(expected pass, revise, or escalate)"
        )
    lines = [f"Decision: {decision.upper()}"]
    summary = _get(evaluation, "summary", "reason", "rationale", default="")
    if summary:
        lines.append(str(summary))
    findings = _get(evaluation, "findings", "issues", default=[]) or []
    if findings:
        lines.append(f"Findings ({len(findings)}):")
        lines.extend(_finding_line(f) for f in findings)
    else:
        lines.append("Findings: none")
    if decision == "revise":
        lines.append("Next step: builder fixes the findings, then re-run evaluate.")
    elif decision == "escalate":
        lines.append("Next step: human lead decides; do not keep looping.")
    return decision, "\n".join(lines)


def _render_status_fallback(packet: Any) -> str:
    data = to_plain(packet)
    if not isinstance(data, dict):
        return str(data)
    lines = []
    title = data.get("title") or "(untitled task)"
    lines.append(f"Task: {title}")
    goal = data.get("task") or data.get("goal") or data.get("description")
    if goal:
        lines.append(f"Goal: {goal}")
    task_type = data.get("task_type") or data.get("type")
    if task_type:
        lines.append(f"Type: {task_type}")
    state = data.get("state") or data.get("status") or data.get("decision")
    if state:
        lines.append(f"State: {state}")
    iteration = data.get("iteration", data.get("current_iteration"))
    max_iterations = data.get("max_iterations", data.get("iteration_cap"))
    if iteration is not None or max_iterations is not None:
        lines.append(f"Iteration: {iteration} of {max_iterations}")
    if data.get("builder"):
        lines.append(f"Builder: {data['builder']}")
    experts = (
        data.get("reviewers") or data.get("selected_experts")
        or data.get("experts") or data.get("expert_ids")
    )
    if experts:
        rendered = ", ".join(
            str(_get(e, "id", "name", default=e)) for e in experts
        )
        lines.append(f"Reviewers: {rendered}")
    findings = data.get("findings") or []
    if findings:
        lines.append(f"Findings ({len(findings)}):")
        lines.extend(_finding_line(f) for f in findings)
    reason = data.get("escalation_reason")
    if reason:
        lines.append(f"Escalation reason: {reason}")
    return "\n".join(lines)


def _render_report(packet: Any, kind: str) -> Optional[str]:
    """Use report.py if it provides a renderer; None means use fallback."""
    report = _import_sibling("report")
    if report is None:
        return None
    if kind == "html":
        func = _first_attr(
            report,
            ("html_report", "render_html_report", "render_html",
             "format_html_report", "report_html"),
        )
    else:
        func = _first_attr(
            report,
            ("text_report", "render_text_report", "render_text",
             "plain_text_report", "format_text_report", "report_text"),
        )
    if func is None:
        return None
    try:
        result = func(packet)
    except TypeError:
        # Some renderers may take the plain dict instead of the object.
        result = func(to_plain(packet))
    return str(result)


def _render_html_fallback(packet: Any) -> str:
    import html as html_module

    body = html_module.escape(_render_status_fallback(packet))
    title = html_module.escape(str(_get(packet, "title", default="Task packet")))
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        f"<title>{title} - ai-builder-reviewer-loop status</title>\n</head>\n<body>\n"
        f"<h1>{title}</h1>\n<pre>{body}</pre>\n</body>\n</html>\n"
    )


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

def _expert_id(expert: Any) -> str:
    return str(_get(expert, "id", "expert_id", "slug", default=expert))


def _unpack_selection(selection: Any) -> tuple[str, list[str]]:
    """Normalize select_experts() output to (builder_id, reviewer_ids).

    The registry returns ``(builder, reviewers)``; a flat iterable of
    experts is also accepted, with the first expert as builder.
    """
    if selection is None:
        return "", []
    if isinstance(selection, tuple) and len(selection) == 2:
        builder, reviewers = selection
        if isinstance(reviewers, (list, tuple)):
            return _expert_id(builder), [_expert_id(r) for r in reviewers]
    experts = list(selection)
    if not experts:
        return "", []
    return _expert_id(experts[0]), [_expert_id(e) for e in experts[1:]]


def cmd_experts(args: argparse.Namespace) -> int:
    experts_module = _require_sibling("experts")
    list_experts = _first_attr(experts_module, ("list_experts",))
    if list_experts is None:
        raise CliError("experts module does not provide list_experts()")
    try:
        experts = list(list_experts())
    except Exception as exc:
        raise CliError(f"could not list experts: {exc}") from exc
    if args.json:
        _print_json([to_plain(e) for e in experts])
    else:
        print("Expert roles:")
        for expert in experts:
            print(f"  {_expert_line(expert)}")
    return EXIT_OK


def cmd_init(args: argparse.Namespace) -> int:
    task = args.task.strip()
    if not task:
        raise CliError("TASK must not be empty; describe the work to be done")
    title = (args.title or task).strip()
    if not title:
        raise CliError("--title must not be empty")
    task_type = (args.type or "general").strip()
    if not task_type:
        raise CliError("--type must not be empty")
    output = _check_writable_path(args.output, "output")
    if output.exists() and not args.force:
        raise CliError(
            f"output file already exists: {output} "
            "(choose another --output path, or pass --force to replace it)"
        )

    experts_module = _require_sibling("experts")
    select_experts = _first_attr(experts_module, ("select_experts",))
    builder_id = ""
    reviewer_ids: list[str] = []
    if select_experts is not None:
        try:
            selection = select_experts(task_type)
        except Exception as exc:
            raise CliError(
                f"could not select experts for task type {task_type!r}: {exc} "
                "(run 'ai-builder-reviewer-loop experts' to see the registry)"
            ) from exc
        builder_id, reviewer_ids = _unpack_selection(selection)
    selected_ids = ([builder_id] if builder_id else []) + reviewer_ids

    candidates: dict[str, Any] = {
        "title": title,
        "task": task,
        "goal": task,
        "description": task,
        "task_description": task,
        "task_type": task_type,
        "type": task_type,
        "max_iterations": args.max_iterations,
        "builder": builder_id,
        "reviewers": reviewer_ids,
        "selected_experts": selected_ids,
        "experts": selected_ids,
        "expert_ids": selected_ids,
        "constraints": list(getattr(args, "constraint", None) or []),
        "acceptance_criteria": list(getattr(args, "criterion", None) or []),
        "scope_paths": list(getattr(args, "scope", None) or []),
        "protected_paths": list(getattr(args, "protected", None) or []),
        "accountable_human": getattr(args, "accountable_human", "") or "",
        "builder_actor": getattr(args, "builder_actor", "") or "",
        "reviewer_actor": getattr(args, "reviewer_actor", "") or "",
    }

    packet: Any = None
    loop = _import_sibling("loop")
    if loop is not None:
        creator = _first_attr(
            loop, ("create_packet", "create_task_packet", "new_packet", "init_packet")
        )
        if creator is not None:
            try:
                packet = _call_filtered(creator, candidates)
            except Exception as exc:
                raise CliError(f"could not create task packet: {exc}") from exc
    if packet is None:
        models = _import_sibling("models")
        packet_cls = getattr(models, "TaskPacket", None) if models else None
        if packet_cls is not None:
            model_candidates = dict(
                candidates,
                status="pending",
                iteration=1,
                current_iteration=1,
                constraints=[],
                acceptance_criteria=[],
                history=[],
                escalation_reason="",
            )
            try:
                packet = _call_filtered(packet_cls, model_candidates)
            except Exception as exc:
                raise CliError(f"could not create task packet: {exc}") from exc
    if packet is None:
        packet = {
            "title": title,
            "task": task,
            "task_type": task_type,
            "builder": builder_id,
            "reviewers": reviewer_ids,
            "constraints": [],
            "acceptance_criteria": [],
            "max_iterations": args.max_iterations,
            "iteration": 1,
            "status": "pending",
            "history": [],
            "escalation_reason": "",
        }

    saved = save_packet(packet, str(output))
    print(f"Created task packet: {saved}")
    print(f"Title: {title}")
    print(f"Type: {task_type}")
    if builder_id:
        print(f"Builder: {builder_id}")
    if reviewer_ids:
        print(f"Reviewers: {', '.join(reviewer_ids)}")
    print(f"Max iterations: {args.max_iterations}")
    print(f"Next step: ai-builder-reviewer-loop prompt {saved} --role builder")
    return EXIT_OK


def cmd_prompt(args: argparse.Namespace) -> int:
    packet = load_packet(args.packet)
    prompts = _require_sibling("prompts")
    if args.role == "builder":
        if args.diff_file or args.test_output_file:
            print(
                "note: --diff-file/--test-output-file are only used "
                "with --role reviewer; ignoring them",
                file=sys.stderr,
            )
        builder_prompt = _first_attr(prompts, ("builder_prompt",))
        if builder_prompt is None:
            raise CliError("prompts module does not provide builder_prompt(packet)")
        try:
            text = builder_prompt(packet)
        except Exception as exc:
            raise CliError(f"could not build builder prompt: {exc}") from exc
    else:
        reviewer_prompt = _first_attr(prompts, ("reviewer_prompt",))
        if reviewer_prompt is None:
            raise CliError(
                "prompts module does not provide "
                "reviewer_prompt(packet, diff, test_output)"
            )
        diff = _read_text_file(args.diff_file, "diff") if args.diff_file else ""
        test_output = (
            _read_text_file(args.test_output_file, "test output")
            if args.test_output_file
            else ""
        )
        try:
            text = reviewer_prompt(packet, diff=diff, test_output=test_output)
        except TypeError:
            text = reviewer_prompt(packet, diff, test_output)
        except Exception as exc:
            raise CliError(f"could not build reviewer prompt: {exc}") from exc
    text = str(text)
    print(text, end="" if text.endswith("\n") else "\n")
    return EXIT_OK


def _record_evaluation(packet: Any, evaluation: Any, decision: str) -> Any:
    """Record the evaluation on the packet; return the packet to save."""
    loop = _import_sibling("loop")
    if loop is not None:
        recorder = _first_attr(
            loop,
            ("record_evaluation", "apply_evaluation", "record_result",
             "update_packet"),
        )
        if recorder is not None:
            try:
                result = recorder(packet, evaluation)
            except Exception as exc:
                raise CliError(f"could not record evaluation: {exc}") from exc
            # Adopt the return value only if it looks like a packet;
            # a recorder may instead return a decision/status and
            # mutate the packet in place.
            if result is not None and _looks_like_packet(result):
                return result
            return packet
    # Fallback bookkeeping, mirroring the models.py status vocabulary:
    # pass -> passed, revise -> revise, escalate -> escalated.
    status = {"pass": "passed", "revise": "revise", "escalate": "escalated"}[decision]
    plain_eval = to_plain(evaluation)
    summary = ""
    if isinstance(plain_eval, dict):
        summary = str(plain_eval.get("summary") or "")
    if isinstance(packet, dict):
        packet.setdefault("history", []).append(plain_eval)
        packet["status"] = status
        if decision == "revise":
            packet["iteration"] = int(packet.get("iteration", 1)) + 1
        if decision == "escalate":
            packet["escalation_reason"] = (
                summary or "evaluation escalated to the human lead"
            )
    else:
        history = getattr(packet, "history", None)
        if isinstance(history, list):
            history.append(plain_eval)
        if hasattr(packet, "status"):
            packet.status = status
        if decision == "revise" and isinstance(
            getattr(packet, "iteration", None), int
        ):
            packet.iteration += 1
        if decision == "escalate" and hasattr(packet, "escalation_reason"):
            packet.escalation_reason = (
                summary or "evaluation escalated to the human lead"
            )
    return packet


def _looks_like_packet(value: Any) -> bool:
    if isinstance(value, dict):
        return any(k in value for k in ("title", "task", "status", "history"))
    return any(
        hasattr(value, name) for name in ("title", "task", "status", "history")
    ) and not hasattr(value, "decision")


def cmd_evaluate(args: argparse.Namespace) -> int:
    if args.packet and (args.iteration is not None or args.max_iterations is not None):
        raise CliError(
            "the packet is authoritative for iteration limits; "
            "--iteration/--max-iterations cannot override a packet"
        )
    packet = load_packet(args.packet) if args.packet else None
    diff = _read_text_file(args.diff_file, "diff") if args.diff_file else ""
    test_output = (
        _read_text_file(args.test_output_file, "test output")
        if args.test_output_file
        else ""
    )

    iteration = args.iteration
    if iteration is None:
        iteration = _get(packet, "iteration", "current_iteration", "attempt", default=1)
    max_iterations = args.max_iterations
    if max_iterations is None:
        max_iterations = _get(
            packet, "max_iterations", "iteration_cap", "max_attempts", default=3
        )
    try:
        iteration = int(iteration)
        max_iterations = int(max_iterations)
    except (TypeError, ValueError) as exc:
        raise CliError(
            f"packet iteration values must be whole numbers "
            f"(got iteration={iteration!r}, max_iterations={max_iterations!r})"
        ) from exc
    if iteration < 1 or max_iterations < 1:
        raise CliError("iteration and max iterations must be at least 1")

    verdicts: list[Any] = []
    for verdict_path in getattr(args, "reviewer_verdict", None) or []:
        raw = _read_text_file(verdict_path, "reviewer verdict")
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise CliError(f"reviewer verdict {verdict_path} is not JSON: {exc}") from exc
        verdicts.extend(parsed if isinstance(parsed, list) else [parsed])

    builder_actor = getattr(args, "builder_actor", "") or str(
        _get(packet, "builder_actor", default="") or ""
    )
    reviewer_actor = getattr(args, "reviewer_actor", "") or str(
        _get(packet, "reviewer_actor", default="") or ""
    )
    rubric = _require_sibling("rubric")
    evaluate = _first_attr(rubric, ("evaluate",))
    if evaluate is None:
        raise CliError("rubric module does not provide evaluate(...)")
    try:
        evaluation = _call_filtered(
            evaluate,
            {
                "diff": diff,
                "test_output": test_output,
                "iteration": iteration,
                "max_iterations": max_iterations,
                "ambiguity": bool(args.ambiguity),
                "high_risk": bool(args.high_risk),
                "scope_paths": list(_get(packet, "scope_paths", default=[]) or []),
                "protected_paths": list(
                    _get(packet, "protected_paths", default=[]) or []
                ),
                "builder_actor": builder_actor,
                "reviewer_actor": reviewer_actor,
                "reviewer_verdicts": verdicts,
                "require_review": bool(getattr(args, "require_review", False)),
                "test_exit_code": getattr(args, "test_exit_code", None),
            },
        )
    except Exception as exc:
        raise CliError(f"evaluation failed: {exc}") from exc

    decision, rendered = _render_evaluation(evaluation)

    if packet is not None and args.packet:
        # Bind the recorded decision to the exact evidence judged.
        plain = to_plain(evaluation)
        if isinstance(plain, dict) and not isinstance(packet, dict):
            try:
                from .provenance import RUBRIC_VERSION, evidence_manifest

                plain["evidence"] = evidence_manifest(
                    diff,
                    test_output,
                    builder_actor=builder_actor,
                    reviewer_actor=reviewer_actor,
                    base_ref=getattr(args, "base_ref", "") or "",
                    head_ref=getattr(args, "head_ref", "") or "",
                    test_command=getattr(args, "test_command", "") or "",
                    test_exit_code=getattr(args, "test_exit_code", None),
                )
                plain["rubric_version"] = RUBRIC_VERSION
                if verdicts:
                    plain["reviewer_verdicts"] = verdicts
            except Exception:
                pass
            evaluation = plain
        updated = _record_evaluation(packet, evaluation, decision)
        save_packet(updated, args.packet)
        # The lifecycle can escalate a rubric revision (for example, repeated findings).
        # Report the actual recorded decision, not the preliminary rubric decision.
        history = _get(updated, "history", default=[])
        if history:
            recorded = to_plain(history[-1])
            if isinstance(recorded, dict):
                evaluation = dict(recorded)
                if evaluation.get("original_decision") and evaluation.get("escalation_reason"):
                    evaluation["summary"] = evaluation["escalation_reason"]
                decision, rendered = _render_evaluation(evaluation)

    if args.json:
        data = to_plain(evaluation)
        if isinstance(data, dict):
            data = dict(data, decision=decision, exit_code=_DECISION_EXIT[decision])
        _print_json(data)
    else:
        print(rendered)
    return _DECISION_EXIT[decision]


_DEMO_DIFF = """diff --git a/tests/test_login.py b/tests/test_login.py
--- a/tests/test_login.py
+++ b/tests/test_login.py
@@ -1,3 +1,4 @@
+@pytest.mark.skip(reason="login is broken")
 def test_login_redirects_to_dashboard():
     assert login_redirect() == "/dashboard"
"""

_DEMO_TEST_OUTPUT = """FAILED tests/test_login.py::test_login_redirects_to_dashboard
1 failed in 0.12s
"""


def cmd_demo(args: argparse.Namespace) -> int:
    """Run the built-in skipped-test example through the reviewer gate."""
    rubric = _require_sibling("rubric")
    evaluate = _first_attr(rubric, ("evaluate",))
    if evaluate is None:
        raise CliError("rubric module does not provide evaluate(...)")
    try:
        evaluation = evaluate(
            diff=_DEMO_DIFF,
            test_output=_DEMO_TEST_OUTPUT,
            iteration=1,
            max_iterations=3,
            ambiguity=False,
            high_risk=False,
        )
    except Exception as exc:
        raise CliError(f"demo evaluation failed: {exc}") from exc

    decision, rendered = _render_evaluation(evaluation)
    if args.json:
        data = to_plain(evaluation)
        if isinstance(data, dict):
            data = dict(
                data,
                demo="skipped-test",
                decision=decision,
                exit_code=_DECISION_EXIT[decision],
            )
        _print_json(data)
    else:
        print("Demo: the builder skipped a failing login test instead of fixing it.")
        print("The reviewer checks the diff and test output, not the builder summary.")
        print()
        print(rendered)
    return _DECISION_EXIT[decision]


def cmd_status(args: argparse.Namespace) -> int:
    packet = load_packet(args.packet)

    html_path: Optional[Path] = None
    if args.html:
        html_path = _check_writable_path(args.html, "HTML report")
        html_text = _render_report(packet, "html")
        if html_text is None:
            html_text = _render_html_fallback(packet)
        if not html_text.endswith("\n"):
            html_text += "\n"
        _write_text(html_path, html_text, "HTML report")

    if args.json:
        _print_json(packet)
        if html_path is not None:
            print(f"HTML report: {html_path}", file=sys.stderr)
    else:
        text = _render_report(packet, "text")
        if text is None:
            text = _render_status_fallback(packet)
        print(text, end="" if text.endswith("\n") else "\n")
        if html_path is not None:
            print(f"HTML report: {html_path}")
    # Status is a read: success means "shown", whatever the packet state.
    # The pass/revise/escalate exit codes belong to `evaluate`.
    return EXIT_OK


def cmd_decide(args: argparse.Namespace) -> int:
    packet = load_packet(args.packet)
    loop = _require_sibling("loop")
    recorder = _first_attr(loop, ("record_decision",))
    if recorder is None:
        raise CliError("loop module does not provide record_decision(...)")
    try:
        updated = recorder(
            packet,
            args.kind,
            by=args.by,
            reason=args.reason or "",
            scope=args.scope or "",
            expires_at=args.expires_at or "",
        )
    except Exception as exc:
        raise CliError(f"could not record decision: {exc}") from exc
    save_packet(updated, args.packet)
    print(f"Recorded human decision: {args.kind} by {args.by}")
    print(f"Packet status: {_get(updated, 'status', default='')}")
    return EXIT_OK


def cmd_verify(args: argparse.Namespace) -> int:
    raw = _read_text_file(args.packet, "packet")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise CliError(f"packet is not valid JSON: {exc}") from exc
    from .provenance import verify_packet

    problems = verify_packet(data)
    if args.json:
        _print_json({"ok": not problems, "problems": problems})
    elif problems:
        print("Packet verification FAILED:")
        for problem in problems:
            print(f"- {problem}")
    else:
        print("Packet verification passed: schema, evidence hashes, and "
              "history chain check out.")
    return EXIT_OK if not problems else EXIT_REVISE


def cmd_validate(args: argparse.Namespace) -> int:
    packet = load_packet(args.packet)
    data = to_plain(packet)
    problems: list[str] = []
    if isinstance(data, dict):
        if not data.get("title"):
            problems.append("missing title")
        if not data.get("task"):
            problems.append("missing task")
        if data.get("builder") and data.get("builder") in (data.get("reviewers") or []):
            problems.append("builder is also listed as a reviewer")
    if args.json:
        _print_json({"ok": not problems, "problems": problems})
    elif problems:
        print("Packet is not valid:")
        for problem in problems:
            print(f"- {problem}")
    else:
        print("Packet is valid.")
    return EXIT_OK if not problems else EXIT_USAGE


# ---------------------------------------------------------------------------
# Parser / entry point
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ai-builder-reviewer-loop",
        description=(
            "Run a builder, reviewer-panel, fix loop with evidence-based "
            "gates. The tool prepares evidence; a human lead makes the "
            "final call."
        ),
        epilog=_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--version", action="version", version="ai-builder-reviewer-loop 0.2.0"
    )
    subparsers = parser.add_subparsers(dest="command", metavar="COMMAND")

    p_experts = subparsers.add_parser(
        "experts", help="list the expert roles in the registry"
    )
    p_experts.add_argument(
        "--json", action="store_true", help="print the registry as JSON"
    )
    p_experts.set_defaults(func=cmd_experts)

    p_init = subparsers.add_parser(
        "init", help="create a task packet for a piece of work"
    )
    p_init.add_argument("task", metavar="TASK", help="what needs to be done")
    p_init.add_argument("--title", metavar="TITLE", help="short title (default: TASK)")
    p_init.add_argument(
        "--type",
        metavar="TYPE",
        default="general",
        help=(
            "task type used to select a builder and reviewer panel "
            "(default: general). Supported types include: architecture, "
            "bugfix, ci-cd, cli, coding, dashboard, data, documentation, "
            "feature, github, observability, orchestration, packaging, "
            "performance, prompts, reliability, release, review, security, "
            "storage, testing. An expert id (see 'experts') also works; "
            "unknown types use the general coding panel."
        ),
    )
    p_init.add_argument(
        "--output",
        metavar="PATH",
        default="task-packet.json",
        help="where to write the packet JSON (default: task-packet.json)",
    )
    p_init.add_argument(
        "--max-iterations",
        metavar="N",
        type=_positive_int,
        default=3,
        help="builder/reviewer rounds before escalating (default: 3)",
    )
    p_init.add_argument("--constraint", action="append", metavar="TEXT",
                        help="constraint for the builder (repeatable)")
    p_init.add_argument("--criterion", action="append", metavar="TEXT",
                        help="acceptance criterion (repeatable)")
    p_init.add_argument("--scope", action="append", metavar="PATH",
                        help="in-scope path prefix (repeatable)")
    p_init.add_argument("--protected", action="append", metavar="PATH",
                        help="protected path prefix; changes escalate (repeatable)")
    p_init.add_argument("--accountable-human", metavar="NAME",
                        help="human accountable for the final decision")
    p_init.add_argument("--builder-actor", metavar="ID",
                        help="builder agent/human identity")
    p_init.add_argument("--reviewer-actor", metavar="ID",
                        help="reviewer agent/human identity")
    p_init.add_argument(
        "--force",
        action="store_true",
        help="replace the output file if it already exists",
    )
    p_init.set_defaults(func=cmd_init)

    p_prompt = subparsers.add_parser(
        "prompt", help="print the builder or reviewer prompt for a packet"
    )
    p_prompt.add_argument("packet", metavar="PACKET", help="task packet JSON path")
    p_prompt.add_argument(
        "--role",
        required=True,
        choices=("builder", "reviewer"),
        help="which prompt to print",
    )
    p_prompt.add_argument(
        "--diff-file",
        metavar="PATH",
        help="diff file to include in the reviewer prompt ('-' for stdin)",
    )
    p_prompt.add_argument(
        "--test-output-file",
        metavar="PATH",
        help="test output file to include in the reviewer prompt ('-' for stdin)",
    )
    p_prompt.set_defaults(func=cmd_prompt)

    p_evaluate = subparsers.add_parser(
        "evaluate",
        help="judge a diff and test output: pass, revise, or escalate",
    )
    p_evaluate.add_argument(
        "--packet",
        metavar="PATH",
        help="task packet JSON; iteration limits are read from it and the "
        "evaluation is recorded back into it",
    )
    p_evaluate.add_argument(
        "--diff-file", metavar="PATH", help="diff to judge ('-' for stdin)"
    )
    p_evaluate.add_argument(
        "--test-output-file",
        metavar="PATH",
        help="test output to judge ('-' for stdin)",
    )
    p_evaluate.add_argument(
        "--ambiguity",
        action="store_true",
        help="the task or evidence is ambiguous; escalate to the human lead",
    )
    p_evaluate.add_argument(
        "--high-risk",
        action="store_true",
        help="the change is high risk; escalate to the human lead",
    )
    p_evaluate.add_argument(
        "--iteration",
        metavar="N",
        type=_positive_int,
        help="current iteration (default: from packet, else 1)",
    )
    p_evaluate.add_argument(
        "--max-iterations",
        metavar="N",
        type=_positive_int,
        help="iteration cap (default: from packet, else 3)",
    )
    p_evaluate.add_argument("--builder-actor", metavar="ID",
                            help="builder agent/human identity")
    p_evaluate.add_argument("--reviewer-actor", metavar="ID",
                            help="reviewer agent/human identity")
    p_evaluate.add_argument("--reviewer-verdict", action="append", metavar="PATH",
                            help="structured reviewer verdict JSON (repeatable)")
    p_evaluate.add_argument("--require-review", action="store_true",
                            help="require a named independent verdict bound to the evidence hashes")
    p_evaluate.add_argument("--base-ref", metavar="REF", help="base commit/ref")
    p_evaluate.add_argument("--head-ref", metavar="REF", help="head commit/ref")
    p_evaluate.add_argument("--test-command", metavar="CMD",
                            help="exact test command that produced the output")
    p_evaluate.add_argument("--test-exit-code", type=int, metavar="N",
                            help="exit code of the test command")
    p_evaluate.add_argument(
        "--json", action="store_true", help="print the evaluation as JSON"
    )
    p_evaluate.set_defaults(func=cmd_evaluate)

    p_demo = subparsers.add_parser(
        "demo",
        help="run the built-in skipped-test example through the reviewer gate",
    )
    p_demo.add_argument(
        "--json", action="store_true", help="print the demo evaluation as JSON"
    )
    p_demo.set_defaults(func=cmd_demo)

    p_status = subparsers.add_parser(
        "status", help="show the state of a task packet"
    )
    p_status.add_argument("packet", metavar="PACKET", help="task packet JSON path")
    p_status.add_argument(
        "--json", action="store_true", help="print the packet as JSON"
    )
    p_status.add_argument(
        "--html",
        metavar="PATH",
        help="also write an accessible HTML status report to PATH",
    )
    p_status.set_defaults(func=cmd_status)

    p_decide = subparsers.add_parser(
        "decide", help="record a human decision: approve, reject, waive, or resume"
    )
    p_decide.add_argument("packet", metavar="PACKET", help="task packet JSON path")
    p_decide.add_argument("kind", choices=("approve", "reject", "waive", "resume"))
    p_decide.add_argument("--by", required=True, metavar="NAME",
                          help="human making the decision")
    p_decide.add_argument("--reason", metavar="TEXT", help="why")
    p_decide.add_argument("--scope", metavar="TEXT", help="waiver scope")
    p_decide.add_argument("--expires-at", metavar="ISO", help="waiver expiry")
    p_decide.set_defaults(func=cmd_decide)

    p_verify = subparsers.add_parser(
        "verify", help="verify packet schema, evidence hashes, and history chain"
    )
    p_verify.add_argument("packet", metavar="PACKET", help="task packet JSON path")
    p_verify.add_argument("--json", action="store_true", help="print result as JSON")
    p_verify.set_defaults(func=cmd_verify)

    p_validate = subparsers.add_parser(
        "validate", help="validate a task packet's required fields"
    )
    p_validate.add_argument("packet", metavar="PACKET", help="task packet JSON path")
    p_validate.add_argument("--json", action="store_true", help="print result as JSON")
    p_validate.set_defaults(func=cmd_validate)

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    func = getattr(args, "func", None)
    if func is None:
        parser.print_help(sys.stderr)
        print(
            "\nerror: a command is required "
            "(experts, init, prompt, evaluate, demo, status, decide, verify, or validate)",
            file=sys.stderr,
        )
        return EXIT_USAGE
    try:
        return int(func(args))
    except CliError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except BrokenPipeError:
        return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
