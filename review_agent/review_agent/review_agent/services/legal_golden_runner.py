"""Phase 6 live eval helpers — no temp_java_sync imports."""

from __future__ import annotations

import os
import time
from typing import Any

from document_core.schemas.policy_sync import SyncPoliciesRequest
from document_core.services.policy_sync import policy_sync_input_from_dict
from review_agent.clients.document_client import DocumentMCPClient
from review_agent.graph.review_graph import run_review


def document_mcp_base_url_from_env() -> str:
    """Resolve Document MCP URL for golden --execute (matches platform default)."""
    url = (
        os.environ.get("DOCUMENT_SERVER_URL")
        or os.environ.get("DOCUMENT_MCP_URL")
        or "http://localhost:8003"
    ).strip()
    if not url:
        raise RuntimeError("DOCUMENT_SERVER_URL is not set")
    return url


def create_document_mcp_client() -> DocumentMCPClient:
    return DocumentMCPClient(document_mcp_base_url_from_env())


def policy_document_ids_from_sync(sync: dict[str, Any]) -> list[str]:
    return [p["document_id"] for p in sync.get("policies") or [] if p.get("document_id")]


async def sync_pack_policies(
    client: DocumentMCPClient,
    *,
    tenant_id: str,
    policies: list[dict[str, Any]],
    replace_policies: bool = True,
) -> dict[str, Any]:
    response = await client.sync_policies(
        SyncPoliciesRequest(
            tenant_id=tenant_id,
            policies=[policy_sync_input_from_dict(p) for p in policies],
            replace_policies=replace_policies,
            source="legal-golden-v1",
        )
    )
    return response.model_dump(mode="json")


async def run_direct_case2_review(
    client: DocumentMCPClient,
    *,
    tenant_id: str,
    contract_text: str,
    contract_title: str,
    contract_type: str,
    query: str,
    policy_document_ids: list[str],
) -> tuple[dict[str, Any], float]:
    started = time.perf_counter()
    review = await run_review(
        client=client,
        tenant_id=tenant_id,
        contract_text=contract_text,
        contract_title=contract_title,
        contract_type=contract_type,
        policy_document_ids=policy_document_ids,
        policy_scope="request",
    )
    elapsed = time.perf_counter() - started
    if isinstance(review, dict):
        review = dict(review)
        review["elapsed_seconds"] = round(elapsed, 2)
        stats = review.get("compliance_stats") or {}
        timed_out = bool(isinstance(stats, dict) and stats.get("review_timeout"))
        if timed_out:
            review["incomplete"] = True
            review.setdefault(
                "incomplete_reasons",
                [f"review_timeout after {stats.get('review_timeout_seconds')}s"],
            )
            review["response_usable"] = False
        else:
            md = str(review.get("summary_markdown") or "")
            review["response_usable"] = (
                not review.get("incomplete") and "**REVIEW INCOMPLETE:**" not in md
            )
    return review, elapsed
