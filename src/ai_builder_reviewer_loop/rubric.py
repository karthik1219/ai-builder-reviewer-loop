"""Evidence-based review rubric for one builder iteration.

``evaluate()`` reads a diff and captured test output, collects findings from
the integrity detectors, and returns an :class:`~ai_builder_reviewer_loop.models.Evaluation`
with one of three decisions:

- ``pass`` -- a non-empty diff and non-empty test output were provided,
  with no blocking or major findings and no failing-test evidence.
  Missing evidence is a finding, not a pass.
- ``revise`` -- blocking/major findings (including missing-evidence
  findings) or failing tests before the iteration cap; the work returns
  to the builder with the findings.
- ``escalate`` -- ambiguity or high risk needs a human decision, the work
  still has not passed at the iteration cap, or the iteration is beyond
  the cap (clean work exactly at the cap may still pass).

The full rubric, including severity normalization and scoring, is documented
in ``skill/rubric.md`` and must stay in sync with this module. This module
only judges evidence it is given; it does not merge, publish, or approve
its own work.
"""

from __future__ import annotations

import inspect
import hashlib
import re
from typing import Any, Iterable

from .guardrails import GUARDRAIL_ESCALATE_CODES, detect_guardrail_issues
from .integrity import detect_test_integrity_issues, detect_test_output_issues
from .models import Evaluation, Finding

__all__ = ["evaluate"]

# Normalized severities, most to least severe. Detector findings may use
# several vocabularies (blocking/major/minor, high/medium/low, S0-S3, P0-P3);
# they are folded into these four buckets before any decision is made.
_SEVERITY_ALIASES: dict[str, str] = {
    "blocking": "blocking",
    "blocker": "blocking",
    "critical": "blocking",
    "fatal": "blocking",
    "s0": "blocking",
    "p0": "blocking",
    "major": "major",
    "high": "major",
    "error": "major",
    "s1": "major",
    "p1": "major",
    "minor": "minor",
    "medium": "minor",
    "moderate": "minor",
    "warning": "minor",
    "warn": "minor",
    "s2": "minor",
    "p2": "minor",
    "info": "info",
    "nit": "info",
    "low": "info",
    "trivial": "info",
    "s3": "info",
    "p3": "info",
}

_SEVERITY_RANK = {"info": 0, "minor": 1, "major": 2, "blocking": 3}
_SEVERITY_DEDUCTION = {"blocking": 40, "major": 25, "minor": 10, "info": 2}

# Failing-test evidence patterns. Counts must be non-zero so that a green
# summary such as "5 passed, 0 failed" never counts as a failure.
_FAILING_COUNT_RE = re.compile(
    r"\b([1-9]\d*)\s+(?:failed|failures?|errors?)\b", re.IGNORECASE
)
_FAILING_KWARG_RE = re.compile(r"\b(?:failures|errors)=([1-9]\d*)\b", re.IGNORECASE)
_FAILING_MARKER_RE = re.compile(
    r"(?m)^[ \t]*(?:FAILED\b|FAIL:|--- FAIL\b)"
    r"|test result:\s*FAILED\b"
    r"|\bAssertionError\b"
    r"|Traceback \(most recent call last\)",
    re.IGNORECASE,
)


