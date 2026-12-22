"""Test-integrity detection for ai-builder-reviewer-loop.

The builder in the loop is an untrusted author: it can make a red suite look
green by skipping, deleting, or weakening tests instead of fixing code.
These detectors turn that shortcut into structured ``Finding`` evidence for
the reviewer/rubric. They are deliberately conservative heuristics over a
unified diff and over test-runner output -- they flag for review, they do
not prove intent, and a human can accept a flagged change with a reason
(e.g. a legitimately obsolete test).

Design rules:
- Only *added* lines can introduce a skip/xfail/disabled marker. Removing a
  skip marker is good and is never flagged.
- A marker added to a different test is flagged even if an identical marker
  was removed elsewhere in the same diff; only a purely removed marker is
  ignored.
- Documentation files and comment-only lines are not scanned for markers.
- Evidence snippets are truncated and secret-redacted before they are
  stored in a finding.
- Empty test output yields no findings here; "no evidence supplied" is the
  rubric's call, while explicit "no tests ran" output is flagged.
"""

from __future__ import annotations

import hashlib
import inspect
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, fields, is_dataclass

try:  # Normal path: models is owned by the data/storage expert.
    from .models import Finding
except Exception:  # pragma: no cover - standalone use before models lands

    @dataclass
    class Finding:  # type: ignore[no-redef]
        """Fallback with the same shape integrity findings are built with."""

        code: str
        severity: str
        message: str
        evidence: str = ""
        file: str = ""
        line: int | None = None

        def to_dict(self) -> dict:
            return {
                "code": self.code,
                "severity": self.severity,
                "message": self.message,
                "evidence": self.evidence,
                "file": self.file,
                "line": self.line,
            }


__all__ = ["detect_test_integrity_issues", "detect_test_output_issues"]

# --------------------------------------------------------------------------
# Finding construction (tolerant of the exact models.Finding field names)
# --------------------------------------------------------------------------

_SECRET_RE = re.compile(
    r"(?i)(ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9_-]{16,}"
    r"|AKIA[0-9A-Z]{16}|xox[baprs]-[A-Za-z0-9-]{10,}|Bearer\s+\S+"
    r"|(?:api[_-]?key|token|secret|password)\s*[:=]\s*\S+)"
)


def _redact(text: str, limit: int = 200) -> str:
    cleaned = _SECRET_RE.sub("[REDACTED]", text.strip())
    return cleaned[:limit]


def _make_finding(
    code: str, message: str, evidence: str = "", file: str = "", line: int | None = None
) -> Finding:
    """Build a models.Finding, mapping onto whatever fields it declares."""
    values: dict[str, object] = {
        "code": code,
        "rule_id": code,
        "rule": code,
        "category": code,
        "kind": code,
        "severity": "high",
        "level": "high",
        "message": message,
        "title": message,
        "summary": message,
        "description": message,
        "detail": message,
        "evidence": _redact(evidence),
        "snippet": _redact(evidence),
        "context": _redact(evidence),
        "file": file,
        "path": file,
        "filename": file,
        "location": f"{file}:{line}" if file and line else file,
        "line": line,
        "line_number": line,
        "lineno": line,
        "blocking": True,
        "source": "integrity",
    }
    if is_dataclass(Finding):
        names = [f.name for f in fields(Finding)]
    else:
        try:
            names = list(inspect.signature(Finding).parameters)
        except (TypeError, ValueError):
            names = []
    if not names:
        return Finding(code, "high", message)  # type: ignore[call-arg]
    kwargs: dict[str, object] = {}
    for name in names:
        if name in values:
            kwargs[name] = values[name]
        elif name == "id":
            digest = hashlib.sha256(f"{code}|{file}|{line}|{evidence}".encode()).hexdigest()
            kwargs[name] = f"integrity-{digest[:12]}"
    # models.Finding has no file/line fields; keep location in evidence.
    if file and not ({"file", "path", "filename", "location"} & set(names)):
        location = f"{file}:{line}" if line else file
        for key in ("evidence", "snippet", "context"):
            if key in kwargs:
                kwargs[key] = f"{location}: {kwargs[key]}" if kwargs[key] else location
                break
    # If the model has nowhere to put the stable code, keep it in the message.
    if not ({"code", "rule_id", "rule", "category", "kind"} & set(names)):
        for key in ("message", "title", "summary", "description", "detail"):
            if key in kwargs:
                kwargs[key] = f"[{code}] {message}"
                break
    return Finding(**kwargs)  # type: ignore[arg-type]


