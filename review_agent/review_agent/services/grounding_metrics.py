"""Cite-grounding metric helpers (Wave 5b R6 — IPC honesty).

Ungrounded means: cite was claimed and failed MCP grounding.
IPC-no-cite and gap_finding_no_quote are coverage honesty, not cite failures.
"""

from __future__ import annotations

from typing import Any

_NO_CITE_REASONS = frozenset({"ipc_no_quote_claim", "gap_finding_no_quote"})
_IPC_STATUS = "INSUFFICIENT_POLICY_CONTEXT"


def _status_value(finding: Any) -> str:
    if isinstance(finding, dict):
        status = finding.get("status")
    else:
        status = getattr(finding, "status", None)
    if status is None:
        return ""
    if hasattr(status, "value"):
        return str(status.value)
    return str(status)


def _field_str(finding: Any, key: str) -> str:
    if isinstance(finding, dict):
        return (finding.get(key) or "").strip()
    return (getattr(finding, key, None) or "").strip()


def _metadata(finding: Any) -> dict[str, Any]:
    if isinstance(finding, dict):
        meta = finding.get("metadata")
    else:
        meta = getattr(finding, "metadata", None)
    return meta if isinstance(meta, dict) else {}


def _grounded_flag(finding: Any) -> bool | None:
    if isinstance(finding, dict):
        return finding.get("grounded")
    return getattr(finding, "grounded", None)


def is_ipc_no_cite(finding: Any) -> bool:
    """IPC with both quotes empty — no cite claim to verify."""
    if _status_value(finding) != _IPC_STATUS:
        return False
    return not _field_str(finding, "contract_quote") and not _field_str(
        finding, "policy_quote"
    )


def is_cite_ungrounded(finding: Any) -> bool:
    """Failed cite claim only — never IPC-no-cite or gap_finding_no_quote."""
    if is_ipc_no_cite(finding):
        return False
    reason = _metadata(finding).get("grounding_skip_reason")
    if reason in _NO_CITE_REASONS:
        return False
    return _grounded_flag(finding) is False


def is_cite_verified(finding: Any) -> bool:
    """Cite claimed and grounded True — excludes no-cite skip reasons."""
    if is_ipc_no_cite(finding):
        return False
    reason = _metadata(finding).get("grounding_skip_reason")
    if reason in _NO_CITE_REASONS:
        return False
    return _grounded_flag(finding) is True