def evaluate(
    diff: str = "",
    test_output: str = "",
    iteration: int = 1,
    max_iterations: int = 3,
    ambiguity: bool = False,
    high_risk: bool = False,
    scope_paths: Iterable[str] = (),
    protected_paths: Iterable[str] = (),
    builder_actor: str = "",
    reviewer_actor: str = "",
    reviewer_verdicts: Iterable[Any] = (),
    require_review: bool = False,
    test_exit_code: int | None = None,
) -> Evaluation:
    """Judge one builder iteration and return an ``Evaluation``.

    Args:
        diff: Unified diff text for this iteration. Empty or
            whitespace-only text is missing evidence and produces a
            major finding; it can never pass.
        test_output: Captured test-runner output for this iteration.
            Empty or whitespace-only text is missing evidence and
            produces a major finding; it can never pass.
        iteration: Current iteration, starting at 1. An iteration beyond
            ``max_iterations`` always escalates, even when the work is
            clean; clean work exactly at the cap may still pass.
        max_iterations: Iteration cap for the loop.
        ambiguity: Requirements are unclear; a human must decide.
        high_risk: The change is high risk; a human must decide.

    Raises:
        ValueError: If ``iteration`` or ``max_iterations`` is not an
            integer of at least 1.
        TypeError: If ``diff`` or ``test_output`` is not text.
    """
    _validate_iteration("iteration", iteration)
    _validate_iteration("max_iterations", max_iterations)
    diff_text = _as_text("diff", diff)
    output_text = _as_text("test_output", test_output)
    ambiguity = bool(ambiguity)
    high_risk = bool(high_risk)

    missing_diff = not diff_text.strip()
    missing_output = not output_text.strip()
    beyond_cap = iteration > max_iterations

    # Missing evidence is a finding, not a pass: an empty diff leaves
    # nothing to review, and empty test output is no evidence tests ran.
    # Each missing input is its own major finding with a stable code.
    graded: list[tuple[Any, str]] = [
        (finding, "major")
        for finding in _missing_evidence_findings(missing_diff, missing_output)
    ]
    if test_exit_code is not None:
        if type(test_exit_code) is not int:
            raise TypeError("test_exit_code must be an integer or None")
        if test_exit_code != 0:
            graded.append((Finding(
                severity="major", code="test-command-failed",
                message=f"The test command exited with code {test_exit_code}, even if output looks successful.",
                evidence=f"exit code {test_exit_code}",
            ), "major"))
    if beyond_cap:
        graded.append((_cap_breach_finding(iteration, max_iterations), "major"))

    # Diff test-integrity findings (skipped/deleted/weakened tests and the
    # like) count as at least major: weakening tests to get a green run is
    # never a minor issue, whatever severity label the detector used.
    graded += [
        (finding, _normalized_severity(finding, minimum="major"))
        for finding in _as_finding_list(detect_test_integrity_issues(diff_text))
    ]
    graded += [
        (finding, _normalized_severity(finding))
        for finding in _as_finding_list(detect_test_output_issues(output_text))
    ]
    # Guardrails: protected paths, secrets, out-of-scope edits. Risk is
    # derived from the diff, not self-declared by the builder.
    graded += [
        (finding, _normalized_severity(finding, minimum="major"))
        for finding in detect_guardrail_issues(
            diff_text,
            scope_paths=tuple(scope_paths or ()),
            protected_paths=tuple(protected_paths or ()),
        )
    ]
    # Positive pass evidence: non-empty output with no recognizable
    # pass signal is not evidence tests passed.
    if not missing_output and not _has_positive_pass_evidence(output_text, strict=require_review):
        graded.append(
            (
                Finding(
                    severity="major",
                    code="no-positive-pass-evidence",
                    message=(
                        "Test output contains no recognizable pass signal "
                        "(passed/OK/BUILD SUCCESS/test result: ok). "
                        "Unverifiable output cannot pass."
                    ),
                    evidence="no pass pattern matched",
                ),
                "major",
            )
        )
    deselected = re.search(r"\b([1-9]\d*)\s+deselected\b", output_text, re.I)
    if deselected:
        graded.append(
            (
                Finding(
                    severity="major",
                    code="test-deselected",
                    message=(
                        f"{deselected.group(1)} test(s) deselected in test "
                        "output; deselection hides tests from the run."
                    ),
                    evidence=deselected.group(0),
                ),
                "major",
            )
        )
    # Separation of duties: the same actor cannot build and review.
    if builder_actor and reviewer_actor and builder_actor == reviewer_actor:
        graded.append(
            (
                Finding(
                    severity="critical",
                    code="self-review",
                    message=(
                        f"Builder and reviewer are the same actor "
                        f"({builder_actor!r}); independent review is required."
                    ),
                    evidence=str(builder_actor),
                ),
                "blocking",
            )
        )
    # Optional strict mode binds a named reviewer verdict to this evidence.
    # Actor names and hashes are supplied by the caller and do not authenticate actors.
    reviewer_verdicts = list(reviewer_verdicts or ())
    if require_review:
        expected_diff = hashlib.sha256(diff_text.encode("utf-8")).hexdigest()
        expected_output = hashlib.sha256(output_text.encode("utf-8")).hexdigest()
        valid_identity = bool(builder_actor.strip() and reviewer_actor.strip()
                              and builder_actor.strip() != reviewer_actor.strip())
        bound_verdict = any(
            isinstance(v, dict)
            and isinstance(v.get("reviewer"), str)
            and v["reviewer"].strip() == reviewer_actor.strip()
            and str(v.get("decision", "")).strip().lower() in ("pass", "revise", "escalate")
            and v.get("diff_sha256") == expected_diff
            and v.get("test_output_sha256") == expected_output
            and _valid_reviewer_findings(v)
            for v in reviewer_verdicts
        )
        if not valid_identity or not bound_verdict:
            graded.append((Finding(
                severity="major", code="required-review-missing",
                message=("Strict review requires distinct named builder and reviewer actors "
                         "and a structured reviewer verdict matching the diff and test-output hashes."),
            ), "major"))

    # Structured reviewer verdicts: most severe wins; a reviewer
    # revise/escalate can never be overridden by a clean deterministic run.
    verdict_decisions: list[str] = []
    for verdict in reviewer_verdicts or ():
        if isinstance(verdict, dict):
            if not _valid_reviewer_findings(verdict):
                graded.append((Finding(
                    severity="major", code="malformed-reviewer-findings",
                    message="Reviewer findings must be an array of well-formed finding objects with recognized severity.",
                ), "major"))
            decision_value = str(verdict.get("decision", "")).strip().lower()
            reviewer_name = str(verdict.get("reviewer", "reviewer"))
            for item in (verdict.get("findings", []) if isinstance(verdict.get("findings", []), list) else []):
                if isinstance(item, dict) and item.get("code") and item.get("message"):
                    graded.append(
                        (
                            Finding(
                                severity=str(item.get("severity", "major")),
                                code=str(item["code"]),
                                message=str(item["message"]),
                                evidence=str(item.get("evidence", "")),
                            ),
                            _normalized_severity(
                                Finding(
                                    severity=str(item.get("severity", "major")),
                                    code=str(item["code"]),
                                    message=str(item["message"]),
                                )
                            ),
                        )
                    )
        else:
            decision_value = str(verdict).strip().lower()
            reviewer_name = "reviewer"
        if decision_value in ("pass", "revise", "escalate"):
            verdict_decisions.append(decision_value)
        else:
            graded.append(
                (
                    Finding(
                        severity="major",
                        code="unparseable-reviewer-verdict",
                        message=(
                            f"Reviewer verdict from {reviewer_name!r} is not "
                            "pass/revise/escalate; unparseable verdicts never pass."
                        ),
                        evidence=decision_value[:80],
                    ),
                    "major",
                )
            )
    graded = _dedupe(graded)
    findings = [finding for finding, _ in graded]

    counts = {severity: 0 for severity in _SEVERITY_RANK}
    for _, severity in graded:
        counts[severity] += 1

    failing_tests = _has_failing_test_evidence(output_text)
    has_blocking_or_major = counts["blocking"] > 0 or counts["major"] > 0
    at_cap = iteration >= max_iterations

    # Decision rules, in order; the first matching rule wins. See
    # skill/rubric.md for the same rules in prose. Beyond the cap always
    # escalates, even for clean work; exactly at the cap, clean work may
    # still pass and only unresolved findings/failures escalate.
    guardrail_escalate = any(
        str(getattr(finding, "code", "")) in GUARDRAIL_ESCALATE_CODES
        for finding, _ in graded
    )
    if beyond_cap:
        decision = "escalate"
        reason = "iteration_cap_exceeded"
    elif guardrail_escalate or "escalate" in verdict_decisions:
        decision = "escalate"
        reason = "guardrail_or_reviewer_escalation"
    elif ambiguity or high_risk:
        decision = "escalate"
        reason = "human_decision"
    elif at_cap and (has_blocking_or_major or failing_tests or "revise" in verdict_decisions):
        decision = "escalate"
        reason = "iteration_cap"
    elif has_blocking_or_major or failing_tests or "revise" in verdict_decisions:
        decision = "revise"
        reason = "findings_or_failing_tests"
    else:
        decision = "pass"
        reason = "clean"

    score = _score(counts, failing_tests, ambiguity, high_risk)
    summary = _summary(
        decision=decision,
        reason=reason,
        counts=counts,
        failing_tests=failing_tests,
        iteration=iteration,
        max_iterations=max_iterations,
        ambiguity=ambiguity,
        high_risk=high_risk,
        missing_diff=missing_diff,
        missing_output=missing_output,
        beyond_cap=beyond_cap,
        test_exit_code=test_exit_code,
    )
    return _make_evaluation(
        decision=decision,
        score=score,
        summary=summary,
        findings=findings,
        iteration=iteration,
        max_iterations=max_iterations,
        ambiguity=ambiguity,
        high_risk=high_risk,
        failing_tests=failing_tests,
        reason=reason,
    )