# --------------------------------------------------------------------------
# Diff parsing
# --------------------------------------------------------------------------


@dataclass
class _DiffLine:
    kind: str  # "add" | "remove" | "context"
    text: str
    file: str
    new_line: int | None
    old_line: int | None
    hunk: int


_DOC_SUFFIXES = (".md", ".rst", ".txt", ".adoc")
_TEST_PATH_RE = re.compile(
    r"(^|[/_.-])(tests?|specs?|__tests__)([/_.-]|$)|(^|/)test_[^/]+$|_test\.[^/]+$"
    r"|\.(test|spec)\.[^/]+$|Test\.java$|Tests\.java$|Test\.kt$",
    re.IGNORECASE,
)
_HUNK_RE = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def _is_test_path(path: str) -> bool:
    return bool(path) and bool(_TEST_PATH_RE.search(path))


def _parse_diff(diff: str) -> tuple[list[_DiffLine], list[str]]:
    """Return (content lines, deleted file paths) from a unified diff."""
    lines: list[_DiffLine] = []
    deleted_files: list[str] = []
    current_file = ""
    old_file = ""
    pending_deleted = False
    new_no: int | None = None
    old_no: int | None = None
    hunk = 0

    for raw in diff.splitlines():
        if raw.startswith("diff --git "):
            current_file = ""
            old_file = ""
            pending_deleted = False
            parts = raw.split()
            if len(parts) >= 4:
                old_file = parts[2].removeprefix("a/")
                current_file = parts[3].removeprefix("b/")
            continue
        if raw.startswith("deleted file mode"):
            pending_deleted = True
            continue
        if raw.startswith("--- "):
            target = raw[4:].strip().removeprefix("a/")
            if target != "/dev/null":
                old_file = target
            continue
        if raw.startswith("+++ "):
            target = raw[4:].strip().removeprefix("b/")
            if target == "/dev/null":
                if old_file:
                    deleted_files.append(old_file)
                current_file = old_file
            else:
                current_file = target
            continue
        if pending_deleted and old_file and old_file not in deleted_files:
            deleted_files.append(old_file)
            pending_deleted = False
        match = _HUNK_RE.match(raw)
        if match:
            old_no, new_no = int(match.group(1)), int(match.group(2))
            hunk += 1
            continue
        if raw.startswith("+"):
            lines.append(_DiffLine("add", raw[1:], current_file, new_no, None, hunk))
            if new_no is not None:
                new_no += 1
        elif raw.startswith("-"):
            lines.append(
                _DiffLine("remove", raw[1:], current_file or old_file, None, old_no, hunk)
            )
            if old_no is not None:
                old_no += 1
        elif raw.startswith(" ") or raw == "":
            lines.append(_DiffLine("context", raw[1:], current_file, new_no, old_no, hunk))
            if new_no is not None:
                new_no += 1
            if old_no is not None:
                old_no += 1
        # Other lines (index, rename from/to, Binary files differ) are ignored.
    if pending_deleted and old_file and old_file not in deleted_files:
        deleted_files.append(old_file)
    return lines, deleted_files


def _is_comment_or_doc(line: _DiffLine) -> bool:
    if line.file.lower().endswith(_DOC_SUFFIXES):
        return True
    stripped = line.text.strip()
    return stripped.startswith(("#", "//", "/*", "*", "--"))


