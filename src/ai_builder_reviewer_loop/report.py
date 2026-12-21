"""Plain-text and accessible HTML run reports for a task packet.

The report is a consumer only: it renders packet state, it never changes it.
Both renderers accept a ``TaskPacket``-like object, a mapping (for example the
result of ``TaskPacket.to_dict()``), or any object with matching attributes,
so the report stays usable while the packet schema evolves.

Accessibility notes for the HTML report:
- Static and JavaScript-free; no external resources.
- Semantic landmarks, one ``<h1>``, headings in order, a captioned table
  with ``scope`` attributes, and lists for findings/history.
- Status is always conveyed in text (label plus symbol), never color alone.
- All packet-derived values are HTML-escaped.
- Text/background color pairs meet WCAG 2.2 AA contrast (>= 4.5:1).
"""

from __future__ import annotations

import html
from collections.abc import Mapping, Sequence
from typing import Any

__all__ = ["render_text", "render_html"]


# --------------------------------------------------------------------------
# Packet normalization (duck-typed; tolerant of schema field-name variants)
# --------------------------------------------------------------------------

_MISSING = object()


def _get(obj: Any, *names: str, default: Any = None) -> Any:
    """Return the first present, non-None field among ``names``."""
    if obj is None:
        return default
    # Prefer an explicit to_dict() mapping for dataclass-like packets, but
    # fall back to attributes if it does not carry the requested field.
    sources: list[Any] = [obj]
    to_dict = getattr(obj, "to_dict", None)
    if callable(to_dict) and not isinstance(obj, Mapping):
        try:
            as_dict = to_dict()
        except Exception:
            as_dict = None
        if isinstance(as_dict, Mapping):
            sources.append(as_dict)
    for source in sources:
        for name in names:
            if isinstance(source, Mapping):
                value = source.get(name, _MISSING)
            else:
                value = getattr(source, name, _MISSING)
            if value is not _MISSING and value is not None:
                return value
    return default


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
        return [value]
    return list(value)