_POSITIVE_PASS_RE = re.compile(
    r"\b[1-9]\d*\s+passed\b"
    r"|\bOK\b"
    r"|BUILD (?:SUCCESS|SUCCESSFUL)"
    r"|test result:\s*ok"
    r"|Tests run:\s*[1-9]\d*,\s*Failures:\s*0"
    r"|\ball tests passed\b"
    r"|^PASS\b"
    r"|\b[1-9]\d*\s+passing\b",
    re.IGNORECASE | re.MULTILINE,
)


_STRICT_PASS_RE = re.compile(
    r"^\s*=*\s*[1-9]\d*\s+(?:passed|passing)\b"
    r"|^\s*Tests:\s*(?:[^\n]*,\s*)?[1-9]\d* passed\b"
    r"|^\s*test result:\s*ok\.\s*[1-9]\d* passed\b"
    r"|^\s*(?:\[INFO\]\s*)?Tests run:\s*[1-9]\d*,\s*Failures:\s*0"
    r"|^ok\s+\S+\s+\d+(?:\.\d+)?s\s*$"
    r"|^\s*PASS\s+\S+",
    re.IGNORECASE | re.MULTILINE,
)
_UNITTEST_PASS_RE = re.compile(r"^Ran [1-9]\d* tests? in [^\n]+\n\s*OK\s*$", re.MULTILINE)