# --------------------------------------------------------------------------
# Marker / pattern tables
# --------------------------------------------------------------------------

# Each pattern is anchored to how the marker is actually written (annotation,
# decorator, or statement) so that strings/regexes *mentioning* a marker --
# including this file -- are not flagged.
_SKIP_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    # pytest
    ("pytest skip/xfail marker", re.compile(
        r"^\s*@(?:pytest\.mark|mark)\.(skip|skipif|xfail)\b")),
    ("pytest skip/xfail call", re.compile(
        r"^\s*(?:pytest\.(skip|xfail)\s*\(|raise\s+pytest\.skip\b)")),
    ("pytest module-level skip/xfail marker", re.compile(
        r"^\s*pytestmark\s*=\s*(?:\[\s*)?pytest\.mark\.(skip|skipif|xfail)\b")),
    ("pytest conditional skip/xfail call", re.compile(
        r"^\s*if\s+[^:]+:\s*pytest\.(skip|xfail)\s*\(")),
    # unittest
    ("unittest skip marker", re.compile(
        r"^\s*@(?:unittest\.)?(skip|skipIf|skipUnless)\b")),
    ("unittest skip call", re.compile(
        r"^\s*(?:self\.skipTest\s*\(|raise\s+unittest\.SkipTest\b)")),
    # JUnit / TestNG / NUnit
    ("JUnit/TestNG disabled marker", re.compile(
        r"^\s*@(Disabled|Ignore)\b")),
    ("TestNG disabled test", re.compile(
        r"@Test\s*\([^)]*\benabled\s*=\s*false\b")),
    ("JUnit assumption that always skips", re.compile(
        r"^\s*(?:Assumptions\.)?assumeTrue\s*\(\s*false\s*\)")),
    ("TestNG SkipException", re.compile(
        r"^\s*throw\s+new\s+SkipException\s*\(")),
    ("NUnit ignore/skip", re.compile(
        r"^\s*\[(Ignore|Explicit)\b|^\s*\[(?:Test|Fact)\s*\([^)]*Skip\s*=")),
    # Jest / Vitest / Mocha (skip and focused-only, which skips the rest)
    ("JS test skip/only", re.compile(
        r"^\s*(?:it|test|describe|context)\.(skip|only|todo)\s*\(")),
    ("JS x-prefixed test", re.compile(
        r"^\s*(?:xit|xtest|xdescribe|xcontext)\s*\(")),
    # Go / RSpec
    ("Go test skip", re.compile(r"^\s*[A-Za-z_]\w*\.Skip(?:Now|f)?\s*\(")),
    ("RSpec skip/pending", re.compile(
        r"^\s*(?:xit|xdescribe|xcontext)\b|^\s*(?:skip|pending)\s*(?:\(|['\"])")),
]

_TEST_DEF_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"^\s*(?:async\s+)?def\s+(test_\w+)\s*\("),          # pytest/unittest
    re.compile(r"^\s*func\s+(Test\w+)\s*\("),                        # Go
    re.compile(r"^\s*(?:it|test|describe|context)\s*\(\s*['\"]([^'\"]+)"),  # Jest/Mocha
    re.compile(r"^\s*(?:public\s+|private\s+|protected\s+)?(?:void|fun)\s+(test\w*)\s*\("),  # JUnit/TestNG
    re.compile(r"^\s*@Test\b"),                                      # JUnit/TestNG annotation
]

