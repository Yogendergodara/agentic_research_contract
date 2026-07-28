"""Obligation retrieval and evidence sufficiency graph nodes (Phase R4/R5)."""

from __future__ import annotations

import logging
from typing import Any

from document_core.schemas.chunk import IndexedChunk
from document_core.schemas.policy_catalog import CatalogSearchRequest
from review_agent.clients.document_client import DocumentMCPClient
from review_agent.config import get_settings
from review_agent.schemas.evidence_sufficiency import EvidenceSufficiencyResult
from review_agent.schemas.obligation import ContractObligation
from review_agent.schemas.obligation_retrieval import ObligationRetrievalBundle
from review_agent.schemas.routing_plan import CatalogMatchResult, ObligationRoutingPlan
from review_agent.schemas.section_retrieval import SectionRetrievalBundle
from review_agent.services.async_limits import gather_limited
from review_agent.services.evidence_sufficiency import (
    evaluate_evidence_sufficiency,
    tally_low_routing_shadow,
    tally_skip_reasons,
)
from review_agent.services.obligation_ipc_funnel import build_evidence_ipc_funnel_samples
from review_agent.services.obligation_retrieval import (
    retrieve_for_obligation,
    should_skip_obligation_for_resolved_section,
)
from review_agent.services.catalog_prefer_rerestrieve import (
    maybe_rerestrieve_preferred_privacy,
)
from review_agent.services.routing_tenant import obligation_routing_active
from review_agent.state.review_state import ReviewState

logger = logging.getLogger(__name__)


async def _bundle_after_fg2_rerestrieve(
    client: DocumentMCPClient,
    *,
    obligation: ContractObligation,
    plan: ObligationRoutingPlan,
    match: CatalogMatchResult,
    bundle: ObligationRetrievalBundle,
    state: ReviewState,
    settings,
    policy_catalog: list[dict],
    sections_by_id: dict[str, IndexedChunk],
) -> ObligationRetrievalBundle:
    """FG2: optional preferred-doc scoped retrieve (no-op when flag OFF)."""
    if not bool(getattr(settings, "compare_prefer_privacy_rerestrieve", False)):
        return bundle
    updated, _meta = await maybe_rerestrieve_preferred_privacy(
        client,
        obligation=obligation,
        plan=plan,
        match=match,
        bundle=bundle,
        tenant_id=str(state.get("tenant_id") or ""),
        contract_type=state.get("contract_type"),
        policy_type=state.get("policy_type"),
        settings=settings,
        policy_catalog=policy_catalog,
        section=sections_by_id.get(obligation.section_id),
    )
    return updated


