"""Ingest pasted (adhoc) policies into document-mcp for Case 4 adhoc_test.

Uses sync_policies per policy so ingest_policy_structured runs (category tagging).
Partial failures roll back already-ingested refs via delete_policy.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Any

from document_core.schemas.policy_sync import PolicySyncInput, SyncPoliciesRequest
from legal_ai_platform.mcp.document_client import DocumentMCPClient
from legal_ai_platform.models.agent import AgentRequest, PolicyInput
from legal_ai_platform.models.policy_resolve import policies_from_request_layer

ADHOC_POLICY_REF_PREFIX = "adhoc-policy-"


@dataclass(frozen=True)
class AdhocIngestResult:
    """Successful ingest outcome for all pasted policies."""

    policy_document_ids: list[str]
    policy_refs: list[str]
    policies: list[dict[str, Any]] = field(default_factory=list)


def slug_thread_base(raw: str) -> str:
    """Slug + short sha256 suffix — avoids truncation-only collisions on long thread ids."""
    slug = re.sub(r"[^a-z0-9]+", "-", raw.lower()).strip("-")[:40]
    digest = hashlib.sha256(raw.encode()).hexdigest()[:6]
    return f"{slug}-{digest}" if slug else digest


def resolve_adhoc_run_key(request: AgentRequest, *, request_nonce: str) -> str:
    """Unique key for one Case 4 execute call.

    thread_id is for tracing; the per-request nonce ensures concurrent calls on the
    same thread_id get separate storage refs (no cross-request cleanup collisions).
    """
    raw = str(request.thread_id or (request.context or {}).get("adhoc_run_id") or "").strip()
    if not raw:
        raise ValueError("thread_id or context.adhoc_run_id is required for adhoc_test")
    base = slug_thread_base(raw)
    return f"{base}-{request_nonce[:8]}"


def resolve_adhoc_run_context(
    request: AgentRequest,
    *,
    request_nonce: str,
) -> tuple[str, bool]:
    """Return (adhoc_run_key, reuse_ingest).

    Explicit ``context.adhoc_run_key``:
    - with new pasted policies and no ``adhoc_reuse_ingest`` → error (no overwrite)
    - with no new paste → auto reuse
    """
    context = request.effective_context()
    explicit = str(context.get("adhoc_run_key") or "").strip()
    if explicit:
        has_new_policies = policies_from_request_layer(request, context) is not None
        reuse_flag = bool(context.get("adhoc_reuse_ingest"))
        if has_new_policies and not reuse_flag:
            raise ValueError(
                "Cannot combine context.adhoc_run_key with new pasted policies. "
                "Omit adhoc_run_key for a fresh ingest, or set adhoc_reuse_ingest=true."
            )
        return explicit, reuse_flag or not has_new_policies
    return resolve_adhoc_run_key(request, request_nonce=request_nonce), False


def _adhoc_matter_block(context: dict[str, Any]) -> dict[str, Any]:
    session_block = context.get("session") or {}
    matter = session_block.get("matter") or {}
    adhoc = matter.get("adhoc")
    return adhoc if isinstance(adhoc, dict) else {}


def reuse_adhoc_ingest(request: AgentRequest, *, adhoc_run_key: str) -> AdhocIngestResult | None:
    """Build ingest result from prior run artifacts when reusing persisted indexes."""
    context = request.effective_context()
    adhoc_matter = _adhoc_matter_block(context)
    raw_ids = (
        request.policy_document_ids
        or context.get("adhoc_policy_document_ids")
        or context.get("policy_document_ids")
        or adhoc_matter.get("policy_document_ids")
        or []
    )
    raw_refs = list(
        context.get("adhoc_policy_refs") or adhoc_matter.get("policy_refs") or []
    )
    policy_ids = [str(doc_id).strip() for doc_id in raw_ids if str(doc_id).strip()]
    if not policy_ids:
        return None
    if not raw_refs:
        raw_refs = [f"{ADHOC_POLICY_REF_PREFIX}{adhoc_run_key}-{i}" for i in range(1, len(policy_ids) + 1)]
    return AdhocIngestResult(
        policy_document_ids=policy_ids,
        policy_refs=raw_refs[: len(policy_ids)],
    )


async def _ingest_one_policy(
    client: DocumentMCPClient,
    *,
    tenant_id: str,
    ref: str,
    title: str,
    text: str,
    timeout: float | None = None,
) -> str:
    """Ingest one pasted policy via sync_policies (structured path + category tags)."""
    response = await client.sync_policies(
        SyncPoliciesRequest(
            tenant_id=tenant_id,
            policies=[
                PolicySyncInput(
                    policy_ref=ref,
                    title=title,
                    text=text,
                )
            ],
            replace_policies=False,
            source="adhoc_test",
        ),
        timeout=timeout,
    )
    if not response.policies:
        raise RuntimeError(f"sync_policies returned no results for ref {ref}")
    return str(response.policies[0].document_id)


class AdhocIngestError(Exception):
    """Raised when adhoc policy ingest fails, carrying optional rollback results."""

    def __init__(self, message: str, rollback_result: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.rollback_result = rollback_result


async def ingest_adhoc_policies(
    tenant_id: str,
    adhoc_run_key: str,
    policies: list[PolicyInput],
    client: DocumentMCPClient,
    *,
    timeout: float | None = None,
) -> AdhocIngestResult:
    """Ingest all pasted policies, one by one. Rollback on partial failure.

    Raises AdhocIngestError on ingest failure (after rollback); caller should return an error response.
    """
    if not policies:
        raise ValueError("policies[{title,text}] required for adhoc_test — list is empty")

    ingested_refs: list[str] = []
    ingested_ids: list[str] = []
    per_policy: list[dict[str, Any]] = []

    try:
        for i, policy in enumerate(policies, start=1):
            text = (policy.text or "").strip()
            title = (policy.title or f"Policy {i}").strip()
            if not text:
                raise ValueError(
                    f"policies[{i - 1}].text is empty — all pasted policies must have non-empty text"
                )
            ref = f"{ADHOC_POLICY_REF_PREFIX}{adhoc_run_key}-{i}"
            doc_id = await _ingest_one_policy(
                client,
                tenant_id=tenant_id,
                ref=ref,
                title=title,
                text=text,
                timeout=timeout,
            )
            ingested_refs.append(ref)
            ingested_ids.append(doc_id)
            per_policy.append({"ref": ref, "document_id": doc_id, "title": title})
    except Exception as exc:
        rollback = None
        if ingested_refs:
            from legal_ai_platform.services.adhoc_policy_cleanup import cleanup_adhoc_policies

            rollback = await cleanup_adhoc_policies(tenant_id, ingested_refs, client)
            if rollback.get("failed"):
                import logging

                logging.getLogger(__name__).warning(
                    "adhoc ingest rollback incomplete (orphaned refs): %s",
                    rollback["failed"],
                )
        raise AdhocIngestError(str(exc), rollback_result=rollback) from exc

    return AdhocIngestResult(
        policy_document_ids=ingested_ids,
        policy_refs=ingested_refs,
        policies=per_policy,
    )