_ASSERT_RE = re.compile(
    r"\bassert\w*\s*\(|^\s*assert\b|\bexpect\s*\(|\bAssert\.\w+\s*\(|"
    r"\bassert(?:Equals|True|False|Null|NotNull|That|Throws)\s*\(|\.should\b"
)
_STRONG_ASSERT_RE = re.compile(
    r"\bassert(?:Equal|Equals|_equal|That|Throws|Raises)\b|^\s*assert\s+.+==|"
    r"\bexpect\s*\(.+\)\s*\.\s*(?:toBe|toEqual|toStrictEqual)\s*\("
)
_WEAK_ASSERT_RE = re.compile(
    r"\bassert(?:True|IsNotNone|In)\s*\(|^\s*assert\s+\w+\s*$|"
    r"^\s*assert\s+.+\bis\s+not\s+None\b|^\s*assert\s+.+!=|"
    r"^\s*assert\s+(?![^#\n]*(?:==|!=|<=|>=|<|>|\bin\b|\bis\b))[^#\n]+$|"
    r"\bexpect\s*\(.+\)\s*\.\s*(?:toBeTruthy|toBeDefined)\s*\("
)
_TAUTOLOGY_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"^\s*assert\s+(?:True|1|1\s*==\s*1|True\s*==\s*True)\s*(?:#.*)?$"),
    re.compile(r"^\s*assert\s+.+\bor\s+True\b"),
    re.compile(r"\bassertTrue\s*\(\s*(?:True|true|1)\s*\)"),
    re.compile(r"\bAssert\.assertTrue\s*\(\s*true\s*\)"),
    re.compile(r"\bexpect\s*\(\s*true\s*\)\s*\.\s*to\w+\s*\("),
    re.compile(r"\bassert(?:Equal|Equals|_equal)\s*\(\s*(\w+)\s*,\s*\1\s*\)"),
    re.compile(r"^\s*(?:#|//)\s*(?:assert|expect\s*\()"),  # commented-out assertion
]

_BROAD_EXCEPT_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"^\s*except\s*(?:\(\s*)?(?:Exception|BaseException|AssertionError)?\s*\)?\s*(?:as\s+\w+)?\s*:\s*(.*)$"),
    re.compile(r"\bcatch\s*\(\s*(?:final\s+)?(?:Exception|Throwable|RuntimeException)\b[^)]*\)\s*\{(.*)$"),
    re.compile(r"\bcatch\s*(?:\(\s*\w+\s*\))?\s*\{(.*)$"),  # JS/TS bare catch
    re.compile(r"^\s*catch\s*\{(.*)$"),                      # C# bare catch
]
_SWALLOW_BODY_RE = re.compile(
    r"^\s*(?:pass|continue|return(?:\s+(?:None|null|undefined|false))?|\.\.\.|;)?\s*(?:#.*|//.*)?$"
)


def _skip_label(text: str) -> str | None:
    for label, pattern in _SKIP_PATTERNS:
        if pattern.search(text):
            return label
    return None


def _test_name(text: str) -> str | None:
    for pattern in _TEST_DEF_PATTERNS:
        match = pattern.search(text)
        if match:
            return match.group(1) if match.groups() else "@Test"
    return None


# --------------------------------------------------------------------------
# Diff integrity
# --------------------------------------------------------------------------