def _has_positive_pass_evidence(test_output: str, *, strict: bool = False) -> bool:
    if strict:
        return bool(_STRICT_PASS_RE.search(test_output) or _UNITTEST_PASS_RE.search(test_output))
    return bool(_POSITIVE_PASS_RE.search(test_output or ""))


def _valid_reviewer_findings(verdict: dict) -> bool:
    findings = verdict.get("findings", [])
    return isinstance(findings, list) and all(
        isinstance(item, dict)
        and all(isinstance(item.get(key), str) and item[key].strip() for key in ("code", "message"))
        and isinstance(item.get("severity", "major"), str)
        and item.get("severity", "major").strip().lower() in _SEVERITY_ALIASES
        and isinstance(item.get("evidence", ""), str)
        for item in findings
    )


def _missing_evidence_findings(
    missing_diff: bool, missing_output: bool
) -> list[Finding]:
    """Major findings for each missing input; missing evidence never passes."""
    findings: list[Finding] = []
    if missing_diff:
        findings.append(
            Finding(
                severity="major",
                code="missing-diff-evidence",
                message=(
                    "Missing evidence: the diff is empty, so there is no "
                    "change to review. Provide the builder's diff."
                ),
                evidence="diff is empty or whitespace only",
            )
        )
    if missing_output:
        findings.append(
            Finding(
                severity="major",
                code="missing-test-output-evidence",
                message=(
                    "Missing evidence: the test output is empty, so there "
                    "is no evidence tests were run. Provide captured "
                    "test output."
                ),
                evidence="test_output is empty or whitespace only",
            )
        )
    return findings


def _cap_breach_finding(iteration: int, max_iterations: int) -> Finding:
    """Major finding making an iteration-cap breach explicit in the record."""
    return Finding(
        severity="major",
        code="iteration-cap-exceeded",
        message=(
            f"Iteration cap exceeded: iteration {iteration} is beyond the "
            f"maximum of {max_iterations} iteration(s). A human lead must "
            "decide before more work is reviewed."
        ),
        evidence=(
            f"iteration={iteration} exceeds max_iterations={max_iterations}"
        ),
    )


def _validate_iteration(name: str, value: Any) -> None:
    # bool is a subclass of int; True/False are not iteration numbers.
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be an integer of at least 1, got {value!r}")


