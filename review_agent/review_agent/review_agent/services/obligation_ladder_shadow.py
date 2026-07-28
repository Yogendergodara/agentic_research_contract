"""Phase C L1 — offline ladder shadow (default OFF; does not change returned hits)."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID

from document_core.schemas.chunk import IndexedChunk, RetrievalHit
from review_agent.clients.document_client import DocumentMCPClient
from review_agent.config import ReviewSettings
from review_agent.schemas.obligation import ContractObligation
from review_agent.schemas.routing_plan import ObligationRoutingPlan
from review_agent.services.multi_retrieval import retrieve_hybrid_attempt as _default_attempt
from review_agent.services.obligation_retrieval import (
    _apply_relevance_filter,
    _max_hit_score,
    _union_and_cap_hits,
)

AttemptFn = Callable[..., Awaitable[tuple[list[RetrievalHit], dict[str, Any]]]]


async def shadow_remaining_obligation_queries(
    client: DocumentMCPClient,
    *,
    remaining_queries: list[str],
    early_hits: list[RetrievalHit],
    tenant_id: str,
    contract_type: str | None,
    policy_type: str | None,
    filter_doc_ids: list[UUID],
    cfg: ReviewSettings,
    core,
    obligation: ContractObligation,
    plan: ObligationRoutingPlan,
    section: IndexedChunk | None,
    policy_catalog: list[dict] | None,
    start_index: int = 1,
    attempt_fn: AttemptFn | None = None,
) -> dict[str, Any]:
    """Run remaining ladder queries and score vs early-exit post-relevance set.

    Never mutates the primary retrieval result — telemetry only.
    """
    if not remaining_queries:
        return {
            "shadow_ran": False,
            "would_shadow_improve": False,
            "shadow_passes_relevance": False,
        }

    attempt = attempt_fn or _default_attempt

    async def _one(index: int, query: str) -> list[RetrievalHit]:
        hits, _step = await attempt(
            client,
            tenant_id=tenant_id,
            query=query,
            categories=[],
            contract_type=contract_type,
            policy_type=policy_type,
            filter_doc_ids=filter_doc_ids,
            category_hard_filter=False,
            attempt_index=index,
            cfg=cfg,
            core=core,
        )
        return hits

    if cfg.obligation_retrieval_parallel_queries and len(remaining_queries) > 1:
        results = await asyncio.gather(
            *[_one(start_index + i, q) for i, q in enumerate(remaining_queries)]
        )
        later_lists = list(results)
    else:
        later_lists = []
        for i, q in enumerate(remaining_queries):
            later_lists.append(await _one(start_index + i, q))

    shadow_union = _union_and_cap_hits([early_hits, *later_lists], cfg)
    shadow_relevant, _meta = _apply_relevance_filter(
        shadow_union,
        obligation=obligation,
        plan=plan,
        section=section,
        policy_catalog=policy_catalog,
        cfg=cfg,
    )
    early_relevant, _ = _apply_relevance_filter(
        early_hits,
        obligation=obligation,
        plan=plan,
        section=section,
        policy_catalog=policy_catalog,
        cfg=cfg,
    )

    shadow_score = _max_hit_score(shadow_relevant)
    early_score = _max_hit_score(early_relevant)
    improves = (len(shadow_relevant) > len(early_relevant)) or (
        len(shadow_relevant) > 0 and shadow_score > early_score + 1e-9
    )
    best_doc = ""
    if shadow_relevant:
        best = max(shadow_relevant, key=lambda h: h.score)
        best_doc = str(best.parent_chunk.document_id)

    return {
        "shadow_ran": True,
        "shadow_queries_executed": len(remaining_queries),
        "shadow_best_later_score": shadow_score,
        "shadow_best_later_doc_id": best_doc,
        "shadow_post_relevance_hit_count": len(shadow_relevant),
        "shadow_passes_relevance": len(shadow_relevant) > 0,
        "would_shadow_improve": bool(improves and shadow_relevant),
    }
