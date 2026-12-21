"""Provenance: evidence binding and tamper-evident packet history.

The 100-expert future review's central finding: a ``pass`` must be a
checkable claim, not an assertion. This module binds every evaluation to
the exact evidence it judged (SHA-256 of diff and test output), stamps
who acted, and hash-chains history entries so silent edits to a packet
are detectable with ``verify_packet``.

Honest limit: hashes prove the record was not changed *after* the head
hash was anchored somewhere trusted (a PR, a commit, a message). They do
not prove the evidence was genuine when first recorded.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Mapping

__all__ = [
    "SCHEMA_VERSION",
    "RUBRIC_VERSION",
    "utc_now",
    "sha256_text",
    "evidence_manifest",
    "finding_fingerprint",
    "chain_entry",
    "verify_packet",
]

SCHEMA_VERSION = 2
RUBRIC_VERSION = "2"


def utc_now() -> str:
    """Current UTC time as an ISO-8601 string with a Z suffix."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


def evidence_manifest(
    diff: str = "",
    test_output: str = "",
    *,
    builder_actor: str = "",
    reviewer_actor: str = "",
    base_ref: str = "",
    head_ref: str = "",
    test_command: str = "",
    test_exit_code: int | None = None,
) -> dict[str, Any]:
    """Bind an evaluation to the exact evidence it judged.

    Hashes and byte counts only — evidence content itself is never copied
    into the packet, so secrets in a diff do not leak into the record.
    """
    manifest: dict[str, Any] = {
        "diff_sha256": sha256_text(diff),
        "diff_bytes": len(diff.encode("utf-8", "surrogatepass")),
        "test_output_sha256": sha256_text(test_output),
        "test_output_bytes": len(test_output.encode("utf-8", "surrogatepass")),
        "evidence_binding": "sha256",
    }
    for key, value in (
        ("builder_actor", builder_actor),
        ("reviewer_actor", reviewer_actor),
        ("base_ref", base_ref),
        ("head_ref", head_ref),
        ("test_command", test_command),
    ):
        if value:
            manifest[key] = value
    if test_exit_code is not None:
        manifest["test_exit_code"] = int(test_exit_code)
    return manifest


def finding_fingerprint(finding: Mapping[str, Any]) -> str:
    """Stable fingerprint for repeat-finding (no-progress) detection."""
    code = str(finding.get("code", "")).strip().lower()
    evidence = " ".join(str(finding.get("evidence", "")).split()).lower()
    message = " ".join(str(finding.get("message", "")).split()).lower()
    return sha256_text(f"{code}\n{evidence}\n{message}")[:16]


def _canonical(entry: Mapping[str, Any]) -> str:
    body = {k: v for k, v in entry.items() if k not in ("entry_hash", "prev_hash")}
    return json.dumps(body, sort_keys=True, separators=(",", ":"), default=str)


def chain_entry(entry: dict[str, Any], prev_hash: str) -> dict[str, Any]:
    """Stamp ``entry`` with its position in the hash chain, in place."""
    entry["prev_hash"] = prev_hash
    entry["entry_hash"] = sha256_text(prev_hash + "\n" + _canonical(entry))
    return entry


def verify_packet(packet: Mapping[str, Any]) -> list[str]:
    """Return a list of integrity problems; empty means the record checks out.

    Checks: schema version present and supported, history hash chain
    intact, every evaluation carries evidence hashes, decisions carry a
    decider and timestamp. Legacy schema-v1 packets (no schema_version,
    no hashes) are reported as unverifiable rather than silently trusted.
    """
    problems: list[str] = []
    if not isinstance(packet, Mapping):
        return ["packet is not a JSON object"]
    version = packet.get("schema_version")
    if version is None:
        problems.append(
            "missing schema_version: legacy packet, provenance cannot be verified"
        )
    elif not isinstance(version, int) or version < 1 or version > SCHEMA_VERSION:
        problems.append(f"unsupported schema_version: {version!r}")

    history = packet.get("history") or []
    if not isinstance(history, list):
        return problems + ["history is not a list"]
    prev_hash = ""
    for index, entry in enumerate(history):
        if not isinstance(entry, Mapping):
            problems.append(f"history[{index}] is not an object")
            continue
        evidence = entry.get("evidence") or {}
        if version and version >= 2:
            for key in ("diff_sha256", "test_output_sha256"):
                if not evidence.get(key):
                    problems.append(
                        f"history[{index}] has no evidence.{key}: "
                        "decision is not bound to evidence"
                    )
        recorded_prev = entry.get("prev_hash")
        recorded_hash = entry.get("entry_hash")
        if recorded_hash is None:
            if version and version >= 2:
                problems.append(f"history[{index}] has no entry_hash")
            continue
        if recorded_prev != prev_hash:
            problems.append(
                f"history[{index}] prev_hash does not match the previous entry"
            )
        expected = sha256_text(str(recorded_prev or "") + "\n" + _canonical(entry))
        if expected != recorded_hash:
            problems.append(
                f"history[{index}] entry_hash mismatch: record was edited "
                "after it was chained"
            )
        prev_hash = str(recorded_hash)

    for index, decision in enumerate(packet.get("decisions") or []):
        if not isinstance(decision, Mapping):
            problems.append(f"decisions[{index}] is not an object")
            continue
        if not decision.get("by"):
            problems.append(f"decisions[{index}] has no decider ('by')")
        if not decision.get("at"):
            problems.append(f"decisions[{index}] has no timestamp ('at')")
    return problems