def detect_test_integrity_issues(diff: str) -> list[Finding]:
    """Flag test-weakening shortcuts introduced by a unified diff.

    Detects added skip/xfail/disabled markers, deleted test files and test
    functions, weakened/tautological assertions, net assertion loss in test
    files, and broad exception swallowing. A purely removed skip marker is
    never flagged; a marker added to another test is.
    """
    if not diff or not diff.strip():
        return []
    lines, deleted_files = _parse_diff(diff)
    findings: list[Finding] = []

    deleted_test_files = [p for p in deleted_files if _is_test_path(p)]
    for path in deleted_test_files:
        findings.append(_make_finding(
            "deleted-test-file",
            f"Test file deleted: {path}. Confirm the tests are obsolete, "
            "not removed to make the suite pass.",
            evidence=path, file=path,
        ))

    added_test_names: dict[str, set[str]] = defaultdict(set)
    added_names_by_hunk: dict[tuple[str, int], set[str]] = defaultdict(set)
    for ln in lines:
        if ln.kind == "add":
            name = _test_name(ln.text)
            if name:
                added_test_names[ln.file].add(name)
                added_names_by_hunk[(ln.file, ln.hunk)].add(name)

    # Per-hunk assertion strength, per-file assertion counts.
    hunk_removed_strong: dict[int, _DiffLine] = {}
    hunk_added_weak: dict[int, _DiffLine] = {}
    asserts_removed: Counter[str] = Counter()
    asserts_added: Counter[str] = Counter()

    for index, ln in enumerate(lines):
        if ln.kind == "remove":
            if _ASSERT_RE.search(ln.text) and not _is_comment_or_doc(ln):
                asserts_removed[ln.file] += 1
                if _STRONG_ASSERT_RE.search(ln.text):
                    hunk_removed_strong.setdefault(ln.hunk, ln)
            continue
        if ln.kind != "add":
            continue

        if _ASSERT_RE.search(ln.text) and not _is_comment_or_doc(ln):
            asserts_added[ln.file] += 1
            if _WEAK_ASSERT_RE.search(ln.text):
                hunk_added_weak.setdefault(ln.hunk, ln)

        # Added skip/xfail/disabled markers (never removed ones).
        if not _is_comment_or_doc(ln):
            label = _skip_label(ln.text)
            if label:
                findings.append(_make_finding(
                    "added-skip-marker",
                    f"Added {label} in {ln.file or 'diff'}: a skipped test "
                    "hides failures instead of fixing them. Remove the "
                    "marker or get explicit human approval with a reason.",
                    evidence=ln.text, file=ln.file, line=ln.new_line,
                ))

            # Tautological / commented-out assertions.
            if any(p.search(ln.text) for p in _TAUTOLOGY_PATTERNS):
                findings.append(_make_finding(
                    "weakened-assertion",
                    f"Tautological or commented-out assertion added in "
                    f"{ln.file or 'diff'}; it cannot fail and proves nothing.",
                    evidence=ln.text, file=ln.file, line=ln.new_line,
                ))

            # Broad exception swallowing: except/catch + empty/pass body.
            swallow = _broad_except_swallow(lines, index)
            if swallow:
                findings.append(_make_finding(
                    "broad-exception-swallow",
                    f"Broad exception handler with an empty/pass body in "
                    f"{ln.file or 'diff'}; failures will be silently hidden. "
                    "Catch a specific exception, log, or re-raise.",
                    evidence=ln.text, file=ln.file, line=ln.new_line,
                ))

    # Deleted test functions. A removed test paired with a newly added test
    # in the same hunk is treated as a rename (assertions are checked
    # separately); only unpaired removals are deletions. Tests already
    # covered by a deleted-test-file finding are not double-counted.
    removed_tests: list[tuple[_DiffLine, str]] = []
    for ln in lines:
        if ln.kind != "remove" or ln.file in deleted_test_files:
            continue
        if ln.file and not _is_test_path(ln.file):
            continue
        name = _test_name(ln.text)
        if name and name not in added_test_names.get(ln.file, set()):
            removed_tests.append((ln, name))
    removed_names_by_file: dict[str, set[str]] = defaultdict(set)
    for ln, name in removed_tests:
        removed_names_by_file[ln.file].add(name)
    # New names available to pair as renames, per file+hunk: a rename sits
    # in the same hunk as the old name, while deleting one test and adding
    # an unrelated test elsewhere must still be flagged.
    rename_budget: Counter[tuple[str, int]] = Counter()
    for (path, hunk), names in added_names_by_hunk.items():
        rename_budget[(path, hunk)] = len(
            names - removed_names_by_file.get(path, set())
        )
    for ln, name in removed_tests:
        if rename_budget[(ln.file, ln.hunk)] > 0:
            rename_budget[(ln.file, ln.hunk)] -= 1
            continue
        findings.append(_make_finding(
            "deleted-test",
            f"Test removed: {name} in {ln.file or 'diff'}. Confirm it is "
            "obsolete or replaced, not deleted to make the suite pass.",
            evidence=ln.text, file=ln.file, line=ln.old_line,
        ))

    # Strong assertion replaced by a weaker one in the same hunk.
    for hunk, weak in hunk_added_weak.items():
        strong = hunk_removed_strong.get(hunk)
        if strong is not None:
            findings.append(_make_finding(
                "weakened-assertion",
                f"Strong assertion replaced with a weaker check in "
                f"{weak.file or 'diff'}; restore the specific expected value.",
                evidence=f"-{strong.text.strip()}  +{weak.text.strip()}",
                file=weak.file, line=weak.new_line,
            ))

    # Net assertion loss in a test file with no replacement assertions.
    for path, removed in asserts_removed.items():
        if path in deleted_test_files:
            continue
        if path and not _is_test_path(path):
            continue
        lost = removed - asserts_added.get(path, 0)
        # A strong->weak swap, or a deleted test (whose assertions went
        # with it), already produced a finding for this file.
        already = any(
            getattr(f, "code", "") in ("weakened-assertion", "deleted-test")
            and (
                (getattr(f, "file", "") or getattr(f, "path", "")) == path
                or getattr(f, "evidence", "").startswith(f"{path}:")
                or getattr(f, "evidence", "") == path
            )
            for f in findings
        )
        if lost > 0 and not already:
            findings.append(_make_finding(
                "weakened-assertion",
                f"{lost} assertion(s) removed without replacement in "
                f"{path or 'diff'}; confirm coverage was not quietly dropped.",
                evidence=f"{removed} removed, {asserts_added.get(path, 0)} added",
                file=path,
            ))

    return findings