def _aggregate_obligation_retrieval_stats(
    bundles: dict[str, ObligationRetrievalBundle],
) -> dict[str, int]:
    """C4 aggregates — log-only counters for reuse / skip / fence / ladder / general."""
    mcp_calls = 0
    early_exit = 0
    queries_executed = 0
    queries_planned = 0
    reuse_offered = 0
    reuse_accepted = 0
    reuse_rejected = 0
    reuse_evidence_sufficient = 0
    skip_section_sufficient = 0
    early_exit_pre_rel_empty = 0
    general_fallback = 0
    fenced_miss = 0
    shadow_ran = 0
    shadow_would_improve = 0
    mso_lite_union_added = 0
    mso_lite_union_runs = 0
    reject_by_reason: dict[str, int] = {}
    for bundle in bundles.values():
        meta = bundle.retrieval_meta or {}
        steps = meta.get("query_steps") or []
        mcp_calls += len(steps) * 2
        queries_planned += int(meta.get("queries_planned") or len(bundle.queries_used or []))
        queries_executed += int(meta.get("queries_executed") or len(steps))
        if meta.get("ladder_early_exit"):
            early_exit += 1
        if meta.get("section_hit_reuse_offered") or meta.get("section_hit_reuse"):
            reuse_offered += 1
        if meta.get("section_hit_reuse_accepted"):
            reuse_accepted += 1
        if meta.get("section_hit_reuse_rejected"):
            reuse_rejected += 1
        if meta.get("section_hit_reuse_evidence_sufficient"):
            reuse_evidence_sufficient += 1
        reject_reason = str(meta.get("section_hit_reuse_reject_reason") or "").strip()
        if reject_reason:
            reject_by_reason[reject_reason] = reject_by_reason.get(reject_reason, 0) + 1
        if meta.get("mso_lite_enabled"):
            mso_lite_union_runs += 1
            mso_lite_union_added += int(meta.get("mso_lite_union_added") or 0)
        if meta.get("obligation_skip_section_sufficient") or (
            bundle.skipped_reason == "section_path_resolved"
        ):
            skip_section_sufficient += 1
        if meta.get("ladder_early_exit_pre_relevance_empty"):
            early_exit_pre_rel_empty += 1
        if meta.get("obligation_relevance_general_fallback") or (
            meta.get("relevance_category_source") == "general_fallback"
        ):
            general_fallback += 1
        if meta.get("fenced_catalog_miss"):
            fenced_miss += 1
        if meta.get("shadow_ran"):
            shadow_ran += 1
        if meta.get("would_shadow_improve"):
            shadow_would_improve += 1
    out: dict[str, int] = {
        "obligation_retrieval_mcp_calls": mcp_calls,
        "obligation_retrieval_ladder_early_exit_count": early_exit,
        "obligation_retrieval_queries_executed_total": queries_executed,
        "obligation_retrieval_queries_planned_total": queries_planned,
        "section_hit_reuse_offered": reuse_offered,
        "section_hit_reuse_accepted": reuse_accepted,
        "section_hit_reuse_rejected": reuse_rejected,
        "section_hit_reuse_evidence_sufficient": reuse_evidence_sufficient,
        "mso_lite_union_runs": mso_lite_union_runs,
        "mso_lite_union_hits_added": mso_lite_union_added,
        "obligation_skip_section_sufficient": skip_section_sufficient,
        "ladder_early_exit_pre_relevance_empty": early_exit_pre_rel_empty,
        "obligation_relevance_general_fallback": general_fallback,
        "fenced_catalog_miss": fenced_miss,
        "obligation_ladder_shadow_ran": shadow_ran,
        "obligation_ladder_shadow_would_improve": shadow_would_improve,
    }
    # Step3 O1 — flat counters for smoke dumps (e.g. section_hit_reuse_reject_raw_below_ladder).
    for reason, count in reject_by_reason.items():
        out[f"section_hit_reuse_reject_{reason}"] = count
    return out


