"""Scoped obligation retrieval inside R3 candidate fence (Phase R4 / Phase C)."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any
from uuid import UUID

from document_core.config import get_settings as get_core_settings
from document_core.schemas.chunk import IndexedChunk, RetrievalHit
from review_agent.clients.document_client import DocumentMCPClient
from review_agent.config import ReviewSettings, get_settings
from review_agent.schemas.obligation import ContractObligation
from review_agent.schemas.obligation_retrieval import ObligationRetrievalBundle
from review_agent.schemas.routing_plan import CatalogMatchResult, ObligationRoutingPlan
from review_agent.schemas.section_retrieval import SectionRetrievalBundle
from review_agent.services.ipc3_gates import boilerplate_substantive_override
from review_agent.services.multi_retrieval import retrieve_hybrid_attempt
from review_agent.services.obligation_coverage import obligation_hits_coverage_ok
from review_agent.services.obligation_relevance import obligation_relevance_categories
from review_agent.services.pipeline_mode import parallel_pipeline_active
from review_agent.services.policy_coverage import catalog_doc_categories
from review_agent.services.retrieval_relevance import filter_hits_by_relevance, relevance_filter_kwargs


def _unique_queries(*parts: list[str] | str | None, cap: int) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for part in parts:
        if isinstance(part, str):
            items = [part]
        else:
            items = list(part or [])
        for item in items:
            query = str(item).strip()
            if not query or query in seen:
                continue
            seen.add(query)
            ordered.append(query)
            if len(ordered) >= cap:
                return ordered
    return ordered


def _union_hits(*hit_lists: list[RetrievalHit]) -> list[RetrievalHit]:
    merged: dict[str, RetrievalHit] = {}
    for hits in hit_lists:
        for hit in hits:
            key = hit.parent_chunk.chunk_id
            existing = merged.get(key)
            if existing is None or hit.score > existing.score:
                merged[key] = hit
    return sorted(merged.values(), key=lambda h: h.score, reverse=True)


def _diverse_top_k(
    hits: list[RetrievalHit],
    top_k: int,
    *,
    max_per_document: int,
) -> list[RetrievalHit]:
    doc_count: dict[str, int] = {}
    selected: list[RetrievalHit] = []
    for hit in hits:
        doc_id = str(hit.parent_chunk.document_id)
        if doc_count.get(doc_id, 0) >= max_per_document:
            continue
        doc_count[doc_id] = doc_count.get(doc_id, 0) + 1
        selected.append(hit)
        if len(selected) >= top_k:
            break
    return selected


def _max_hit_score(hits: list[RetrievalHit]) -> float:
    if not hits:
        return 0.0
    return max(hit.score for hit in hits)


def _retrieval_hits_sufficient(hits: list[RetrievalHit], cfg: ReviewSettings) -> bool:
    """Align with evidence_sufficiency hit-count/score gates (PF-1B ladder early-exit)."""
    if len(hits) < cfg.evidence_min_hits:
        return False
    return _max_hit_score(hits) >= cfg.evidence_min_score


def _ladder_exit_sufficient(hits: list[RetrievalHit], cfg: ReviewSettings) -> bool:
    """Ladder/reuse exit floor (C2). None → same as evidence_min_score via _retrieval_hits_sufficient."""
    floor = cfg.obligation_retrieval_ladder_exit_min_score
    if floor is None:
        return _retrieval_hits_sufficient(hits, cfg)
    if len(hits) < cfg.evidence_min_hits:
        return False
    return _max_hit_score(hits) >= floor


def _coverage_ok_or_disabled(
    hits: list[RetrievalHit],
    *,
    obligation: ContractObligation,
    plan: ObligationRoutingPlan,
    section: IndexedChunk | None,
    settings: ReviewSettings,
    policy_catalog: list[dict] | None,
) -> bool:
    """C3: when flag OFF, always True (no behavior change)."""
    if not settings.obligation_retrieval_family_coverage_exit_enabled:
        return True
    return obligation_hits_coverage_ok(
        hits,
        obligation=obligation,
        plan=plan,
        section=section,
        settings=settings,
        policy_catalog=policy_catalog,
    )


def _union_and_cap_hits(
    per_query_hits: list[list[RetrievalHit]],
    cfg: ReviewSettings,
) -> list[RetrievalHit]:
    hits = _union_hits(*per_query_hits)
    hits = _diverse_top_k(
        hits,
        top_k=cfg.obligation_retrieval_union_top_k,
        max_per_document=cfg.retrieval_max_hits_per_document,
    )
    return hits[: cfg.retrieval_final_top_k]


def _apply_relevance_filter(
    hits: list[RetrievalHit],
    *,
    obligation: ContractObligation,
    plan: ObligationRoutingPlan,
    section: IndexedChunk | None,
    policy_catalog: list[dict] | None,
    cfg: ReviewSettings,
) -> tuple[list[RetrievalHit], dict[str, Any]]:
    relevance_meta: dict[str, Any] = {}
    if not hits or not cfg.retrieval_relevance_gate_enabled:
        return hits, relevance_meta

    section_title = (
        (section.title or "")[:120] if section else (obligation.text or "")[:120]
    )
    categories, cat_source = obligation_relevance_categories(
        plan=plan,
        obligation=obligation,
        section=section,
        settings=cfg,
    )
    catalog_cats = catalog_doc_categories(policy_catalog or [])
    if cfg.retrieval_coverage_filter_aligned:
        kw = relevance_filter_kwargs(cfg, stage="retrieval")
        kw["keep_best_fallback"] = cfg.obligation_retrieval_keep_best_fallback
        if cat_source == "general_fallback":
            kw["require_specific_overlap"] = False
    else:
        relevance_floor = max(
            cfg.retrieval_relevance_min_score,
            cfg.compare_hit_min_relevance_score,
        )
        kw = {
            "min_score": relevance_floor,
            "keep_best_fallback": cfg.obligation_retrieval_keep_best_fallback,
            "require_specific_overlap": False,
        }
    if cfg.obligation_relevance_fallback_on_overlap_miss:
        kw["fallback_on_overlap_miss"] = True
    relevant, dropped = filter_hits_by_relevance(
        hits,
        section_categories=categories,
        section_title=section_title,
        doc_catalog_categories=catalog_cats or None,
        **kw,
    )
    if relevant:
        relevance_meta["relevance_dropped"] = len(dropped)
        hits = relevant
    if cfg.retrieval_coverage_filter_aligned and hits:
        relevance_meta["relevance_gate_applied"] = True
    if categories:
        relevance_meta["relevance_categories"] = categories
        relevance_meta["relevance_category_source"] = cat_source
    if cat_source == "general_fallback":
        relevance_meta["obligation_relevance_general_fallback"] = True
    return hits, relevance_meta


def _seed_hits_from_section_bundle(
    section_bundle: SectionRetrievalBundle,
    fence_doc_ids: list[str],
) -> list[RetrievalHit]:
    fence = {str(doc_id).strip() for doc_id in fence_doc_ids if str(doc_id).strip()}
    if not fence:
        return []
    return [
        hit
        for hit in section_bundle.policy_hits
        if str(hit.parent_chunk.document_id) in fence
    ]


def _mso_lite_filter_seeds(
    seeded_hits: list[RetrievalHit],
    *,
    section_bundle: SectionRetrievalBundle | None,
    section: IndexedChunk | None,
    settings: ReviewSettings,
    policy_catalog: list[Any] | None,
) -> list[RetrievalHit]:
    """Score + family filter for MSO-Lite union (never re-introduce junk unchecked)."""
    from review_agent.services.retrieval_relevance import is_incompatible_hit

    min_score = float(settings.evidence_min_score)
    cats = list(section_bundle.categories) if section_bundle is not None else []
    title = ""
    body = ""
    if section is not None:
        title = str(section.title or section.section_id or "")
        body = str(section.text or "")
    elif section_bundle is not None:
        title = str(section_bundle.section_id or "")
    doc_cats = (
        catalog_doc_categories(list(policy_catalog or [])) if policy_catalog else None
    )
    kept: list[RetrievalHit] = []
    for hit in seeded_hits:
        if float(hit.score or 0.0) < min_score:
            continue
        if is_incompatible_hit(
            cats,
            title,
            hit,
            doc_catalog_categories=doc_cats,
            settings=settings,
            section_body=body,
        ):
            continue
        kept.append(hit)
    return kept


def _maybe_mso_lite_union(
    hits_raw: list[RetrievalHit],
    *,
    seeded_hits: list[RetrievalHit],
    seeded_accepted: bool,
    reuse_meta: dict[str, Any],
    section_bundle: SectionRetrievalBundle | None,
    section: IndexedChunk | None,
    cfg: ReviewSettings,
    policy_catalog: list[Any] | None,
) -> list[RetrievalHit]:
    """When early seed-accept fails, optionally union filtered section seeds (flag OFF = noop)."""
    if seeded_hits and not seeded_accepted:
        reuse_meta["section_hit_reuse_rejected"] = True
    if not (
        bool(getattr(cfg, "mso_lite_enabled", False))
        and seeded_hits
        and not seeded_accepted
    ):
        return hits_raw
    lite = _mso_lite_filter_seeds(
        seeded_hits,
        section_bundle=section_bundle,
        section=section,
        settings=cfg,
        policy_catalog=policy_catalog,
    )
    reuse_meta["mso_lite_enabled"] = True
    reuse_meta["mso_lite_seed_filtered"] = len(lite)
    reuse_meta["mso_lite_seed_dropped"] = max(0, len(seeded_hits) - len(lite))
    if not lite:
        reuse_meta["mso_lite_union_added"] = 0
        return hits_raw
    before = {str(h.parent_chunk.chunk_id) for h in hits_raw}
    merged = _union_and_cap_hits([hits_raw, lite], cfg)
    reuse_meta["mso_lite_union_added"] = sum(
        1 for h in lite if str(h.parent_chunk.chunk_id) not in before
    )
    return merged


def should_skip_obligation_for_resolved_section(
    *,
    tenant_id: str,
    plan: ObligationRoutingPlan,
    match: CatalogMatchResult,
    section_bundle: SectionRetrievalBundle | None,
    settings: ReviewSettings,
) -> bool:
    """PF-1C-2: skip obligation MCP when section path already has strong policy hits."""
    if not settings.obligation_retrieval_skip_resolved_sections:
        return False
    # OB-01: parallel_hybrid runs obligation retrieval before section compare — hits ≠ resolved.
    if (
        settings.obligation_skip_resolved_parallel_guard
        and tenant_id
        and parallel_pipeline_active(tenant_id, settings)
    ):
        return False
    if plan.routing_source == "skipped_boilerplate":
        return False
    if (
        match.route_decision == "compare"
        and match.confidence >= settings.routing_compare_min_confidence
    ):
        return False
    if section_bundle is None or not section_bundle.policy_hits:
        return False
    meta = section_bundle.retrieval_meta or {}
    if meta.get("skipped_reason") == "boilerplate" or meta.get("substantive") is False:
        return False
    if meta.get("coverage_gate_ipc") or meta.get("incompatible_family"):
        return False
    if len(section_bundle.policy_hits) < settings.evidence_min_hits:
        return False
    return _max_hit_score(section_bundle.policy_hits) >= settings.evidence_min_score


def _fence_meta(match: CatalogMatchResult) -> dict[str, Any]:
    """Consume Phase B fenced_catalog_miss (C4 / FENCE) — telemetry only."""
    if match.fenced_catalog_miss:
        return {"fenced_catalog_miss": True}
    return {}


def _ladder_exit_meta(
    *,
    raw_hits: list[RetrievalHit],
    post_hits: list[RetrievalHit],
    queries_planned: int,
    queries_executed: int,
    exit_before_relevance: bool,
) -> dict[str, Any]:
    """C1 early-exit telemetry (always when ladder_early_exit)."""
    meta: dict[str, Any] = {
        "exit_before_relevance": exit_before_relevance,
        "ladder_exit_raw_hit_count": len(raw_hits),
        "ladder_exit_raw_max_score": _max_hit_score(raw_hits),
        "remaining_queries_skipped": max(0, queries_planned - queries_executed),
        "post_relevance_hit_count": len(post_hits),
        "post_relevance_max_score": _max_hit_score(post_hits),
    }
    if exit_before_relevance and len(post_hits) == 0:
        meta["ladder_early_exit_pre_relevance_empty"] = True
    return meta


async def _run_obligation_queries(
    client: DocumentMCPClient,
    *,
    queries: list[str],
    tenant_id: str,
    contract_type: str | None,
    policy_type: str | None,
    filter_doc_ids: list[UUID],
    cfg: ReviewSettings,
    core,
    allow_early_exit: bool = True,
    exit_predicate: Callable[[list[RetrievalHit]], bool] | None = None,
) -> tuple[list[list[RetrievalHit]], list[dict[str, Any]], list[str], dict[str, Any]]:
    if not queries:
        return [], [], [], {}

    per_query_hits: list[list[RetrievalHit]] = []
    query_steps: list[dict[str, Any]] = []
    executed: list[str] = []
    run_meta: dict[str, Any] = {
        "queries_planned": len(queries),
        "queries_executed": 0,
        "ladder_early_exit": False,
        "parallel_query_batch": False,
    }

    def _exit_ok(hits: list[RetrievalHit]) -> bool:
        if exit_predicate is not None:
            return exit_predicate(hits)
        return _ladder_exit_sufficient(hits, cfg)

    async def _one(index: int, query: str) -> tuple[list[RetrievalHit], dict[str, Any]]:
        return await retrieve_hybrid_attempt(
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

    async def _append(index: int, query: str) -> None:
        hits, step = await _one(index, query)
        per_query_hits.append(hits)
        query_steps.append(step)
        executed.append(query)

    if cfg.obligation_retrieval_adaptive_ladder:
        await _append(0, queries[0])
        merged = _union_and_cap_hits(per_query_hits, cfg)
        if len(queries) == 1 or (allow_early_exit and _exit_ok(merged)):
            if len(queries) > 1 and allow_early_exit and _exit_ok(merged):
                run_meta["ladder_early_exit"] = True
            run_meta["queries_executed"] = len(executed)
            return per_query_hits, query_steps, executed, run_meta

        remaining = list(enumerate(queries[1:], start=1))
        if cfg.obligation_retrieval_parallel_queries and len(remaining) > 1:
            run_meta["parallel_query_batch"] = True
            results = await asyncio.gather(*[_one(i, q) for i, q in remaining])
            for (i, q), (hits, step) in zip(remaining, results, strict=True):
                per_query_hits.append(hits)
                query_steps.append(step)
                executed.append(q)
        else:
            for i, q in remaining:
                await _append(i, q)
    elif cfg.obligation_retrieval_parallel_queries and len(queries) > 1:
        run_meta["parallel_query_batch"] = True
        results = await asyncio.gather(*[_one(i, q) for i, q in enumerate(queries)])
        for (i, q), (hits, step) in zip(enumerate(queries), results, strict=True):
            per_query_hits.append(hits)
            query_steps.append(step)
            executed.append(q)
    else:
        for index, query in enumerate(queries):
            await _append(index, query)

    run_meta["queries_executed"] = len(executed)
    return per_query_hits, query_steps, executed, run_meta


async def _maybe_shadow_remaining(
    client: DocumentMCPClient,
    *,
    queries: list[str],
    executed_queries: list[str],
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
) -> dict[str, Any]:
    if not cfg.obligation_retrieval_ladder_shadow_enabled:
        return {}
    remaining = queries[len(executed_queries) :]
    if not remaining:
        return {"shadow_ran": False, "would_shadow_improve": False}
    # Lazy import avoids circular import at module load.
    from review_agent.services.obligation_ladder_shadow import (
        shadow_remaining_obligation_queries,
    )

    return await shadow_remaining_obligation_queries(
        client,
        remaining_queries=remaining,
        early_hits=early_hits,
        tenant_id=tenant_id,
        contract_type=contract_type,
        policy_type=policy_type,
        filter_doc_ids=filter_doc_ids,
        cfg=cfg,
        core=core,
        obligation=obligation,
        plan=plan,
        section=section,
        policy_catalog=policy_catalog,
        start_index=len(executed_queries),
        attempt_fn=retrieve_hybrid_attempt,
    )


async def retrieve_for_obligation(
    client: DocumentMCPClient,
    *,
    obligation: ContractObligation,
    plan: ObligationRoutingPlan,
    match: CatalogMatchResult,
    tenant_id: str,
    contract_type: str | None,
    policy_type: str | None,
    settings: ReviewSettings | None = None,
    policy_catalog: list[dict] | None = None,
    expand_mode: bool = False,
    extra_doc_ids: list[str] | None = None,
    extra_queries: list[str] | None = None,
    section: IndexedChunk | None = None,
    section_bundle: SectionRetrievalBundle | None = None,
) -> ObligationRetrievalBundle:
    cfg = settings or get_settings()
    core = get_core_settings()

    if plan.routing_source == "skipped_boilerplate":
        if not boilerplate_substantive_override(obligation, plan, cfg):
            return ObligationRetrievalBundle(
                obligation_id=obligation.obligation_id,
                section_id=obligation.section_id,
                concepts=list(plan.concepts),
                skipped_reason="boilerplate",
                retrieval_meta=_fence_meta(match),
            )

    skip_preflight = (
        match.route_decision == "ipc"
        and (
            not cfg.evidence_compare_on_catalog_candidates
            or not match.candidate_doc_ids
        )
    )
    if skip_preflight:
        return ObligationRetrievalBundle(
            obligation_id=obligation.obligation_id,
            section_id=obligation.section_id,
            concepts=list(plan.concepts),
            skipped_reason="ipc_preflight",
            retrieval_meta=_fence_meta(match),
        )

    candidate_doc_ids = list(
        dict.fromkeys(
            [doc_id for doc_id in match.candidate_doc_ids if str(doc_id).strip()]
            + [doc_id for doc_id in (extra_doc_ids or []) if str(doc_id).strip()]
        )
    )
    if not candidate_doc_ids:
        return ObligationRetrievalBundle(
            obligation_id=obligation.obligation_id,
            section_id=obligation.section_id,
            concepts=list(plan.concepts),
            skipped_reason="empty_fence",
            retrieval_meta=_fence_meta(match),
        )

    # RW1 — consent Privacy/DPA retrieve bias (flag OFF by default).
    # Narrow fence + prepend consent queries only; never compare-time prefer.
    consent_bias_meta: dict[str, Any] = {}
    consent_bias_queries: list[str] = []
    if cfg.obligation_consent_privacy_retrieve_bias:
        from review_agent.services.catalog_prefer_hits import (
            CONSENT_PRIVACY_BIAS_QUERIES,
            consent_retrieve_bias_allowlisted,
            list_privacy_dpa_candidate_ids,
        )

        if consent_retrieve_bias_allowlisted(
            obligation.obligation_type or "",
            obligation.text or "",
        ):
            consent_bias_meta["consent_privacy_retrieve_bias_offered"] = True
            fence_set = set(candidate_doc_ids)
            privacy_ids = [
                did
                for did in list_privacy_dpa_candidate_ids(match, policy_catalog)
                if did in fence_set
            ]
            if privacy_ids:
                candidate_doc_ids = list(dict.fromkeys(privacy_ids))
                consent_bias_meta["consent_privacy_retrieve_bias_accepted"] = True
                consent_bias_meta["consent_privacy_retrieve_bias_doc_count"] = len(
                    candidate_doc_ids
                )
                consent_bias_queries = list(CONSENT_PRIVACY_BIAS_QUERIES)
            else:
                consent_bias_meta["consent_privacy_retrieve_bias_accepted"] = False
                consent_bias_meta["consent_privacy_retrieve_bias_skip_reason"] = (
                    "no_privacy_dpa_in_fence"
                )

    base_queries = plan.search_queries or [plan.intent or (obligation.text or "")[:200]]
    expand_queries: list[str] = []
    if expand_mode:
        expand_queries = list(plan.concepts)
        if obligation.obligation_type and obligation.obligation_type != "general":
            expand_queries.append(obligation.obligation_type)
    queries = _unique_queries(
        consent_bias_queries,
        extra_queries,
        expand_queries,
        base_queries,
        cap=cfg.obligation_retrieval_max_queries,
    )

    filter_doc_ids = [UUID(doc_id) for doc_id in candidate_doc_ids]
    seeded_hits: list[RetrievalHit] = []
    seeded_accepted = False
    reuse_meta: dict[str, Any] = {}
    if cfg.obligation_retrieval_section_hit_reuse and section_bundle is not None:
        seeded_hits = _seed_hits_from_section_bundle(section_bundle, candidate_doc_ids)
        if seeded_hits:
            # C4: offered when seeded non-empty after fence intersect.
            reuse_meta["section_hit_reuse_offered"] = True
            reuse_meta["section_hit_reuse"] = True
            reuse_meta["section_hit_reuse_count"] = len(seeded_hits)
            seeded_capped = _union_and_cap_hits([seeded_hits], cfg)
            seed_relevance_meta: dict[str, Any] = {}
            post_rel_hits: list[RetrievalHit] = []
            if not _ladder_exit_sufficient(seeded_capped, cfg):
                # Step3 O1 — telemetry only (no behavior change).
                reuse_meta["section_hit_reuse_reject_reason"] = "raw_below_ladder"
            else:
                post_rel_hits, seed_relevance_meta = _apply_relevance_filter(
                    seeded_capped,
                    obligation=obligation,
                    plan=plan,
                    section=section,
                    policy_catalog=policy_catalog,
                    cfg=cfg,
                )
                if not post_rel_hits:
                    reuse_meta["section_hit_reuse_reject_reason"] = "relevance_emptied"
                elif not _ladder_exit_sufficient(post_rel_hits, cfg):
                    reuse_meta["section_hit_reuse_reject_reason"] = "relevance_below_ladder"
                elif not _coverage_ok_or_disabled(
                    post_rel_hits,
                    obligation=obligation,
                    plan=plan,
                    section=section,
                    settings=cfg,
                    policy_catalog=policy_catalog,
                ):
                    reuse_meta["section_hit_reuse_reject_reason"] = "coverage_fail"
                else:
                    seeded_accepted = True
                    reuse_meta["section_hit_reuse_accepted"] = True
                    meta = {
                        "fence_document_count": len(candidate_doc_ids),
                        "query_steps": [],
                        "union_count": len(post_rel_hits),
                        "expand_mode": expand_mode,
                        "queries_planned": 0,
                        "queries_executed": 0,
                        "ladder_early_exit": False,
                        "parallel_query_batch": False,
                        **_fence_meta(match),
                        **reuse_meta,
                        **seed_relevance_meta,
                        **consent_bias_meta,
                    }
                    return ObligationRetrievalBundle(
                        obligation_id=obligation.obligation_id,
                        section_id=obligation.section_id,
                        candidate_doc_ids=candidate_doc_ids,
                        policy_hits=post_rel_hits,
                        queries_used=[],
                        concepts=list(plan.concepts),
                        retrieval_meta=meta,
                    )

            # Step3 O2 — evidence-aligned reuse (kill-switched; default OFF).
            # Same evaluate_evidence_sufficiency bar as the evidence node; never a weaker score.
            if (
                not seeded_accepted
                and cfg.obligation_retrieval_reuse_if_evidence_sufficient
            ):
                from review_agent.services.evidence_sufficiency import (
                    evaluate_evidence_sufficiency,
                )

                evidence_hits = post_rel_hits if post_rel_hits else seeded_capped
                probe_bundle = ObligationRetrievalBundle(
                    obligation_id=obligation.obligation_id,
                    section_id=obligation.section_id,
                    candidate_doc_ids=candidate_doc_ids,
                    policy_hits=evidence_hits,
                    queries_used=[],
                    concepts=list(plan.concepts),
                )
                evidence = evaluate_evidence_sufficiency(
                    obligation=obligation,
                    plan=plan,
                    match=match,
                    bundle=probe_bundle,
                    settings=cfg,
                    expand_round=0,
                )
                if evidence.decision == "compare":
                    seeded_accepted = True
                    reuse_meta["section_hit_reuse_accepted"] = True
                    reuse_meta["section_hit_reuse_evidence_sufficient"] = True
                    reuse_meta["section_hit_reuse_evidence_reason"] = evidence.reason
                    reuse_meta.pop("section_hit_reuse_reject_reason", None)
                    final_hits = list(evidence.final_hits or evidence_hits)
                    meta = {
                        "fence_document_count": len(candidate_doc_ids),
                        "query_steps": [],
                        "union_count": len(final_hits),
                        "expand_mode": expand_mode,
                        "queries_planned": 0,
                        "queries_executed": 0,
                        "ladder_early_exit": False,
                        "parallel_query_batch": False,
                        **_fence_meta(match),
                        **reuse_meta,
                        **seed_relevance_meta,
                        **consent_bias_meta,
                    }
                    return ObligationRetrievalBundle(
                        obligation_id=obligation.obligation_id,
                        section_id=obligation.section_id,
                        candidate_doc_ids=candidate_doc_ids,
                        policy_hits=final_hits,
                        queries_used=[],
                        concepts=list(plan.concepts),
                        retrieval_meta=meta,
                    )

    def _raw_exit_predicate(hits: list[RetrievalHit]) -> bool:
        if not _ladder_exit_sufficient(hits, cfg):
            return False
        return _coverage_ok_or_disabled(
            hits,
            obligation=obligation,
            plan=plan,
            section=section,
            settings=cfg,
            policy_catalog=policy_catalog,
        )

    # C1b (L2, default OFF): exit only after relevance on query[0]; else run remaining.
    use_exit_after_relevance = (
        cfg.obligation_retrieval_exit_after_relevance_enabled
        and cfg.obligation_retrieval_adaptive_ladder
        and len(queries) > 1
    )

    if use_exit_after_relevance:
        # Preferred C1b: q0 only → relevance → maybe remaining (no raw early exit).
        per_query_hits, query_steps, executed_queries, run_meta = await _run_obligation_queries(
            client,
            queries=[queries[0]],
            tenant_id=tenant_id,
            contract_type=contract_type,
            policy_type=policy_type,
            filter_doc_ids=filter_doc_ids,
            cfg=cfg,
            core=core,
            allow_early_exit=False,
        )
        run_meta["queries_planned"] = len(queries)
        early_raw = _union_and_cap_hits(per_query_hits, cfg)
        early_hits, early_rel_meta = _apply_relevance_filter(
            early_raw,
            obligation=obligation,
            plan=plan,
            section=section,
            policy_catalog=policy_catalog,
            cfg=cfg,
        )
        exit_ok = _ladder_exit_sufficient(early_hits, cfg) and _coverage_ok_or_disabled(
            early_hits,
            obligation=obligation,
            plan=plan,
            section=section,
            settings=cfg,
            policy_catalog=policy_catalog,
        )
        if exit_ok:
            run_meta["ladder_early_exit"] = True
            run_meta["queries_executed"] = 1
            if seeded_hits and not seeded_accepted:
                reuse_meta["section_hit_reuse_rejected"] = True
            shadow_meta = await _maybe_shadow_remaining(
                client,
                queries=queries,
                executed_queries=executed_queries,
                early_hits=early_raw,
                tenant_id=tenant_id,
                contract_type=contract_type,
                policy_type=policy_type,
                filter_doc_ids=filter_doc_ids,
                cfg=cfg,
                core=core,
                obligation=obligation,
                plan=plan,
                section=section,
                policy_catalog=policy_catalog,
            )
            meta = {
                "fence_document_count": len(candidate_doc_ids),
                "query_steps": query_steps,
                "union_count": len(early_hits),
                "expand_mode": expand_mode,
                **run_meta,
                **_fence_meta(match),
                **reuse_meta,
                **early_rel_meta,
                **_ladder_exit_meta(
                    raw_hits=early_raw,
                    post_hits=early_hits,
                    queries_planned=len(queries),
                    queries_executed=1,
                    exit_before_relevance=False,
                ),
                **shadow_meta,
                **consent_bias_meta,
            }
            return ObligationRetrievalBundle(
                obligation_id=obligation.obligation_id,
                section_id=obligation.section_id,
                candidate_doc_ids=candidate_doc_ids,
                policy_hits=early_hits,
                queries_used=executed_queries,
                concepts=list(plan.concepts),
                retrieval_meta=meta,
            )

        # Post-relevance insufficient → run remaining queries.
        rem_hits, rem_steps, rem_executed, rem_meta = await _run_obligation_queries(
            client,
            queries=queries[1:],
            tenant_id=tenant_id,
            contract_type=contract_type,
            policy_type=policy_type,
            filter_doc_ids=filter_doc_ids,
            cfg=cfg,
            core=core,
            allow_early_exit=False,
        )
        per_query_hits.extend(rem_hits)
        query_steps.extend(rem_steps)
        executed_queries = executed_queries + rem_executed
        run_meta = {
            "queries_planned": len(queries),
            "queries_executed": len(executed_queries),
            "ladder_early_exit": False,
            "parallel_query_batch": bool(
                run_meta.get("parallel_query_batch") or rem_meta.get("parallel_query_batch")
            ),
            "exit_after_relevance_continued": True,
        }
        hits_raw = _union_and_cap_hits(per_query_hits, cfg)
        hits_raw = _maybe_mso_lite_union(
            hits_raw,
            seeded_hits=seeded_hits,
            seeded_accepted=seeded_accepted,
            reuse_meta=reuse_meta,
            section_bundle=section_bundle,
            section=section,
            cfg=cfg,
            policy_catalog=policy_catalog,
        )
        hits, relevance_meta = _apply_relevance_filter(
            hits_raw,
            obligation=obligation,
            plan=plan,
            section=section,
            policy_catalog=policy_catalog,
            cfg=cfg,
        )
        meta = {
            "fence_document_count": len(candidate_doc_ids),
            "query_steps": query_steps,
            "union_count": len(hits),
            "expand_mode": expand_mode,
            **run_meta,
            **_fence_meta(match),
            **reuse_meta,
            **relevance_meta,
            **consent_bias_meta,
        }
        return ObligationRetrievalBundle(
            obligation_id=obligation.obligation_id,
            section_id=obligation.section_id,
            candidate_doc_ids=candidate_doc_ids,
            policy_hits=hits,
            queries_used=executed_queries,
            concepts=list(plan.concepts),
            retrieval_meta=meta,
        )

    # Default path (flags OFF): identical to pre-Phase-C adaptive raw early-exit.
    per_query_hits, query_steps, executed_queries, run_meta = await _run_obligation_queries(
        client,
        queries=queries,
        tenant_id=tenant_id,
        contract_type=contract_type,
        policy_type=policy_type,
        filter_doc_ids=filter_doc_ids,
        cfg=cfg,
        core=core,
        allow_early_exit=True,
        exit_predicate=_raw_exit_predicate,
    )

    hits_raw = _union_and_cap_hits(per_query_hits, cfg)
    hits_raw = _maybe_mso_lite_union(
        hits_raw,
        seeded_hits=seeded_hits,
        seeded_accepted=seeded_accepted,
        reuse_meta=reuse_meta,
        section_bundle=section_bundle,
        section=section,
        cfg=cfg,
        policy_catalog=policy_catalog,
    )
    hits, relevance_meta = _apply_relevance_filter(
        hits_raw,
        obligation=obligation,
        plan=plan,
        section=section,
        policy_catalog=policy_catalog,
        cfg=cfg,
    )

    ladder_meta: dict[str, Any] = {}
    shadow_meta: dict[str, Any] = {}
    if run_meta.get("ladder_early_exit"):
        ladder_meta = _ladder_exit_meta(
            raw_hits=hits_raw,
            post_hits=hits,
            queries_planned=int(run_meta.get("queries_planned") or len(queries)),
            queries_executed=int(run_meta.get("queries_executed") or len(executed_queries)),
            exit_before_relevance=True,
        )
        shadow_meta = await _maybe_shadow_remaining(
            client,
            queries=queries,
            executed_queries=executed_queries,
            early_hits=hits_raw,
            tenant_id=tenant_id,
            contract_type=contract_type,
            policy_type=policy_type,
            filter_doc_ids=filter_doc_ids,
            cfg=cfg,
            core=core,
            obligation=obligation,
            plan=plan,
            section=section,
            policy_catalog=policy_catalog,
        )

    meta = {
        "fence_document_count": len(candidate_doc_ids),
        "query_steps": query_steps,
        "union_count": len(hits),
        "expand_mode": expand_mode,
        **run_meta,
        **_fence_meta(match),
        **reuse_meta,
        **relevance_meta,
        **ladder_meta,
        **shadow_meta,
        **consent_bias_meta,
    }

    return ObligationRetrievalBundle(
        obligation_id=obligation.obligation_id,
        section_id=obligation.section_id,
        candidate_doc_ids=candidate_doc_ids,
        policy_hits=hits,
        queries_used=executed_queries,
        concepts=list(plan.concepts),
        retrieval_meta=meta,
    )