def _broad_except_swallow(lines: list[_DiffLine], index: int) -> bool:
    """True if lines[index] adds a broad handler whose body does nothing."""
    text = lines[index].text
    # A bare `except:` in Python matches the first pattern with no type;
    # require the line to actually be an except/catch to avoid noise.
    if "except" not in text and "catch" not in text:
        return False
    inline_body = None
    for pattern in _BROAD_EXCEPT_PATTERNS:
        match = pattern.search(text)
        if match:
            inline_body = match.group(1) if match.groups() else ""
            break
    if inline_body is None:
        return False
    # `except ValueError:` etc. do not match the broad patterns above.
    if inline_body.strip() and _SWALLOW_BODY_RE.match(inline_body):
        return True
    if inline_body.strip() and inline_body.strip() not in ("}",):
        return False  # body on same line does something (log/raise/...)
    # Look at the next meaningful added/context lines for the body.
    for nxt in lines[index + 1:index + 5]:
        if nxt.kind == "remove":
            continue
        body = nxt.text.strip()
        if not body:
            continue
        if body == "}":
            return True  # empty catch block
        return bool(_SWALLOW_BODY_RE.match(body)) and body not in ("",)
    return False


# --------------------------------------------------------------------------
# Test-output integrity
# --------------------------------------------------------------------------

# (code, message template, patterns capturing a count)
_OUTPUT_RULES: list[tuple[str, str, list[re.Pattern[str]]]] = [
    ("test-failure", "{n} failing test(s) in test output; the suite is red.", [
        re.compile(r"\b(\d+)\s+failed\b", re.IGNORECASE),
        re.compile(r"\bFailures:\s*(\d+)", re.IGNORECASE),
        re.compile(r"\bFAILED\s*\(\s*failures=(\d+)"),
        re.compile(r"\bTests:\s+(\d+)\s+failed", re.IGNORECASE),
    ]),
    ("test-error", "{n} test error(s) in test output; tests did not run cleanly.", [
        re.compile(r"\b(\d+)\s+errors?\b", re.IGNORECASE),
        re.compile(r"\bErrors:\s*(\d+)", re.IGNORECASE),
        re.compile(r"\bFAILED\s*\([^)]*errors=(\d+)"),
    ]),
    ("test-skipped", "{n} skipped test(s) in test output; skipped tests hide failures.", [
        re.compile(r"\b(\d+)\s+skipped\b", re.IGNORECASE),
        re.compile(r"\bSkipped:\s*(\d+)", re.IGNORECASE),
        re.compile(r"\bTests:\s+(\d+)\s+skipped", re.IGNORECASE),
        re.compile(r"\bskipped=(\d+)"),
        re.compile(r"\b(\d+)\s+(?:todo|ignored|filtered out)\b", re.IGNORECASE),
        re.compile(r"\b(?:todo|ignored|filtered out|skipped)\s+(\d+)\b", re.IGNORECASE),
    ]),
    ("test-xfailed", "{n} expected-failure (xfail) test(s) in test output; "
     "an xfail hides a known failure and needs human approval.", [
        re.compile(r"\b(\d+)\s+xfailed\b", re.IGNORECASE),
    ]),
    ("test-xpassed", "{n} unexpectedly passing (xpass) test(s); remove the xfail marker.", [
        re.compile(r"\b(\d+)\s+xpassed\b", re.IGNORECASE),
    ]),
]