async def obligation_retrieval_node(
    state: ReviewState,
    client: DocumentMCPClient,
) -> dict[str, Any]:
    settings = get_settings()
    if not obligation_routing_active(state["tenant_id"], settings) or not settings.obligation_retrieval_enabled:
        return {}

    obligations = [
        ContractObligation.model_validate(item) for item in (state.get("obligations") or [])
    ]
    plans_raw = state.get("obligation_routing_by_id") or {}
    matches_raw = state.get("obligation_catalog_match_by_id") or {}
    if not obligations or not matches_raw:
        return {}

    policy_catalog = list(state.get("indexed_policies") or [])
    section_bundles_raw = state.get("section_retrieval_by_id") or {}
    sections_by_id: dict[str, IndexedChunk] = {}
    for raw in state.get("contract_sections") or []:
        section = (
            raw if isinstance(raw, IndexedChunk) else IndexedChunk.model_validate(raw)
        )
        sections_by_id[section.section_id] = section

    section_skip_count = 0
    section_hit_reuse_count = 0

    async def _retrieve(ob: ContractObligation) -> tuple[str, ObligationRetrievalBundle]:
        nonlocal section_skip_count, section_hit_reuse_count
        plan = ObligationRoutingPlan.model_validate(plans_raw[ob.obligation_id])
        match = CatalogMatchResult.model_validate(matches_raw[ob.obligation_id])
        section_bundle = None
        raw_section_bundle = section_bundles_raw.get(ob.section_id)
        if raw_section_bundle:
            section_bundle = SectionRetrievalBundle.model_validate(raw_section_bundle)
        if should_skip_obligation_for_resolved_section(
            tenant_id=state["tenant_id"],
            plan=plan,
            match=match,
            section_bundle=section_bundle,
            settings=settings,
        ):
            section_skip_count += 1
            return ob.obligation_id, ObligationRetrievalBundle(
                obligation_id=ob.obligation_id,
                section_id=ob.section_id,
                concepts=list(plan.concepts),
                skipped_reason="section_path_resolved",
                retrieval_meta={
                    "section_path_resolved": True,
                    "obligation_skip_section_sufficient": True,
                    **(
                        {"fenced_catalog_miss": True}
                        if match.fenced_catalog_miss
                        else {}
                    ),
                },
            )
        bundle = await retrieve_for_obligation(
            client,
            obligation=ob,
            plan=plan,
            match=match,
            tenant_id=state["tenant_id"],
            contract_type=state.get("contract_type"),
            policy_type=state.get("policy_type"),
            settings=settings,
            policy_catalog=policy_catalog,
            section=sections_by_id.get(ob.section_id),
            section_bundle=section_bundle,
        )
        meta = bundle.retrieval_meta or {}
        if meta.get("section_hit_reuse") or meta.get("section_hit_reuse_accepted"):
            section_hit_reuse_count += 1
        return ob.obligation_id, bundle

    targets = [ob for ob in obligations if ob.obligation_id in matches_raw]
    results = await gather_limited(
        [_retrieve(ob) for ob in targets],
        limit=settings.obligation_retrieval_concurrency,
    )

    bundles: dict[str, ObligationRetrievalBundle] = {}
    retrieval_errors = 0
    for idx, item in enumerate(results):
        if isinstance(item, BaseException):
            retrieval_errors += 1
            ob = targets[idx]
            logger.warning(
                "obligation retrieval failed for %s: %s",
                ob.obligation_id,
                item,
                exc_info=True,
            )
            concepts: list[str] = []
            raw_plan = plans_raw.get(ob.obligation_id)
            if raw_plan is not None:
                try:
                    concepts = list(
                        ObligationRoutingPlan.model_validate(raw_plan).concepts or []
                    )
                except Exception:  # noqa: BLE001 — never throw from error handler
                    concepts = []
            bundles[ob.obligation_id] = ObligationRetrievalBundle(
                obligation_id=ob.obligation_id,
                section_id=ob.section_id,
                concepts=concepts,
                skipped_reason="retrieval_error",
                retrieval_meta={"error": str(item)[:500]},
            )
            continue
        obligation_id, bundle = item
        bundles[obligation_id] = bundle

    zero_hit = sum(
        1
        for bundle in bundles.values()
        if not bundle.skipped_reason and not bundle.policy_hits
    )
    compliance_stats = dict(state.get("compliance_stats") or {})
    compliance_stats.update(
        {
            "obligation_retrieved_count": len(bundles),
            "obligation_retrieval_zero_hit": zero_hit,
            "obligation_retrieval_section_skip_count": section_skip_count,
            "obligation_section_hit_reuse_count": section_hit_reuse_count,
            "obligation_retrieval_errors": retrieval_errors,
            **_aggregate_obligation_retrieval_stats(bundles),
        }
    )

    return {
        "obligation_retrieval_by_id": {
            key: value.model_dump(mode="json") for key, value in bundles.items()
        },
        "compliance_stats": compliance_stats,
    }


