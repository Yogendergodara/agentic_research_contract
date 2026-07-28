"""FG2 — Scoped DPA/Privacy re-retrieve (production-safe, default OFF).

Runs on the async obligation retrieve path only (never sync compare hit filter).
When enabled and allowlisted: if preferred privacy/DPA hits are missing, retrieve
once with candidate_doc_ids=[preferred_id] only. Never fall back to wrong-doc hits.
"""

from __future__ import annotations

from typing import Any, Literal

from review_agent.clients.document_client import DocumentMCPClient
from review_agent.config import ReviewSettings
from review_agent.schemas.obligation import ContractObligation
from review_agent.schemas.obligation_retrieval import ObligationRetrievalBundle
from review_agent.schemas.routing_plan import CatalogMatchResult, ObligationRoutingPlan
from review_agent.services.catalog_prefer_hits import (
    dimension_in_prefer_allowlist,
    resolve_preferred_privacy_doc_id,
)
from review_agent.services.obligation_retrieval import retrieve_for_obligation

RerestrieveOutcome = Literal[
    "skipped",
    "already_has_preferred",
    "filtered_to_preferred",
    "rerestrieved",
    "empty_after_rerestrieve",
]


def _hits_for_doc(hits: list[Any], doc_id: str) -> list[Any]:
    return [
        hit
        for hit in hits
        if str(getattr(getattr(hit, "parent_chunk", None), "document_id", "") or "")
        == doc_id
    ]


async def maybe_rerestrieve_preferred_privacy(
    client: DocumentMCPClient,
    *,
    obligation: ContractObligation,
    plan: ObligationRoutingPlan,
    match: CatalogMatchResult,
    bundle: ObligationRetrievalBundle,
    tenant_id: str,
    contract_type: str | None,
    policy_type: str | None,
    settings: ReviewSettings,
    policy_catalog: list[dict] | None,
    section: Any | None = None,
) -> tuple[ObligationRetrievalBundle, dict[str, Any]]:
    """Optionally replace bundle hits with preferred-doc-only retrieval (FG2)."""
    meta: dict[str, Any] = {
        "outcome": "skipped",
        "preferred_doc_id": "",
        "preferred_title": "",
    }
    if not bool(getattr(settings, "compare_prefer_privacy_rerestrieve", False)):
        return bundle, meta
    if bundle.skipped_reason:
        return bundle, meta
    if not dimension_in_prefer_allowlist(
        obligation_type=str(obligation.obligation_type or ""),
        concepts=list(plan.concepts or []),
    ):
        meta["outcome"] = "skipped"
        meta["skip_reason"] = "dim_not_allowlisted"
        return bundle, meta

    preferred_id, preferred_title = resolve_preferred_privacy_doc_id(
        match, policy_catalog
    )
    if not preferred_id:
        meta["skip_reason"] = "no_preferred_privacy_doc"
        return bundle, meta

    meta["preferred_doc_id"] = preferred_id
    meta["preferred_title"] = preferred_title

    existing = list(bundle.policy_hits or [])
    preferred_hits = _hits_for_doc(existing, preferred_id)
    if preferred_hits:
        # Keep preferred only so evidence scores are not dominated by wrong-doc hits.
        updated = bundle.model_copy(
            update={
                "policy_hits": preferred_hits,
                "retrieval_meta": {
                    **dict(bundle.retrieval_meta or {}),
                    "compare_prefer_privacy_rerestrieve": {
                        **meta,
                        "outcome": "filtered_to_preferred",
                        "preferred_hit_count": len(preferred_hits),
                    },
                },
            }
        )
        meta["outcome"] = "filtered_to_preferred"
        meta["preferred_hit_count"] = len(preferred_hits)
        return updated, meta

    narrowed = match.model_copy(update={"candidate_doc_ids": [preferred_id]})
    scoped = await retrieve_for_obligation(
        client,
        obligation=obligation,
        plan=plan,
        match=narrowed,
        tenant_id=tenant_id,
        contract_type=contract_type,
        policy_type=policy_type,
        settings=settings,
        policy_catalog=policy_catalog,
        expand_mode=True,
        extra_doc_ids=None,
        section=section,
        section_bundle=None,
    )
    scoped_hits = _hits_for_doc(list(scoped.policy_hits or []), preferred_id)
    outcome: RerestrieveOutcome = (
        "rerestrieved" if scoped_hits else "empty_after_rerestrieve"
    )
    meta["outcome"] = outcome
    meta["preferred_hit_count"] = len(scoped_hits)
    meta["scoped_skipped_reason"] = scoped.skipped_reason or ""

    updated = bundle.model_copy(
        update={
            # Replace — never merge wrong-doc hits back in.
            "policy_hits": scoped_hits,
            "skipped_reason": bundle.skipped_reason,
            "retrieval_meta": {
                **dict(bundle.retrieval_meta or {}),
                **dict(scoped.retrieval_meta or {}),
                "compare_prefer_privacy_rerestrieve": dict(meta),
                "fg2_scoped_rerestrieve": True,
            },
        }
    )
    return updated, meta