def _as_text(name: str, value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if not isinstance(value, str):
        raise TypeError(f"{name} must be text, got {type(value).__name__}")
    return value


def _as_finding_list(result: Any) -> list[Any]:
    if result is None:
        return []
    if isinstance(result, (str, bytes, dict)) or not isinstance(result, Iterable):
        return [result]
    return list(result)


def _finding_value(finding: Any, *names: str) -> Any:
    for name in names:
        if isinstance(finding, dict):
            if finding.get(name) is not None:
                return finding[name]
        elif getattr(finding, name, None) is not None:
            return getattr(finding, name)
    return None


def _normalized_severity(finding: Any, minimum: str | None = None) -> str:
    if _finding_value(finding, "blocking") is True:
        severity = "blocking"
    else:
        raw = _finding_value(finding, "severity", "level")
        # Severity may be an Enum; prefer its value, then its name.
        raw = getattr(raw, "value", raw)
        key = str(raw).strip().lower() if raw is not None else ""
        # Unknown or missing severities are minor: visible in the report,
        # but not enough on their own to block a pass.
        severity = _SEVERITY_ALIASES.get(key, "minor")
    if minimum is not None and _SEVERITY_RANK[severity] < _SEVERITY_RANK[minimum]:
        severity = minimum
    return severity


def _dedupe(graded: list[tuple[Any, str]]) -> list[tuple[Any, str]]:
    seen: set[tuple[Any, ...]] = set()
    unique: list[tuple[Any, str]] = []
    for finding, severity in graded:
        key = (
            severity,
            _finding_value(finding, "category", "code", "rule", "kind"),
            _finding_value(finding, "message", "title", "detail", "description"),
            _finding_value(finding, "path", "file", "filename"),
            _finding_value(finding, "line", "line_start", "lineno"),
            _finding_value(finding, "evidence", "snippet", "context"),
        )
        if all(part is None for part in key[1:]):
            key = (severity, repr(finding))
        try:
            hash(key)
        except TypeError:
            key = (severity, repr(finding))
        if key in seen:
            continue
        seen.add(key)
        unique.append((finding, severity))
    return unique


def _has_failing_test_evidence(test_output: str) -> bool:
    """True if the output itself shows failing or erroring tests.

    This scan is independent of the integrity detectors so a failing run
    cannot pass just because a detector missed its output format. Empty
    output is handled separately as a missing-evidence major finding.
    """
    if not test_output.strip():
        return False
    return bool(
        _FAILING_COUNT_RE.search(test_output)
        or _FAILING_KWARG_RE.search(test_output)
        or _FAILING_MARKER_RE.search(test_output)
    )


def _score(
    counts: dict[str, int],
    failing_tests: bool,
    ambiguity: bool,
    high_risk: bool,
) -> int:
    """Readiness score, 0-100. The decision rules, not the score, decide."""
    score = 100
    for severity, count in counts.items():
        score -= _SEVERITY_DEDUCTION[severity] * count
    # Failing tests already explained by a blocking/major finding are not
    # deducted twice.
    if failing_tests and counts["blocking"] == 0 and counts["major"] == 0:
        score -= 25
    if ambiguity:
        score -= 15
    if high_risk:
        score -= 15
    return max(0, min(100, score))


def _summary(
    *,
    decision: str,
    reason: str,
    counts: dict[str, int],
    failing_tests: bool,
    iteration: int,
    max_iterations: int,
    ambiguity: bool,
    high_risk: bool,
    missing_diff: bool = False,
    missing_output: bool = False,
    beyond_cap: bool = False,
    test_exit_code: int | None = None,
) -> str:
    if missing_output:
        failing_phrase = (
            "no test output was provided, so there is no evidence "
            "tests were run"
        )
    elif test_exit_code is not None and test_exit_code != 0:
        failing_phrase = f"the test command exited with code {test_exit_code}"
    elif failing_tests:
        failing_phrase = "the test output contains failing-test evidence"
    else:
        failing_phrase = (
            "no failing-test evidence was found in the provided test output"
        )
    evidence = (
        f"Found {counts['blocking']} blocking, {counts['major']} major, "
        f"{counts['minor']} minor, and {counts['info']} info finding(s); "
        f"{failing_phrase}."
    )
    missing = []
    if missing_diff:
        missing.append("the diff is empty")
    if missing_output:
        missing.append("the test output is empty")
    if missing:
        evidence += f" Missing evidence: {' and '.join(missing)}."
    # Never describe a beyond-cap iteration as "iteration X of Y", which
    # would claim it is within the cap.
    if beyond_cap:
        position = (
            f"iteration {iteration}, beyond the iteration cap of "
            f"{max_iterations}"
        )
    else:
        position = f"iteration {iteration} of {max_iterations}"
    if decision == "pass":
        outcome = (
            f"Passing at {position}; this is evidence for the human lead, "
            "not a merge approval."
        )
    elif decision == "revise":
        outcome = f"Returning the work to the builder for revision at {position}."
    elif reason == "iteration_cap_exceeded":
        outcome = (
            f"Escalating to the human lead because iteration {iteration} "
            f"exceeds the iteration cap of {max_iterations}."
        )
        flags = []
        if ambiguity:
            flags.append("ambiguity was also flagged")
        if high_risk:
            flags.append("the change was also flagged high risk")
        if flags:
            outcome += f" {' and '.join(flags).capitalize()}."
    elif reason == "guardrail_or_reviewer_escalation":
        outcome = f"Escalating to the human lead at {position} due to a guardrail or reviewer decision."
    elif reason == "human_decision":
        flags = []
        if ambiguity:
            flags.append("ambiguity was flagged")
        if high_risk:
            flags.append("the change was flagged high risk")
        outcome = (
            f"Escalating to the human lead at {position} because "
            f"{' and '.join(flags)}."
        )
    else:  # escalate at the iteration cap
        outcome = (
            f"Escalating to the human lead because the work has not passed "
            f"at {position}, the iteration cap."
        )
    return f"{evidence} {outcome}"


def _make_evaluation(
    *,
    decision: str,
    score: int,
    summary: str,
    findings: list[Any],
    iteration: int,
    max_iterations: int,
    ambiguity: bool,
    high_risk: bool,
    failing_tests: bool,
    reason: str,
) -> Evaluation:
    """Build ``models.Evaluation`` from the rubric's results.

    The canonical field names are tried first. If the model uses different
    names, fields are matched by alias so the rubric keeps working against
    the persisted-state contract in ``models.py``.
    """
    canonical = {
        "decision": decision,
        "score": score,
        "summary": summary,
        "findings": findings,
        "iteration": iteration,
        "max_iterations": max_iterations,
    }
    try:
        return Evaluation(**canonical)
    except TypeError:
        pass

    values: dict[str, Any] = {
        **canonical,
        "verdict": decision,
        "outcome": decision,
        "status": decision,
        "readiness_score": score,
        "message": summary,
        "rationale": summary,
        "reason": summary,
        "escalation_reason": summary if decision == "escalate" else None,
        "reasons": [summary],
        "issues": findings,
        "attempt": iteration,
        "round": iteration,
        "max_attempts": max_iterations,
        "iteration_cap": max_iterations,
        "cap": max_iterations,
        "ambiguity": ambiguity,
        "ambiguous": ambiguity,
        "high_risk": high_risk,
        "failing_tests": failing_tests,
        "has_failing_tests": failing_tests,
        "passed": decision == "pass",
        "escalated": decision == "escalate",
        "decision_reason": reason,
    }

    parameters = inspect.signature(Evaluation).parameters
    accepts_kwargs = any(
        parameter.kind is inspect.Parameter.VAR_KEYWORD
        for parameter in parameters.values()
    )
    if accepts_kwargs:
        return Evaluation(**canonical)

    kwargs: dict[str, Any] = {}
    for name, parameter in parameters.items():
        if parameter.kind in (
            inspect.Parameter.VAR_POSITIONAL,
            inspect.Parameter.VAR_KEYWORD,
        ):
            continue
        if name in values:
            kwargs[name] = values[name]
        elif parameter.default is inspect.Parameter.empty:
            kwargs[name] = _default_for(parameter)
    return Evaluation(**kwargs)


def _default_for(parameter: inspect.Parameter) -> Any:
    annotation = str(parameter.annotation).lower()
    if "bool" in annotation:
        return False
    if "int" in annotation:
        return 0
    if "float" in annotation:
        return 0.0
    if "list" in annotation or "sequence" in annotation or "tuple" in annotation:
        return []
    if "dict" in annotation or "mapping" in annotation:
        return {}
    if "str" in annotation:
        return ""
    return None