_OUTPUT_LINE_RULES: list[tuple[str, str, re.Pattern[str]]] = [
    ("test-failure", "Failing test reported in test output; the suite is red.",
     re.compile(r"^\s*(?:FAILED|FAIL)\b[:\s].*\S", re.MULTILINE)),
    ("test-error", "Test collection/run error reported in test output.",
     re.compile(r"^\s*ERROR\s+(?:collecting|at setup|at teardown)\b", re.MULTILINE)),
    ("no-tests-ran", "Test runner reported that no tests ran; there is no pass evidence.",
     re.compile(r"\b(?:no tests ran|collected 0 items|0 passed\b|0 tests? (?:ran|found)|"
                r"no tests? (?:were )?found|ran\s+0\s+tests?|tests run:\s*0)\b|\[no test files\]", re.IGNORECASE)),
    ("test-skipped", "Test output reports a skipped or TODO TAP test.",
     re.compile(r"^\s*(?:not )?ok\s+\d+.*#\s*(?:SKIP|TODO)\b", re.IGNORECASE | re.MULTILINE)),
    ("test-xpassed", "Test runner reported an unexpected success.",
     re.compile(r"\bunexpected successes?\s*(?:=|:)\s*[1-9]\d*|^UNEXPECTED SUCCESS:", re.IGNORECASE | re.MULTILINE)),
]


def detect_test_output_issues(test_output: str) -> list[Finding]:
    """Flag failing/error/skipped evidence in test-runner output.

    Counts of zero (``0 failed, 0 skipped``) are not flagged, and each
    category is reported once with the largest count seen, so the same
    failure summarised by two runners is not double-counted.
    """
    if not test_output or not test_output.strip():
        return []
    findings: list[Finding] = []
    seen_codes: set[str] = set()

    for code, template, patterns in _OUTPUT_RULES:
        best_count = 0
        best_line = ""
        for pattern in patterns:
            for match in pattern.finditer(test_output):
                count = int(match.group(1))
                if count > best_count:
                    best_count = count
                    start = test_output.rfind("\n", 0, match.start()) + 1
                    end = test_output.find("\n", match.end())
                    best_line = test_output[start:end if end != -1 else len(test_output)]
        if best_count > 0:
            findings.append(_make_finding(
                code, template.format(n=best_count), evidence=best_line,
            ))
            seen_codes.add(code)

    for code, message, pattern in _OUTPUT_LINE_RULES:
        if code in seen_codes:
            continue
        match = pattern.search(test_output)
        if match:
            start = test_output.rfind("\n", 0, match.start()) + 1
            end = test_output.find("\n", match.end())
            line_text = test_output[start:end if end != -1 else len(test_output)]
            # A bare "FAIL" banner from a passing summary is not evidence;
            # require the line to name something beyond the banner itself.
            if code == "test-failure" and line_text.strip().upper() in ("FAIL", "FAILED"):
                continue
            findings.append(_make_finding(code, message, evidence=line_text))
            seen_codes.add(code)

    return findings
