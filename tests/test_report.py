"""Tests for ai_builder_reviewer_loop.report (text + accessible HTML reports)."""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ai_builder_reviewer_loop.report import render_html, render_text  # noqa: E402


@dataclass
class Finding:
    severity: str
    message: str
    category: str = ""


@dataclass
class Packet:
    id: str = "task-1"
    goal: str = "Add a parser"
    status: str = "escalate"
    builder: str = "builder-expert"
    reviewers: list = field(default_factory=lambda: ["qa-expert", "security-expert"])
    iteration: int = 3
    max_iterations: int = 3
    findings: list = field(
        default_factory=lambda: [
            Finding("high", "Skipped failing test", "test-integrity")
        ]
    )
    history: list = field(
        default_factory=lambda: [
            {"iteration": 1, "decision": "revise", "summary": "Test skipped"},
            {"iteration": 3, "decision": "escalate", "summary": "Cap reached"},
        ]
    )
    escalation_reason: str = "Iteration cap reached"


def test_text_is_summary_first_with_all_required_fields():
    text = render_text(Packet())
    lines = text.splitlines()
    # Summary (status) appears before findings/history detail.
    assert text.index("Status:") < text.index("Findings")
    assert text.index("Status:") < text.index("History")
    assert "Status: ! ESCALATED" in text
    assert "Builder: builder-expert" in text
    assert "Reviewers: qa-expert, security-expert" in text
    assert "Iteration: 3 of 3" in text
    assert "Escalation reason: Iteration cap reached" in text
    assert "[HIGH] Skipped failing test" in text
    assert "category: test-integrity" in text
    assert "Iteration 1 — ✗ REVISE — Test skipped" in text
    assert lines[0].startswith("AI builder-reviewer loop report")


def test_text_accepts_dict_and_explicit_empty_states():
    text = render_text(
        {"goal": "Ship it", "state": "pass", "iteration": 1,
         "max_iterations": 3}
    )
    assert "Status: ✓ PASS" in text
    assert "Escalation reason: none" in text
    assert "Findings (0):" in text and "None recorded." in text
    assert "No history recorded." in text
    assert "Reviewers: none recorded" in text


def test_text_preserves_unknown_status_and_missing_iteration():
    text = render_text({"status": "awaiting-human"})
    assert "Status: ? AWAITING-HUMAN" in text
    assert "Iteration: not recorded" in text


def test_html_is_semantic_static_and_js_free():
    page = render_html(Packet())
    assert page.startswith("<!DOCTYPE html>")
    assert '<html lang="en">' in page
    assert "<title>AI builder-reviewer loop report — task-1 — ESCALATED</title>" in page
    assert page.count("<h1>") == 1
    assert "<header>" in page and "<main>" in page and "<footer>" in page
    assert "<caption>Task packet summary</caption>" in page
    assert '<th scope="row">Status</th>' in page
    assert '<th scope="row">Builder</th>' in page
    assert "<ul>" in page and "<ol>" in page
    assert "<script" not in page.lower()
    assert "http://" not in page and "https://" not in page  # no external refs


def test_html_status_in_text_not_color_only():
    page = render_html(Packet(status="pass", escalation_reason=""))
    # Label + symbol text present, with a class as decoration only.
    assert "✓ PASS" in page
    assert 'class="status status-pass"' in page
    assert "Escalation reason" in page and ">None<" in page


def test_html_escapes_packet_values():
    evil = Packet(
        goal='<script>alert("x")</script>',
        builder="<b>builder</b>",
        escalation_reason='"><img src=x onerror=alert(1)>',
        findings=[Finding("high", "<script>alert(1)</script>")],
    )
    page = render_html(evil)
    assert "<script>alert" not in page
    assert "&lt;script&gt;" in page
    assert "<img" not in page
    assert "&lt;b&gt;builder&lt;/b&gt;" in page


def test_html_accessible_contrast_and_motion_preferences():
    page = render_html(Packet())
    # AA-contrast pairs documented in report.py are present in the CSS.
    assert "color: #1a1a1a" in page and "background: #ffffff" in page
    assert "prefers-reduced-motion" in page
    assert "prefers-color-scheme: dark" in page
    assert ":focus-visible" in page


def test_html_empty_findings_and_history_are_explicit():
    page = render_html({"status": "pending"})
    assert "… PENDING" in page
    assert "Findings (0)" in page and "None recorded." in page
    assert "History (0)" in page and "No history recorded." in page


import unittest


class ReportTests(unittest.TestCase):
    def test_text_is_summary_first_with_all_required_fields(self):
        test_text_is_summary_first_with_all_required_fields()

    def test_text_accepts_dict_and_explicit_empty_states(self):
        test_text_accepts_dict_and_explicit_empty_states()

    def test_text_preserves_unknown_status_and_missing_iteration(self):
        test_text_preserves_unknown_status_and_missing_iteration()

    def test_html_is_semantic_static_and_js_free(self):
        test_html_is_semantic_static_and_js_free()

    def test_html_status_in_text_not_color_only(self):
        test_html_status_in_text_not_color_only()

    def test_html_escapes_packet_values(self):
        test_html_escapes_packet_values()

    def test_html_accessible_contrast_and_motion_preferences(self):
        test_html_accessible_contrast_and_motion_preferences()

    def test_html_empty_findings_and_history_are_explicit(self):
        test_html_empty_findings_and_history_are_explicit()

    def test_latest_history_findings_are_shown_in_status(self):
        text = render_text(
            {
                "status": "revise",
                "history": [
                    {
                        "iteration": 1,
                        "decision": "revise",
                        "summary": "Needs work",
                        "findings": [
                            {
                                "severity": "high",
                                "message": "Skipped failing test",
                                "category": "added-skip-marker",
                            }
                        ],
                    }
                ],
            }
        )
        self.assertIn("Findings (1):", text)
        self.assertIn("[HIGH] Skipped failing test", text)


if __name__ == "__main__":
    unittest.main()
