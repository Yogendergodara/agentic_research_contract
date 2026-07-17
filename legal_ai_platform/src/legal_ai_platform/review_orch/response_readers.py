"""Read canonical review-lane fields from AgentResponse (Phase 3 — harness + clients)."""

from __future__ import annotations

from legal_ai_platform.models.agent import AgentResponse


def findings_total(response: AgentResponse) -> int:
    """Prefer findings_counts.total; fall back to artifacts.report.findings."""
    artifacts = response.artifacts or {}
    counts = artifacts.get("findings_counts") or {}
    if isinstance(counts, dict) and counts.get("total") is not None:
        return int(counts["total"])
    report = artifacts.get("report") or {}
    if isinstance(report, dict):
        findings = report.get("findings") or []
        if isinstance(findings, list):
            return len(findings)
    return 0


def response_error(response: AgentResponse, *, max_len: int = 200) -> str:
    return (response.error or "").strip()[:max_len]


def response_error_code(response: AgentResponse, *, max_len: int = 80) -> str:
    code = response.error_code or (response.artifacts or {}).get("error_code")
    return str(code or "").strip()[:max_len]


def response_failure_fields(
    response: AgentResponse,
    *,
    error_max_len: int = 200,
    code_max_len: int = 80,
) -> tuple[str, str]:
    """Return (error, error_code) for harness rows after router envelope."""
    return (
        response_error(response, max_len=error_max_len),
        response_error_code(response, max_len=code_max_len),
    )
