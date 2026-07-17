"""Normalize review-lane trust fields onto artifacts + top-level response (Phase 3)."""

from __future__ import annotations

from typing import Any

from legal_ai_platform.models.agent import AgentResponse
from legal_ai_platform.review_orch.modes import ERROR_NOT_IMPLEMENTED, ERROR_ROUTING_UNAVAILABLE
from review_agent.services.findings_counts import counts_from_finding_dicts
from review_agent.services.review_trust_precedence import (
    compute_response_usable_case1,
    compute_response_usable_case3,
)

_TRUST_KEYS = (
    "response_usable",
    "incomplete",
    "incomplete_reasons",
    "degraded",
    "degraded_reasons",
)

_DEFAULT_ERRORS: dict[str, str] = {
    ERROR_ROUTING_UNAVAILABLE: (
        "Review routing is temporarily unavailable. Please retry in a few seconds."
    ),
    ERROR_NOT_IMPLEMENTED: "This review mode is not implemented yet.",
    "REVIEW_FAILED": "Review failed. Please retry or contact support.",
    "REVIEW_NO_REPORT": "Review produced no report.",
    "REVIEW_PREFLIGHT_FAILED": "Review preflight checks failed.",
    "REVIEW_EXECUTION_FAILED": "Review execution failed.",
    "REVIEW_TIMEOUT": "Review timed out.",
    "MISSING_CONTRACT": "contract_text or contract_document_id is required.",
    "MISSING_POLICY_IDS": "policy_document_ids is required when policy_source=session.",
    "ADHOC_INGEST_FAILED": "Adhoc policy ingest failed.",
    "SCOPED_INGEST_FAILED": "Scoped policy ingest failed.",
    "SCOPED_SEARCH_FAILED": "Scoped policy search failed.",
    "SCOPED_INTERNAL_ERROR": "Scoped check failed internally.",
}


def apply_response_envelope(
    response: AgentResponse,
    *,
    review_mode: str | None = None,
) -> AgentResponse:
    """Ensure trust envelope is present in artifacts and mirrored on the response."""
    artifacts = dict(response.artifacts or {})

    if not response.success:
        artifacts["response_usable"] = False
        _ensure_error_code_and_message(response, artifacts)
        _hydrate_findings_counts_from_report(artifacts)
        return _mirror_top_level(response, artifacts)

    _hydrate_trust_from_audit(artifacts)

    if artifacts.get("response_usable") is None:
        artifacts["response_usable"] = _derive_usable(review_mode, artifacts)

    artifacts.setdefault("incomplete", False)
    artifacts.setdefault("incomplete_reasons", [])
    artifacts.setdefault("degraded", False)
    artifacts.setdefault("degraded_reasons", [])

    _hydrate_findings_counts_from_report(artifacts)
    return _mirror_top_level(response, artifacts)


def _hydrate_trust_from_audit(artifacts: dict[str, Any]) -> None:
    audit = artifacts.get("audit")
    if not isinstance(audit, dict):
        report = artifacts.get("report") or {}
        if isinstance(report, dict):
            audit = (report.get("metadata") or {}).get("artifact") or {}
        else:
            audit = {}
    if not isinstance(audit, dict):
        return
    for key in _TRUST_KEYS:
        if key in audit and artifacts.get(key) is None:
            artifacts[key] = audit[key]


def _derive_usable(review_mode: str | None, artifacts: dict[str, Any]) -> bool:
    if review_mode == "contract_qa":
        payload = artifacts.get("contract_qa") or {}
        return compute_response_usable_case1(outcome=str(payload.get("outcome") or ""))
    if review_mode == "scoped_check":
        payload = artifacts.get("scoped_check") or {}
        return compute_response_usable_case3(outcome=str(payload.get("outcome") or ""))
    if review_mode in ("policy_compare", "adhoc_test"):
        return bool(artifacts.get("response_usable", True))
    return True


def _ensure_error_code_and_message(
    response: AgentResponse,
    artifacts: dict[str, Any],
) -> None:
    code = artifacts.get("error_code")
    if not code:
        scoped = artifacts.get("scoped_check") or {}
        if isinstance(scoped, dict):
            code = scoped.get("error_code")
    if not code:
        code = _infer_error_code(response, artifacts)
    artifacts["error_code"] = str(code)
    if not (response.error or "").strip():
        response.error = _DEFAULT_ERRORS.get(
            artifacts["error_code"],
            "Review failed. Please retry or contact support.",
        )


def _infer_error_code(response: AgentResponse, artifacts: dict[str, Any]) -> str:
    existing = str(artifacts.get("error_code") or "").strip()
    if existing:
        return existing

    err = (response.error or "").casefold()
    if "preflight failed" in err or "preflight" in err:
        return "REVIEW_PREFLIGHT_FAILED"
    if "timed out" in err or "timeout" in err or artifacts.get("incomplete_reasons"):
        reasons = artifacts.get("incomplete_reasons") or []
        if any("review_timeout" in str(r) for r in reasons):
            return "REVIEW_TIMEOUT"
    if "no report" in err or "produced no report" in err:
        return "REVIEW_NO_REPORT"
    if "ingest failed" in err or "ingest" in err:
        if (artifacts.get("scoped_check") or {}) or response.agent == "scoped_check":
            return "SCOPED_INGEST_FAILED"
        return "ADHOC_INGEST_FAILED"
    if "contract_text or contract_document_id" in err:
        return "MISSING_CONTRACT"
    if "policy_document_ids is required" in err:
        return "MISSING_POLICY_IDS"
    if "routing is temporarily unavailable" in err:
        return ERROR_ROUTING_UNAVAILABLE
    if "not implemented" in err:
        return ERROR_NOT_IMPLEMENTED
    return "REVIEW_FAILED"


def _hydrate_findings_counts_from_report(artifacts: dict[str, Any]) -> None:
    if artifacts.get("findings_counts"):
        return
    report = artifacts.get("report") or {}
    if not isinstance(report, dict):
        return
    raw_findings = report.get("findings") or []
    if isinstance(raw_findings, list) and raw_findings:
        artifacts["findings_counts"] = counts_from_finding_dicts(raw_findings)


def _mirror_top_level(response: AgentResponse, artifacts: dict[str, Any]) -> AgentResponse:
    response.artifacts = artifacts
    response.response_usable = artifacts.get("response_usable")
    response.incomplete = artifacts.get("incomplete")
    response.degraded = artifacts.get("degraded")
    response.error_code = artifacts.get("error_code")
    return response
