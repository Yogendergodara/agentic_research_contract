"""Platform ReviewAgent — Phase 2 timeout and strict success paths."""

from __future__ import annotations

import logging
import time
from typing import Any

from legal_ai_platform.agents.base.base_agent import BaseAgent
from legal_ai_platform.mcp.document_client import DocumentMCPClient
from legal_ai_platform.mcp.retrieval_client import RetrievalMCPClient
from legal_ai_platform.models.agent import AgentRequest, AgentResponse
from legal_ai_platform.observability.hooks import HookRegistry
from legal_ai_platform.services.inline_contract_cleanup import (
    cleanup_inline_contract,
    should_cleanup_inline_contract,
)
from review_agent.graph.review_graph import run_review
from review_agent.services.findings_counts import compute_findings_counts
from review_agent.services.review_preflight import ReviewPreflightError
from review_agent.services.review_trust_precedence import compute_legacy_success_case2

logger = logging.getLogger(__name__)

_TRUST_ARTIFACT_KEYS = (
    "incomplete",
    "incomplete_reasons",
    "degraded",
    "degraded_reasons",
    "response_usable",
)


def _attach_review_trust_artifacts(artifacts: dict, audit: dict) -> None:
    for key in _TRUST_ARTIFACT_KEYS:
        if key in audit:
            artifacts[key] = audit[key]


def _parse_context_timeout(context: dict[str, Any]) -> float | None:
    raw = context.get("review_timeout_seconds")
    if raw is None:
        return None
    try:
        seconds = float(raw)
    except (TypeError, ValueError):
        return None
    return seconds if seconds > 0 else None


def _timeout_artifacts(stats: dict[str, Any]) -> dict[str, Any]:
    limit = stats.get("review_timeout_seconds")
    return {
        "incomplete": True,
        "incomplete_reasons": [f"review_timeout after {limit}s"],
        "response_usable": False,
        "degraded": False,
        "degraded_reasons": [],
        "error_code": "REVIEW_TIMEOUT",
        "findings_counts": {
            "total": 0,
            "non_compliant": 0,
            "critical": 0,
            "important": 0,
            "info": 0,
            "policy_conflict": 0,
            "compliant": 0,
            "inconclusive": 0,
            "insufficient_policy_context": 0,
        },
    }


def _review_failure(
    request: AgentRequest,
    *,
    error: str,
    error_code: str,
    artifacts: dict[str, Any] | None = None,
    events: list[dict[str, Any]] | None = None,
) -> AgentResponse:
    arts = dict(artifacts or {})
    arts["error_code"] = error_code
    arts["response_usable"] = False
    return AgentResponse(
        agent="review",
        task_type="review",
        success=False,
        error=error,
        thread_id=request.thread_id,
        artifacts=arts,
        events=events or [],
    )