def _display(value: Any) -> str:
    """Human-readable label for a person/role/expert/finding value."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    # Expert-like objects: prefer a readable name, keep the id visible.
    name = _get(value, "name", "title", "label")
    ident = _get(value, "id", "expert_id", "role")
    if name and ident and str(name) != str(ident):
        return f"{name} ({ident})"
    if name or ident:
        return str(name or ident)
    return str(value)


# Status label + symbol. Text carries the meaning; color is decoration only.
_STATUS_LABELS: dict[str, tuple[str, str]] = {
    "pass": ("PASS", "✓"),
    "passed": ("PASS", "✓"),
    "approved": ("PASS", "✓"),
    "done": ("DONE", "✓"),
    "complete": ("DONE", "✓"),
    "completed": ("DONE", "✓"),
    "revise": ("REVISE", "✗"),
    "rejected": ("REVISE", "✗"),
    "fail": ("FAILED", "✗"),
    "failed": ("FAILED", "✗"),
    "escalate": ("ESCALATED", "!"),
    "escalated": ("ESCALATED", "!"),
    "blocked": ("BLOCKED", "!"),
    "pending": ("PENDING", "…"),
    "queued": ("QUEUED", "…"),
    "running": ("RUNNING", "…"),
    "in_progress": ("IN PROGRESS", "…"),
    "review": ("IN REVIEW", "…"),
    "in_review": ("IN REVIEW", "…"),
    "not_run": ("NOT RUN", "–"),
    "skipped": ("SKIPPED", "–"),
}


def _status(packet: Any) -> tuple[str, str]:
    raw = _get(packet, "status", "state", "decision", default="unknown")
    key = str(raw).strip().lower().replace("-", "_").replace(" ", "_")
    if key in _STATUS_LABELS:
        return _STATUS_LABELS[key]
    # Preserve unknown statuses verbatim (upper-cased) rather than guessing.
    return (str(raw).strip().upper() or "UNKNOWN", "?")


def _normalized(packet: Any) -> dict[str, Any]:
    label, symbol = _status(packet)
    iteration = _get(packet, "iteration", "current_iteration", "attempt")
    max_iterations = _get(
        packet, "max_iterations", "iteration_cap", "max_attempts"
    )
    findings = _as_list(_get(packet, "findings", default=[]))
    history = _as_list(
        _get(packet, "history", "evaluations", "iterations", default=[])
    )
    if not findings and history:
        # Task packets record findings on each history entry rather than at
        # the top level. Show the latest evaluation's findings in status.
        findings = _as_list(_get(history[-1], "findings", default=[]))
    return {
        "id": _get(packet, "id", "task_id", "packet_id"),
        "title": _get(packet, "title", "name"),
        "goal": _get(packet, "goal", "objective", "description", "task"),
        "status_label": label,
        "status_symbol": symbol,
        "builder": _get(packet, "builder", "builder_expert", "author"),
        "reviewers": _as_list(
            _get(
                packet,
                "reviewers",
                "reviewer_panel",
                "selected_experts",
                "experts",
                default=[],
            )
        ),
        "iteration": iteration,
        "max_iterations": max_iterations,
        "constraints": _as_list(_get(packet, "constraints", default=[])),
        "findings": findings,
        "history": history,
        "escalation_reason": _get(
            packet, "escalation_reason", "escalation", "escalated_because"
        ),
    }


def _iteration_text(data: dict[str, Any]) -> str:
    iteration, cap = data["iteration"], data["max_iterations"]
    if iteration is None and cap is None:
        return "not recorded"
    if cap is None:
        return str(iteration)
    if iteration is None:
        return f"not recorded of {cap}"
    return f"{iteration} of {cap}"


def _finding_parts(finding: Any) -> tuple[str, str, str]:
    """Return (severity, message, detail) for a finding-like value."""
    if isinstance(finding, str):
        return ("", finding, "")
    severity = _get(finding, "severity", "level", default="")
    message = _get(
        finding, "message", "title", "description", "summary", "detail",
        default="",
    )
    if not message:
        message = _display(finding)
    detail_bits = []
    for field in ("category", "code", "location", "file", "path", "evidence"):
        value = _get(finding, field)
        if value:
            detail_bits.append(f"{field}: {value}")
    return (str(severity), str(message), "; ".join(detail_bits))


def _history_parts(entry: Any) -> str:
    if isinstance(entry, str):
        return entry
    bits = []
    iteration = _get(entry, "iteration", "attempt")
    if iteration is not None:
        bits.append(f"Iteration {iteration}")
    decision = _get(entry, "decision", "status", "state", "outcome")
    if decision:
        label, symbol = _STATUS_LABELS.get(
            str(decision).strip().lower().replace("-", "_").replace(" ", "_"),
            (str(decision).upper(), ""),
        )
        bits.append(f"{symbol} {label}".strip())
    summary = _get(entry, "summary", "message", "reason", "note", "notes")
    if summary:
        bits.append(str(summary))
    findings = _as_list(_get(entry, "findings", default=[]))
    if findings:
        bits.append(f"{len(findings)} finding(s)")
    return " — ".join(bits) if bits else _display(entry)


# --------------------------------------------------------------------------
# Plain-text report (summary first)
# --------------------------------------------------------------------------


def render_text(packet: Any) -> str:
    """Render a summary-first plain-text report for ``packet``."""
    data = _normalized(packet)
    heading = "AI builder-reviewer loop report"
    if data["id"]:
        heading += f" — {data['id']}"

    lines: list[str] = [heading, "=" * len(heading), ""]
    lines.append(f"Status: {data['status_symbol']} {data['status_label']}")
    if data["title"]:
        lines.append(f"Title: {data['title']}")
    if data["goal"]:
        lines.append(f"Goal: {data['goal']}")
    lines.append(f"Builder: {_display(data['builder']) or 'not recorded'}")
    reviewers = [_display(r) for r in data["reviewers"] if _display(r)]
    lines.append(
        "Reviewers: " + (", ".join(reviewers) if reviewers else "none recorded")
    )
    lines.append(f"Iteration: {_iteration_text(data)}")
    lines.append(
        "Escalation reason: "
        + (str(data["escalation_reason"]) if data["escalation_reason"] else "none")
    )

    if data["constraints"]:
        lines += ["", "Constraints:"]
        lines += [f"- {_display(c)}" for c in data["constraints"]]

    lines += ["", f"Findings ({len(data['findings'])}):"]
    if data["findings"]:
        for finding in data["findings"]:
            severity, message, detail = _finding_parts(finding)
            prefix = f"[{severity.upper()}] " if severity else ""
            lines.append(f"- {prefix}{message}")
            if detail:
                lines.append(f"  {detail}")
    else:
        lines.append("- None recorded.")

    lines += ["", f"History ({len(data['history'])}):"]
    if data["history"]:
        lines += [f"- {_history_parts(entry)}" for entry in data["history"]]
    else:
        lines.append("- No history recorded.")

    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------
# Accessible static HTML report (no JavaScript, no external resources)
# --------------------------------------------------------------------------

# Contrast (WCAG 2.2 AA, >= 4.5:1 for text):
#   body text #1a1a1a on #ffffff  (~17.4:1)
#   muted     #3d3d3d on #ffffff  (~10.9:1)
#   link      #0645ad on #ffffff  (~8.5:1)
#   PASS      #0b3d1e on #e2f2e6  (~10.5:1)
#   REVISE/FAILED #5c0a0a on #fbe4e4 (~10.8:1)
#   ESCALATED/BLOCKED #4d2c00 on #fdeecd (~10.2:1)
#   other     #1a1a1a on #ececec  (~14.7:1)
_CSS = """
body { font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  color: #1a1a1a; background: #ffffff; line-height: 1.5;
  max-width: 60rem; margin: 0 auto; padding: 1rem; }