async def evidence_sufficiency_node(
    state: ReviewState,
    client: DocumentMCPClient,
) -> dict[str, Any]:
    settings = get_settings()
    if not obligation_routing_active(state["tenant_id"], settings) or not settings.evidence_sufficiency_enabled:
        return {}

    bundles_raw = state.get("obligation_retrieval_by_id") or {}
    if not bundles_raw:
        return {}

    plans_raw = state.get("obligation_routing_by_id") or {}
    matches_raw = state.get("obligation_catalog_match_by_id") or {}
    obligations_by_id = {
        ob.obligation_id: ob
        for ob in (
            ContractObligation.model_validate(item) for item in (state.get("obligations") or [])
        )
    }
    policy_catalog = list(state.get("indexed_policies") or [])
    allowed_doc_ids = {
        str(entry.get("document_id") or entry.get("documentId") or "").strip()
        for entry in policy_catalog
        if str(entry.get("document_id") or entry.get("documentId") or "").strip()
    }
    sections_by_id: dict[str, IndexedChunk] = {}
    for raw in state.get("contract_sections") or []:
        section = (
            raw if isinstance(raw, IndexedChunk) else IndexedChunk.model_validate(raw)
        )
        sections_by_id[section.section_id] = section
    section_bundles_raw = state.get("section_retrieval_by_id") or {}

    evidence: dict[str, EvidenceSufficiencyResult] = {}
    funnel_bundles: dict[str, ObligationRetrievalBundle] = {}
    expand_count = 0
    expand_success = 0
    expand_invocations = 0
    compare_ready = 0
    ipc_count = 0
    skip_then_evidence_ipc = 0
    # W5b-C1: honor evidence_expand_max_rounds (evaluator uses expand_round < max).
    # Job carries current bundle; after_round = expands already completed before this job runs.
    ExpandJob = tuple[
        str,
        ContractObligation,
        ObligationRoutingPlan,
        CatalogMatchResult,
        ObligationRetrievalBundle,
        int,
    ]
    expand_jobs: list[ExpandJob] = []
    max_rounds = max(0, int(settings.evidence_expand_max_rounds or 0))

    for obligation_id, raw_bundle in bundles_raw.items():
        obligation = obligations_by_id.get(obligation_id)
        if obligation is None:
            continue
        plan = ObligationRoutingPlan.model_validate(plans_raw[obligation_id])
        match = CatalogMatchResult.model_validate(matches_raw[obligation_id])
        bundle = ObligationRetrievalBundle.model_validate(raw_bundle)
        bundle = await _bundle_after_fg2_rerestrieve(
            client,
            obligation=obligation,
            plan=plan,
            match=match,
            bundle=bundle,
            state=state,
            settings=settings,
            policy_catalog=policy_catalog,
            sections_by_id=sections_by_id,
        )

        result = evaluate_evidence_sufficiency(
            obligation=obligation,
            plan=plan,
            match=match,
            bundle=bundle,
            settings=settings,
            expand_round=0,
        )

        if result.decision == "expand" and max_rounds > 0:
            expand_count += 1
            expand_jobs.append((obligation_id, obligation, plan, match, bundle, 0))
        else:
            # Phase 3 RS-13: expand wanted but budget is 0 — store as IPC so audit,
            # ipc_count, and stuck_expand dumps stay honest.
            if result.decision == "expand":
                result = result.model_copy(
                    update={
                        "decision": "ipc",
                        "reason": "expand_budget_exhausted",
                    },
                )
            if result.decision == "compare":
                compare_ready += 1
            elif result.decision == "ipc":
                ipc_count += 1
                if bundle.skipped_reason == "section_path_resolved":
                    skip_then_evidence_ipc += 1
            evidence[obligation_id] = result
            funnel_bundles[obligation_id] = bundle

    async def _expand_job(
        job: ExpandJob,
    ) -> tuple[str, EvidenceSufficiencyResult, ObligationRetrievalBundle, int, bool]:
        obligation_id, obligation, plan, match, bundle, expands_done = job
        extra_queries = list(plan.concepts)
        extra_doc_ids: list[str] = []
        mode = settings.evidence_expand_broaden_mode
        if mode in ("catalog_neighbor", "both") and (plan.intent or obligation.text):
            query = (plan.intent or obligation.text or "")[:200]
            neighbors = await client.search_policy_catalog(
                CatalogSearchRequest(
                    tenant_id=state["tenant_id"],
                    query=query,
                    top_k=settings.evidence_expand_max_extra_docs,
                )
            )
            for hit in neighbors:
                doc_id = str(hit.document_id)
                if allowed_doc_ids and doc_id not in allowed_doc_ids:
                    continue
                extra_doc_ids.append(doc_id)

        # Step3 O3 — optional section-hit reuse on expand path (default OFF).
        expand_section_bundle = None
        if settings.obligation_retrieval_expand_section_reuse:
            raw_section_bundle = section_bundles_raw.get(obligation.section_id)
            if raw_section_bundle:
                expand_section_bundle = SectionRetrievalBundle.model_validate(
                    raw_section_bundle
                )
        expanded_bundle = await retrieve_for_obligation(
            client,
            obligation=obligation,
            plan=plan,
            match=match,
            tenant_id=state["tenant_id"],
            contract_type=state.get("contract_type"),
            policy_type=state.get("policy_type"),
            settings=settings,
            policy_catalog=policy_catalog,
            expand_mode=True,
            extra_doc_ids=extra_doc_ids,
            extra_queries=extra_queries,
            section=sections_by_id.get(obligation.section_id),
            section_bundle=expand_section_bundle,
        )
        expanded_bundle = await _bundle_after_fg2_rerestrieve(
            client,
            obligation=obligation,
            plan=plan,
            match=match,
            bundle=expanded_bundle,
            state=state,
            settings=settings,
            policy_catalog=policy_catalog,
            sections_by_id=sections_by_id,
        )
        after_round = expands_done + 1
        result = evaluate_evidence_sufficiency(
            obligation=obligation,
            plan=plan,
            match=match,
            bundle=expanded_bundle,
            settings=settings,
            expand_round=after_round,
        )
        return (
            obligation_id,
            result,
            expanded_bundle,
            after_round,
            result.decision == "compare",
        )

    expand_errors = 0
    # Loop until no pending expand jobs or max_rounds expands completed per job.
    while expand_jobs:
        # Per-iteration snapshot — expand_jobs is reassigned to next_jobs each round.
        jobs_snapshot = list(expand_jobs)
        expand_results = await gather_limited(
            [_expand_job(job) for job in expand_jobs],
            limit=settings.evidence_expand_concurrency,
        )
        next_jobs: list[ExpandJob] = []
        # Map prior job context for follow-up rounds.
        prior_by_id = {job[0]: job for job in expand_jobs}
        expand_jobs = []
        for idx, item in enumerate(expand_results):
            if isinstance(item, BaseException):
                expand_errors += 1
                job = jobs_snapshot[idx]
                obligation_id, obligation, plan, match, prior_bundle, expands_done = job
                logger.warning(
                    "evidence expand failed for %s: %s",
                    obligation_id,
                    item,
                )
                try:
                    result = evaluate_evidence_sufficiency(
                        obligation=obligation,
                        plan=plan,
                        match=match,
                        bundle=prior_bundle,
                        settings=settings,
                        # Exhaust expand budget so we do not re-queue this obligation.
                        expand_round=max(expands_done, max_rounds),
                    )
                    result = result.model_copy(
                        update={"decision": "ipc", "reason": "expand_error"},
                    )
                except Exception:  # noqa: BLE001 — never throw from error handler
                    hits = list(prior_bundle.policy_hits or [])
                    max_score = 0.0
                    if hits:
                        max_score = max(float(hit.score) for hit in hits)
                    result = EvidenceSufficiencyResult(
                        obligation_id=obligation_id,
                        decision="ipc",
                        reason="expand_error",
                        hit_count=len(hits),
                        max_relevance_score=max_score,
                        expand_round=expands_done,
                        final_hits=hits,
                    )
                evidence[obligation_id] = result
                funnel_bundles[obligation_id] = prior_bundle
                ipc_count += 1
                continue
            obligation_id, result, expanded_bundle, after_round, became_compare = item
            expand_invocations += 1
            if became_compare:
                expand_success += 1
            # Still wants expand and more rounds remain → queue follow-up (W5b-C1).
            if result.decision == "expand" and after_round < max_rounds:
                prior = prior_by_id[obligation_id]
                next_jobs.append(
                    (
                        obligation_id,
                        prior[1],
                        prior[2],
                        prior[3],
                        expanded_bundle,
                        after_round,
                    )
                )
                continue
            if result.decision == "compare":
                compare_ready += 1
            elif result.decision == "ipc":
                ipc_count += 1
            evidence[obligation_id] = result
            funnel_bundles[obligation_id] = expanded_bundle
        expand_jobs = next_jobs

    compliance_stats = dict(state.get("compliance_stats") or {})
    compliance_stats.update(
        {
            "obligation_compare_ready_count": compare_ready,
            "obligation_evidence_ipc_count": ipc_count,
            "obligation_evidence_expand_count": expand_count,
            "obligation_evidence_expand_success": expand_success,
            "obligation_evidence_expand_errors": expand_errors,
            "obligation_evidence_expand_invocations": expand_invocations,
            "obligation_evidence_skip_by_reason": tally_skip_reasons(evidence),
            "obligation_evidence_low_routing_shadow": tally_low_routing_shadow(
                evidence,
                min_routing_confidence=settings.obligation_compare_min_routing_confidence,
            ),
            "skip_then_evidence_ipc": skip_then_evidence_ipc,
            "obligation_ipc_funnel_samples": build_evidence_ipc_funnel_samples(
                evidence,
                funnel_bundles,
            ),
        }
    )

    return {
        "obligation_evidence_by_id": {
            key: value.model_dump(mode="json") for key, value in evidence.items()
        },
        "compliance_stats": compliance_stats,
    }
