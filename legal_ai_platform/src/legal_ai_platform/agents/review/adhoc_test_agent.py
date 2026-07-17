"""Agent for Case 4 (adhoc_test) review mode.

Handles policy/contract verification over temporary, user-pasted text/policies.
Ingests policies first, runs review under the hood (Case 2), and cleans up after.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

from legal_ai_platform.agents.base.base_agent import BaseAgent
from legal_ai_platform.agents.review.review_agent import ReviewAgent
from legal_ai_platform.mcp.document_client import DocumentMCPClient
from legal_ai_platform.models.agent import AgentRequest, AgentResponse
from legal_ai_platform.models.policy_resolve import resolve_pasted_policies
from legal_ai_platform.observability.hooks import HookRegistry
from legal_ai_platform.services.adhoc_ingest import (
    AdhocIngestError,
    ingest_adhoc_policies,
    resolve_adhoc_run_context,
    reuse_adhoc_ingest,
)
from legal_ai_platform.mcp.base_client import MCPClientError
from legal_ai_platform.services.inline_contract_cleanup import (
    cleanup_inline_contract,
    persist_flag,
)
from legal_ai_platform.services.mcp_health import assert_document_mcp_ready

logger = logging.getLogger(__name__)


class AdhocTestAgent(BaseAgent):
    """Orchestrates ingestion of draft policies and triggers compliance review."""

    agent_type = "adhoc_test"

    def __init__(
        self,
        *,
        review_agent: ReviewAgent,
        document_client: DocumentMCPClient,
        sync_timeout: float = 300.0,
        health_gate_enabled: bool = True,
        health_timeout_seconds: float = 5.0,
        hooks: HookRegistry | None = None,
    ) -> None:
        super().__init__(hooks=hooks)
        self._review_agent = review_agent
        self._document_client = document_client
        self._sync_timeout = sync_timeout
        self._health_gate_enabled = health_gate_enabled
        self._health_timeout_seconds = health_timeout_seconds

    async def execute(self, request: AgentRequest) -> AgentResponse:
        context = request.effective_context()

        # 0. Resolve run key (explicit context.adhoc_run_key or new nonce)
        request_nonce = str(uuid.uuid4())
        try:
            adhoc_run_key, reuse_ingest = resolve_adhoc_run_context(
                request,
                request_nonce=request_nonce,
            )
        except ValueError as exc:
            return AgentResponse(
                agent=self.agent_type,
                task_type="review",
                success=False,
                error=str(exc),
                thread_id=request.thread_id,
            )

        # 1. Resolve inputs
        contract_text, contract_document_id = _resolve_contract_input(
            request, context, reuse_ingest=reuse_ingest
        )
        policies = _resolve_policies(request, context)

        # 2. Validate (hard fail before ingest)
        if not contract_text and not contract_document_id:
            return AgentResponse(
                agent=self.agent_type,
                task_type="review",
                success=False,
                error="contract_text or contract_document_id is required for adhoc_test",
                thread_id=request.thread_id,
            )
        if not reuse_ingest and not policies:
            return AgentResponse(
                agent=self.agent_type,
                task_type="review",
                success=False,
                error="policies[{title,text}] required for adhoc_test",
                thread_id=request.thread_id,
            )

        # 3. Ingest pasted policies (or reuse prior persist=true indexes)
        ingest_result = None
        if reuse_ingest:
            ingest_result = reuse_adhoc_ingest(request, adhoc_run_key=adhoc_run_key)
            if ingest_result is None:
                return AgentResponse(
                    agent=self.agent_type,
                    task_type="review",
                    success=False,
                    error=(
                        "adhoc_reuse_ingest: requires context.adhoc_policy_document_ids "
                        "or policy_document_ids from the prior run"
                    ),
                    thread_id=request.thread_id,
                )
        else:
            if self._health_gate_enabled:
                try:
                    await assert_document_mcp_ready(
                        self._document_client,
                        timeout_seconds=self._health_timeout_seconds,
                    )
                except MCPClientError as exc:
                    return AgentResponse(
                        agent=self.agent_type,
                        task_type="review",
                        success=False,
                        error=f"Adhoc policy ingest failed: document-mcp unavailable: {exc}",
                        thread_id=request.thread_id,
                    )
            try:
                ingest_result = await ingest_adhoc_policies(
                    tenant_id=request.tenant_id or "default",
                    adhoc_run_key=adhoc_run_key,
                    policies=policies,
                    client=self._document_client,
                    timeout=self._sync_timeout,
                )
            except AdhocIngestError as exc:
                artifacts: dict[str, Any] = {
                    "adhoc_ingest": _adhoc_ingest_artifacts(
                        ingest_result=None,
                        adhoc_run_key=adhoc_run_key,
                        request_nonce=request_nonce,
                        thread_id=request.thread_id,
                        reused=False,
                    )
                }
                artifacts["adhoc_ingest"]["partial_failure"] = True
                if exc.rollback_result:
                    artifacts["adhoc_ingest"]["rollback"] = exc.rollback_result
                return AgentResponse(
                    agent=self.agent_type,
                    task_type="review",
                    success=False,
                    error=f"Adhoc policy ingest failed: {exc}",
                    thread_id=request.thread_id,
                    artifacts=artifacts,
                )
            except Exception as exc:  # noqa: BLE001
                return AgentResponse(
                    agent=self.agent_type,
                    task_type="review",
                    success=False,
                    error=f"Adhoc policy ingest failed: {exc}",
                    thread_id=request.thread_id,
                )

        # 4. Trigger full review
        review_updates: dict[str, Any] = {
            "policy_document_ids": ingest_result.policy_document_ids,
            "policy_source": "session",
            "thread_id": adhoc_run_key,
        }
        if contract_document_id and not contract_text:
            review_updates["contract_document_id"] = contract_document_id
        elif contract_text:
            review_updates["contract_text"] = contract_text
        review_request = request.model_copy(update=review_updates)

        response = await self._review_agent.execute(review_request)

        # 5. Cleanup — fresh ingest only. Reuse never deletes shared indexes.
        persist = persist_flag(request)
        tenant_id = request.tenant_id or "default"
        policy_cleanup_meta: dict[str, Any] = {}
        contract_cleanup_meta: dict[str, Any] = {}
        adhoc_cleanup = _adhoc_cleanup_decision(
            persist=persist,
            reuse_ingest=reuse_ingest,
        )

        if adhoc_cleanup["attempted"]:
            from legal_ai_platform.services.adhoc_policy_cleanup import cleanup_adhoc_policies

            policy_cleanup_meta = await cleanup_adhoc_policies(
                tenant_id=tenant_id,
                policy_refs=ingest_result.policy_refs,
                client=self._document_client,
            )
            adhoc_cleanup["policies_cleaned"] = not bool(policy_cleanup_meta.get("failed"))
            # Contract temp only on failure + text-only path (never delete contract_document_id).
            if not response.success and contract_text and not contract_document_id:
                contract_cleanup_meta = await cleanup_inline_contract(
                    tenant_id=tenant_id,
                    thread_id=adhoc_run_key,
                    client=self._document_client,
                )
                adhoc_cleanup["contract_temp_cleaned"] = bool(
                    contract_cleanup_meta.get("contract_cleaned_up")
                )

        # 6. Merge artifacts
        merged_artifacts = dict(response.artifacts or {})
        merged_artifacts["adhoc_ingest"] = _adhoc_ingest_artifacts(
            ingest_result=ingest_result,
            adhoc_run_key=adhoc_run_key,
            request_nonce=request_nonce,
            thread_id=request.thread_id,
            reused=reuse_ingest,
        )
        merged_artifacts["adhoc_cleanup"] = adhoc_cleanup
        if policy_cleanup_meta:
            merged_artifacts["policy_cleanup"] = policy_cleanup_meta
        if contract_cleanup_meta:
            merged_artifacts["contract_cleanup"] = contract_cleanup_meta
        cleanup_warnings = _cleanup_warnings(policy_cleanup_meta, contract_cleanup_meta)
        if cleanup_warnings:
            merged_artifacts["cleanup_warnings"] = cleanup_warnings
        if response.success and cleanup_warnings:
            merged_artifacts["adhoc_cleanup_incomplete"] = True

        return AgentResponse(
            agent=self.agent_type,
            task_type="review",
            output=response.output,
            artifacts=merged_artifacts,
            events=response.events,
            error=response.error,
            success=response.success,
            thread_id=request.thread_id,
        )


def _resolve_contract_input(
    request: AgentRequest,
    context: dict[str, Any],
    *,
    reuse_ingest: bool,
) -> tuple[str, str | None]:
    session_block = context.get("session") or {}
    matter = session_block.get("matter") or {}
    adhoc_matter = matter.get("adhoc") if isinstance(matter.get("adhoc"), dict) else {}

    text = _resolve_contract_text(request, context)
    doc_id = (
        request.contract_document_id
        or context.get("contract_document_id")
        or matter.get("contract_document_id")
    )
    doc_id = str(doc_id).strip() if doc_id else None

    if reuse_ingest and not text and not doc_id:
        persisted = adhoc_matter.get("contract_document_id")
        if persisted:
            doc_id = str(persisted).strip() or None

    return text, doc_id


def _adhoc_cleanup_decision(*, persist: bool, reuse_ingest: bool) -> dict[str, Any]:
    """Decide whether this Case 4 run may delete temp indexes.

    Reuse never cleans up — shared persist=true indexes are client-owned.
    """
    meta: dict[str, Any] = {
        "attempted": False,
        "reuse_ingest": reuse_ingest,
        "persist": persist,
        "policies_cleaned": False,
        "contract_temp_cleaned": False,
        "skipped_reason": None,
    }
    if persist:
        meta["skipped_reason"] = "persist_true"
        return meta
    if reuse_ingest:
        meta["skipped_reason"] = "reused_ingest"
        return meta
    meta["attempted"] = True
    return meta


def _cleanup_warnings(
    policy_cleanup: dict[str, Any],
    contract_cleanup: dict[str, Any],
) -> list[str]:
    warnings: list[str] = []
    for item in policy_cleanup.get("failed") or []:
        if isinstance(item, dict):
            warnings.append(f"policy cleanup failed for {item.get('ref')}: {item.get('error')}")
    if contract_cleanup and not contract_cleanup.get("contract_cleaned_up"):
        err = contract_cleanup.get("error") or "contract temp index not deleted"
        warnings.append(f"contract cleanup incomplete: {err}")
    return warnings


def _resolve_contract_text(request: AgentRequest, context: dict[str, Any]) -> str:
    session_block = context.get("session") or {}
    matter = session_block.get("matter") or {}
    raw = (
        request.contract_text
        or context.get("contract_text")
        or matter.get("contract_text")
        or ""
    )
    return str(raw).strip()


def _resolve_policies(request: AgentRequest, context: dict[str, Any]):
    return resolve_pasted_policies(request, context)


def _adhoc_ingest_artifacts(
    *,
    ingest_result: Any,
    adhoc_run_key: str,
    request_nonce: str,
    thread_id: str | None,
    reused: bool,
) -> dict[str, Any]:
    artifacts: dict[str, Any] = {
        "adhoc_run_key": adhoc_run_key,
        "storage_thread_id": adhoc_run_key,
        "request_nonce": request_nonce,
        "thread_id": thread_id,
        "reused_ingest": reused,
    }
    if ingest_result is not None:
        artifacts["policy_document_ids"] = ingest_result.policy_document_ids
        artifacts["policy_refs"] = ingest_result.policy_refs
    return artifacts