a { color: #0645ad; }
a:focus-visible { outline: 3px solid #0645ad; outline-offset: 2px; }
table { border-collapse: collapse; margin: 1rem 0; }
caption { text-align: left; font-weight: 700; padding-bottom: 0.5rem; }
th, td { border: 1px solid #595959; padding: 0.4rem 0.8rem;
  text-align: left; vertical-align: top; }
th[scope="row"] { background: #f2f2f2; }
.status { display: inline-block; font-weight: 700; border: 2px solid;
  border-radius: 0.25rem; padding: 0.1rem 0.5rem; }
.status-pass, .status-done { color: #0b3d1e; background: #e2f2e6;
  border-color: #0b3d1e; }
.status-revise, .status-failed { color: #5c0a0a; background: #fbe4e4;
  border-color: #5c0a0a; }
.status-escalated, .status-blocked { color: #4d2c00; background: #fdeecd;
  border-color: #4d2c00; }
.status-other { color: #1a1a1a; background: #ececec; border-color: #1a1a1a; }
.muted { color: #3d3d3d; }
@media (prefers-color-scheme: dark) {
  body { color: #f2f2f2; background: #141414; }
  a { color: #9ec1ff; }
  a:focus-visible { outline-color: #9ec1ff; }
  th, td { border-color: #b3b3b3; }
  th[scope="row"] { background: #2b2b2b; }
  .muted { color: #d6d6d6; }
  .status-pass, .status-done { color: #c9f0d4; background: #123d22;
    border-color: #c9f0d4; }
  .status-revise, .status-failed { color: #ffd7d7; background: #4d1010;
    border-color: #ffd7d7; }
  .status-escalated, .status-blocked { color: #ffe3b3; background: #4d3200;
    border-color: #ffe3b3; }
  .status-other { color: #f2f2f2; background: #2b2b2b; border-color: #f2f2f2; }
}
@media (prefers-reduced-motion: reduce) {
  * { animation: none !important; transition: none !important; }
}
""".strip()

_STATUS_CLASS = {
    "PASS": "status-pass",
    "DONE": "status-done",
    "REVISE": "status-revise",
    "FAILED": "status-failed",
    "ESCALATED": "status-escalated",
    "BLOCKED": "status-blocked",
}


def _esc(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def render_html(packet: Any) -> str:
    """Render a static, JavaScript-free, accessible HTML report."""
    data = _normalized(packet)
    status_text = f"{data['status_symbol']} {data['status_label']}"
    title_bits = ["AI builder-reviewer loop report"]
    if data["id"]:
        title_bits.append(str(data["id"]))
    title_bits.append(data["status_label"])
    page_title = " — ".join(title_bits)

    reviewers = [_display(r) for r in data["reviewers"] if _display(r)]
    summary_rows = [
        ("Status", None),  # rendered specially below
        ("Title", data["title"]),
        ("Goal", data["goal"]),
        ("Builder", _display(data["builder"]) or "Not recorded"),
        ("Reviewers", ", ".join(reviewers) if reviewers else "None recorded"),
        ("Iteration", _iteration_text(data)),
        (
            "Escalation reason",
            str(data["escalation_reason"])
            if data["escalation_reason"]
            else "None",
        ),
    ]
    rows_html = []
    for label, value in summary_rows:
        if label == "Status":
            css_class = _STATUS_CLASS.get(
                data["status_label"], "status-other"
            )
            cell = (
                f'<span class="status {css_class}">'
                f"{_esc(status_text)}</span>"
            )
        elif value is None:
            continue  # omit absent optional rows (title/goal)
        else:
            cell = _esc(value)
        rows_html.append(
            f'      <tr><th scope="row">{_esc(label)}</th>'
            f"<td>{cell}</td></tr>"
        )

    if data["constraints"]:
        constraints_html = (
            '    <section aria-labelledby="constraints-heading">\n'
            '      <h2 id="constraints-heading">Constraints</h2>\n'
            "      <ul>\n"
            + "\n".join(
                f"        <li>{_esc(_display(c))}</li>"
                for c in data["constraints"]
            )
            + "\n      </ul>\n    </section>\n"
        )
    else:
        constraints_html = ""

    if data["findings"]:
        finding_items = []
        for finding in data["findings"]:
            severity, message, detail = _finding_parts(finding)
            item = ""
            if severity:
                item += f"<strong>[{_esc(severity.upper())}]</strong> "
            item += _esc(message)
            if detail:
                item += f'<br><span class="muted">{_esc(detail)}</span>'
            finding_items.append(f"        <li>{item}</li>")
        findings_html = "      <ul>\n" + "\n".join(finding_items) + "\n      </ul>"
    else:
        findings_html = "      <p>None recorded.</p>"

    if data["history"]:
        history_html = (
            "      <ol>\n"
            + "\n".join(
                f"        <li>{_esc(_history_parts(entry))}</li>"
                for entry in data["history"]
            )
            + "\n      </ol>"
        )
    else:
        history_html = "      <p>No history recorded.</p>"

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{_esc(page_title)}</title>
  <style>
{_CSS}
  </style>
</head>
<body>
  <header>
    <h1>AI builder-reviewer loop report</h1>
    <p>Status: <span class="status {_STATUS_CLASS.get(data["status_label"], "status-other")}">{_esc(status_text)}</span></p>
  </header>
  <main>
    <section aria-labelledby="summary-heading">
      <h2 id="summary-heading">Summary</h2>
      <table>
        <caption>Task packet summary</caption>
        <tbody>
{chr(10).join(rows_html)}
        </tbody>
      </table>
    </section>
{constraints_html}    <section aria-labelledby="findings-heading">
      <h2 id="findings-heading">Findings ({len(data["findings"])})</h2>
{findings_html}
    </section>
    <section aria-labelledby="history-heading">
      <h2 id="history-heading">History ({len(data["history"])})</h2>
{history_html}
    </section>
  </main>
  <footer>
    <p class="muted">Generated locally by ai-builder-reviewer-loop. This report
    records packet state; it does not approve, merge, or publish work.</p>
  </footer>
</body>
</html>
"""