class ReviewAgent(BaseAgent):
    """Contract compliance review against pre-indexed policies in document-mcp.

    Platform ``policy_source`` maps to engine ``policy_scope``:
    ``session`` → ``request`` (explicit policy IDs required);
    otherwise → ``indexed``. Env ``REVIEW_POLICY_SCOPE`` is overridden on this path.
    """

    agent_type = "review"

    def __init__(
        self,
        document_client: DocumentMCPClient,
        retrieval_client: RetrievalMCPClient | None = None,
        *,
        strict_success_on_incomplete: bool = False,
        hooks: HookRegistry | None = None,
    ) -> None:
        super().__init__(hooks=hooks)
        self._document_client = document_client
        self._retrieval_client = retrieval_client
        self._strict_success_on_incomplete = strict_success_on_incomplete

    async def execute(self, request: AgentRequest) -> AgentResponse:
        """Run review — contract_text or contract_document_id; policies from tenant index by default."""
        context = request.effective_context()
        contract_document_id = request.contract_document_id or context.get("contract_document_id")
        contract_text = request.contract_text or context.get("contract_text")
        policy_document_ids = request.policy_document_ids or context.get("policy_document_ids")
        policy_source = request.policy_source or context.get("policy_source") or "indexed"
        session_block = context.get("session") or {}
        memory_snippets = session_block.get("memory_snippets") or ""
        platform_owns_memory = bool(session_block.get("platform_owns_long_term_memory"))
        memory_client = (
            None if platform_owns_memory else self._retrieval_client
        )

        if not contract_document_id and not (contract_text or "").strip():
            return _review_failure(
                request,
                error="contract_text or contract_document_id is required",
                error_code="MISSING_CONTRACT",
            )
        if policy_source == "session" and not policy_document_ids:
            return _review_failure(
                request,
                error=(
                    "policy_document_ids is required when policy_source='session'. "
                    "Use policy_source='indexed' (default) for tenant-wide policy discovery."
                ),
                error_code="MISSING_POLICY_IDS",
            )

        started = time.perf_counter()
        try:
            result = await run_review(
                client=self._document_client,  # type: ignore[arg-type]
                tenant_id=request.tenant_id or "default",
                contract_document_id=str(contract_document_id) if contract_document_id else None,
                contract_text=str(contract_text).strip() if contract_text else None,
                contract_title=context.get("contract_title", "Contract"),
                policy_document_ids=[str(doc_id) for doc_id in policy_document_ids]
                if policy_document_ids
                else None,
                policy_scope="request" if policy_source == "session" else "indexed",
                contract_type=context.get("contract_type"),
                policy_type=context.get("policy_type"),
                memory_client=memory_client,
                memory_context=str(memory_snippets),
                thread_id=request.thread_id,
                timeout_seconds=_parse_context_timeout(context),
            )
            report = result.get("report")
            stats = result.get("compliance_stats") or {}
            latency_ms = (time.perf_counter() - started) * 1000
            if report is None:
                if stats.get("review_timeout"):
                    artifacts = _timeout_artifacts(stats)
                    success = compute_legacy_success_case2(
                        response_usable=False,
                        strict=self._strict_success_on_incomplete,
                    )
                    logger.info(
                        "review_timeout incomplete=true response_usable=false success=%s",
                        success,
                    )
                    return AgentResponse(
                        agent=self.agent_type,
                        task_type="review",
                        success=success,
                        error=f"review timed out after {stats.get('review_timeout_seconds')}s",
                        thread_id=result.get("thread_id") or request.thread_id,
                        artifacts=artifacts,
                        events=[{"latency_ms": latency_ms}],
                    )
                return _review_failure(
                    request,
                    error="review produced no report",
                    error_code="REVIEW_NO_REPORT",
                    events=[{"latency_ms": latency_ms}],
                )

            artifacts: dict = {
                "report": report.model_dump(mode="json"),
                "audit": report.metadata.get("artifact"),
                "memory_saved": result.get("memory_saved", False),
                "memory_context": result.get("memory_context", ""),
                "contract_document_id": result.get("contract_document_id", ""),
                "policy_document_ids": result.get("policy_document_ids", []),
                "findings_counts": compute_findings_counts(report.findings),
            }
            audit = report.metadata.get("artifact") or {}
            if isinstance(audit, dict):
                artifacts["obligations_summary"] = audit.get("obligations_summary") or []
                artifacts["obligations_status"] = audit.get("obligations_status") or "empty"
                artifacts["obligations_truncated"] = bool(audit.get("obligations_truncated"))
                artifacts["counsel_highlights"] = audit.get("counsel_highlights") or []
                artifacts["counsel_highlights_status"] = audit.get("counsel_highlights_status") or "empty"
                artifacts["counsel_highlights_stats"] = audit.get("counsel_highlights_stats") or {}
                _attach_review_trust_artifacts(artifacts, audit)
            if should_cleanup_inline_contract(request):
                artifacts["contract_cleanup"] = await cleanup_inline_contract(
                    tenant_id=request.tenant_id or "default",
                    thread_id=request.thread_id,
                    client=self._document_client,
                )

            usable = bool(artifacts.get("response_usable", True))
            success = compute_legacy_success_case2(
                response_usable=usable,
                strict=self._strict_success_on_incomplete,
            )
            logger.info(
                "review_complete incomplete=%s degraded=%s response_usable=%s success=%s",
                artifacts.get("incomplete"),
                artifacts.get("degraded"),
                artifacts.get("response_usable"),
                success,
            )

            return AgentResponse(
                agent=self.agent_type,
                task_type="review",
                output=report.summary_markdown,
                artifacts=artifacts,
                success=success,
                thread_id=result.get("thread_id") or request.thread_id,
                events=[
                    {
                        "latency_ms": latency_ms,
                        "finding_count": len(report.findings),
                        "memory_hits": len(result.get("memory_hits") or []),
                    }
                ],
            )
        except ReviewPreflightError as exc:
            return _review_failure(
                request,
                error=f"preflight failed: {exc}",
                error_code="REVIEW_PREFLIGHT_FAILED",
            )
        except Exception as exc:  # noqa: BLE001
            message = str(exc).strip() or "Review execution failed"
            return _review_failure(
                request,
                error=message,
                error_code="REVIEW_EXECUTION_FAILED",
            )
