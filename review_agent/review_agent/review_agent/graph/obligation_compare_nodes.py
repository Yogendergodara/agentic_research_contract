"""Obligation compare graph node (Phase R6 + R7 validation)."""

from __future__ import annotations

from typing import Any

from document_core.schemas.chunk import IndexedChunk
from document_core.schemas.compliance import ComplianceStatus
from review_agent.clients.document_client import DocumentMCPClient
from review_agent.config import get_settings
from review_agent.errors import FatalPipelineError
from review_agent.schemas.evidence_sufficiency import EvidenceSufficiencyResult
from review_agent.schemas.obligation import ContractObligation
from review_agent.schemas.obligation_retrieval import ObligationRetrievalBundle
from review_agent.schemas.routing_plan import CatalogMatchResult, ObligationRoutingPlan
from review_agent.services.obligation_compare_llm import compare_obligations_batch, ipc_item_from_evidence
from review_agent.services.ah5_shadow import emit_ah5_shadow_event
from review_agent.services.obligation_merge import obligation_items_to_findings
from review_agent.services.playbook_context import build_playbook_hints_by_document
from review_agent.services.routing_audit import build_routing_audit
from review_agent.services.routing_summary import build_routing_summary
from review_agent.services.routing_validation import validate_obligation_compare_items
from review_agent.services.routing_tenant import obligation_routing_active
from review_agent.services.policy_coverage import catalog_doc_categories
from review_agent.schemas.section_retrieval import SectionRetrievalBundle
from review_agent.observability import metrics
from review_agent.state.review_state import ReviewState


def _hits_for_compare(
    *,
    evidence: EvidenceSufficiencyResult,
    match: CatalogMatchResult,
    plan: ObligationRoutingPlan | None = None,
    obligation_type: str = "",
    indexed_policies: list[Any] | None = None,
    settings: Any | None = None,
) -> tuple[list, str, str, str]:
    """Return (hits, prefer_outcome, preferred_doc_id, preferred_title).

    R-LC1: strict-defer compares only against fenced catalog candidate docs.
    FG1: when enabled, prefer top DPA/Privacy doc on allowlisted data dims
    (normal compare path). empty_ipc → caller must IPC (no wrong-doc fallback).
    """
    from review_agent.services.catalog_prefer_hits import prefer_catalog_privacy_hits

    hits = list(evidence.final_hits or [])
    if evidence.reason == "low_routing_strict_defer":
        allowed = {str(doc_id) for doc_id in (match.candidate_doc_ids or []) if str(doc_id)}
        if not allowed:
            return [], "unchanged", "", ""
        hits = [
            hit
            for hit in hits
            if str(hit.parent_chunk.document_id) in allowed
        ]

    cfg = settings or get_settings()
    prefer_enabled = bool(
        getattr(cfg, "compare_prefer_catalog_privacy_hits", False)
        or getattr(cfg, "compare_prefer_privacy_rerestrieve", False)
    )
    prefer = prefer_catalog_privacy_hits(
        hits,
        match=match,
        obligation_type=obligation_type,
        concepts=list(getattr(plan, "concepts", None) or []),
        indexed_policies=indexed_policies,
        enabled=prefer_enabled,
    )
    return (
        list(prefer.hits),
        prefer.outcome,
        prefer.preferred_doc_id,
        prefer.preferred_title,
    )

def _section_categories_from_state(state: ReviewState) -> dict[str, list[str]]:
    categories: dict[str, list[str]] = {}
    for section_id, raw in (state.get("section_retrieval_by_id") or {}).items():
        try:
            bundle = SectionRetrievalBundle.model_validate(raw)
            if bundle.categories:
                categories[str(section_id)] = list(bundle.categories)
        except Exception:
            continue
    return categories


async def obligation_compare_node(
    state: ReviewState,
    client: DocumentMCPClient,
) -> dict[str, Any]:
    settings = get_settings()
    try:
        return await _obligation_compare_impl(state, client, settings)
    except FatalPipelineError:
        raise
    except Exception as exc:  # noqa: BLE001
        if not settings.compare_branch_fail_open:
            raise
        prior = dict(state.get("compliance_stats") or {})
        obligations = [
            ContractObligation.model_validate(item)
            for item in (state.get("obligations") or [])
        ]
        dropped = len(obligations)
        return {
            "obligation_compare_items": [],
            "obligation_findings": [],
            "compliance_stats": {
                **prior,
                "obligation_compare_failed": True,
                "obligation_compare_degraded": True,
                "obligation_compare_fail_reason": str(exc)[:500],
                "obligation_compare_dropped_count": dropped,
            },
            "warnings": [
                f"obligation compare branch failed (fail-open): {exc}",
                (
                    f"DEGRADED: {dropped} obligation(s) could not be compared — "
                    "findings may be incomplete"
                ),
            ],
        }


async def _obligation_compare_impl(
    state: ReviewState,
    client: DocumentMCPClient,
    settings,
) -> dict[str, Any]:
    _ = client
    if not obligation_routing_active(state["tenant_id"], settings) or not settings.obligation_compare_enabled:
        return {}

    obligations = [
        ContractObligation.model_validate(item) for item in (state.get("obligations") or [])
    ]
    if not obligations:
        return {}

    prior_stats = dict(state.get("compliance_stats") or {})

    evidence_raw = state.get("obligation_evidence_by_id") or {}
    plans_raw = state.get("obligation_routing_by_id") or {}
    matches_raw = state.get("obligation_catalog_match_by_id") or {}
    retrieval_raw = state.get("obligation_retrieval_by_id") or {}
    indexed_policies = list(state.get("indexed_policies") or [])

    allowed_doc_ids = {
        str(entry.get("document_id") or "").strip()
        for entry in indexed_policies
        if str(entry.get("document_id") or "").strip()
    }
    obligations_by_id = {ob.obligation_id: ob for ob in obligations}
    audits: dict[str, dict[str, Any]] = {}
    candidate_doc_ids_by_obligation: dict[str, set[str]] = {}
    evidence_by_id: dict[str, EvidenceSufficiencyResult] = {}
    hits_by_obligation: dict[str, list] = {}
    compare_queue: list[ContractObligation] = []
    items = []

    # Resolve section titles before audit build (W5b-2 Slice-0 topic gate).
    sections_by_id: dict[str, IndexedChunk] = {}
    for raw in state.get("contract_sections") or []:
        section = (
            raw if isinstance(raw, IndexedChunk) else IndexedChunk.model_validate(raw)
        )
        sections_by_id[section.section_id] = section

    for ob in obligations:
        obligation_id = ob.obligation_id
        if obligation_id not in evidence_raw:
            continue
        plan = ObligationRoutingPlan.model_validate(plans_raw[obligation_id])
        match = CatalogMatchResult.model_validate(matches_raw[obligation_id])
        bundle = (
            ObligationRetrievalBundle.model_validate(retrieval_raw[obligation_id])
            if obligation_id in retrieval_raw
            else None
        )
        evidence = EvidenceSufficiencyResult.model_validate(evidence_raw[obligation_id])
        evidence_by_id[obligation_id] = evidence
        candidate_doc_ids_by_obligation[obligation_id] = set(match.candidate_doc_ids)
        section = sections_by_id.get(ob.section_id)
        section_title = str(getattr(section, "title", "") or "") if section else ""
        audits[obligation_id] = build_routing_audit(
            obligation_id=obligation_id,
            section_id=ob.section_id,
            plan=plan,
            match=match,
            bundle=bundle,
            evidence=evidence,
            indexed_policies=indexed_policies,
            obligation_text=ob.text or "",
            section_title=section_title,
            dimension=ob.obligation_type or "",
        )
        hits_by_obligation[obligation_id], prefer_outcome, preferred_doc_id, preferred_title = (
            _hits_for_compare(
                evidence=evidence,
                match=match,
                plan=plan,
                obligation_type=str(ob.obligation_type or ""),
                indexed_policies=indexed_policies,
                settings=settings,
            )
        )
        if prefer_outcome != "unchanged" or preferred_doc_id:
            audits[obligation_id]["compare_prefer_catalog"] = {
                "outcome": prefer_outcome,
                "preferred_doc_id": preferred_doc_id,
                "preferred_title": preferred_title,
            }
        if evidence.decision == "compare":
            # Strict defer with no candidate-aligned hits → honest IPC (no empty/wrong compare).
            # FG1: preferred DPA/Privacy doc nominated but no hits → IPC (no wrong-doc fallback).
            if (
                evidence.reason == "low_routing_strict_defer"
                and not hits_by_obligation[obligation_id]
            ) or prefer_outcome == "empty_ipc":
                metrics.record_routing_ipc()
                ipc_reason = (
                    "catalog_prefer_no_preferred_hits"
                    if prefer_outcome == "empty_ipc"
                    else "low_routing_strict_no_candidate_hits"
                )
                degraded = evidence.model_copy(
                    update={
                        "decision": "ipc",
                        "reason": ipc_reason,
                    }
                )
                evidence_by_id[obligation_id] = degraded
                nested = audits[obligation_id].get("evidence")
                if isinstance(nested, dict):
                    nested["decision"] = "ipc"
                    nested["reason"] = ipc_reason
                items.append(
                    ipc_item_from_evidence(ob, degraded, plan=plan, match=match)
                )
            else:
                compare_queue.append(ob)
                metrics.record_routing_compare()
        else:
            metrics.record_routing_ipc()
            items.append(ipc_item_from_evidence(ob, evidence, plan=plan, match=match))
            try:
                titles: list[str] = []
                for doc_id in list(match.candidate_doc_ids or [])[:8]:
                    for pol in indexed_policies:
                        if str(getattr(pol, "document_id", "")) == str(doc_id):
                            titles.append(str(getattr(pol, "title", "") or doc_id))
                            break
                emit_ah5_shadow_event(
                    tenant_id=str(state.get("tenant_id") or ""),
                    section_ref=str(ob.obligation_type or ob.section_id or ""),
                    evidence_reason=str(getattr(evidence, "reason", "") or evidence.decision),
                    candidate_titles=titles,
                    hit_count=len(getattr(evidence, "final_hits", []) or []),
                    extra={"obligation_id": obligation_id},
                )
            except Exception:  # noqa: BLE001
                pass

    compare_warnings: list[str] = []
    compare_stats: dict[str, int] = {"obligation_compare_llm_batches": 0}
    llm_items: list = []
    if compare_queue:
        llm_items, compare_warnings, compare_stats = await compare_obligations_batch(
            compare_queue,
            evidence_by_id,
            hits_by_obligation,
            contract_type=state.get("contract_type"),
            memory_context=state.get("memory_context") or "",
            settings=settings,
            playbook_hints_by_document=build_playbook_hints_by_document(indexed_policies),
            sections_by_id=sections_by_id,
        )
        items.extend(llm_items)

    llm_ipc_count = sum(
        1 for item in llm_items if item.status == ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT
    )

    policy_categories_by_doc = catalog_doc_categories(indexed_policies)
    policy_titles_by_doc: dict[str, str] = {}
    policy_family_by_doc: dict[str, str] = {}
    for pol in indexed_policies or []:
        if isinstance(pol, dict):
            doc_id = str(pol.get("document_id") or "").strip()
            title = str(pol.get("title") or "").strip()
            meta = pol.get("metadata") if isinstance(pol.get("metadata"), dict) else {}
        else:
            doc_id = str(getattr(pol, "document_id", "") or "").strip()
            title = str(getattr(pol, "title", "") or "").strip()
            meta = getattr(pol, "metadata", None)
            meta = meta if isinstance(meta, dict) else {}
        if not doc_id:
            continue
        if title:
            policy_titles_by_doc[doc_id] = title
        fam = meta.get("product_family")
        if fam:
            policy_family_by_doc[doc_id] = str(fam)

    validated, validation_warnings, rejected = validate_obligation_compare_items(
        items,
        obligations_by_id=obligations_by_id,
        allowed_doc_ids=allowed_doc_ids,
        candidate_doc_ids_by_obligation=candidate_doc_ids_by_obligation,
        section_categories_by_id=_section_categories_from_state(state),
        section_titles_by_id={
            sid: (sec.title or "") for sid, sec in sections_by_id.items()
        },
        policy_categories_by_doc=policy_categories_by_doc,
        policy_titles_by_doc=policy_titles_by_doc,
        policy_family_by_doc=policy_family_by_doc,
        product_family_fence_enabled=bool(settings.product_family_fence_enabled),
    )
    compare_warnings.extend(validation_warnings)
    if rejected:
        metrics.record_wrong_policy_blocked()

    findings = obligation_items_to_findings(
        validated,
        routing_audit_by_obligation=audits,
        hints_by_document=build_playbook_hints_by_document(indexed_policies),
        settings=settings,
        section_categories_by_id=_section_categories_from_state(state),
        section_titles_by_id={
            sid: (sec.title or "") for sid, sec in sections_by_id.items()
        },
        policy_titles_by_doc=policy_titles_by_doc,
        policy_family_by_doc=policy_family_by_doc,
    )

    h2_stats: dict[str, int] = {
        "h2_policy_quote_topic_detected": 0,
        "h2_policy_quote_topic_downgraded": 0,
        "h2_policy_quote_topic_counter_only_hits": 0,
    }
    if settings.obligation_policy_quote_topic_guard_enabled:
        from review_agent.services.policy_quote_topic_guard import (
            apply_policy_quote_topic_guard_stats,
        )

        findings, h2_stats = apply_policy_quote_topic_guard_stats(
            list(findings),
            enabled=True,
            counter_only=settings.obligation_policy_quote_topic_guard_counter_only,
        )
        h2_down = int(h2_stats.get("h2_policy_quote_topic_downgraded") or 0)
        h2_det = int(h2_stats.get("h2_policy_quote_topic_detected") or 0)
        if h2_down:
            compare_warnings.append(
                f"H2 policy-quote topic guard downgraded {h2_down} finding(s)"
            )
        elif h2_det and settings.obligation_policy_quote_topic_guard_counter_only:
            compare_warnings.append(
                f"H2 policy-quote topic guard detected {h2_det} finding(s) (counter-only)"
            )

    ipc_count = sum(1 for item in validated if item.status.value == "INSUFFICIENT_POLICY_CONTEXT")
    compare_count = len(validated) - ipc_count
    extract_stats = dict(state.get("obligation_extract_stats") or {})
    unique_obligation_ids = {item.obligation_id for item in llm_items}
    over_cap_ids = [
        oid
        for oid in unique_obligation_ids
        if sum(1 for item in llm_items if item.obligation_id == oid) > 2
    ]
    if over_cap_ids:
        compare_warnings.append(
            f"obligation compare returned >2 items for: {', '.join(sorted(over_cap_ids)[:5])}"
        )

    prior_stats = dict(state.get("compliance_stats") or {})
    evidence_skip = dict(prior_stats.get("obligation_evidence_skip_by_reason") or {})
    from review_agent.services.compare_prompt_loader import active_compare_prompt_labels

    compliance_stats = dict(prior_stats)
    compliance_stats.update(
        {
            "obligation_compare_count": compare_count,
            "obligation_ipc_findings": ipc_count,
            "obligation_compare_llm_ipc_count": llm_ipc_count,
            "obligation_compare_llm_calls": compare_stats.get("obligation_compare_llm_batches", 0),
            "routing_validation_rejected": rejected,
            "compliance_mode": "obligation_routing",
            "compare_prompt_labels": active_compare_prompt_labels(settings),
            "h2_policy_quote_topic_detected": int(
                h2_stats.get("h2_policy_quote_topic_detected") or 0
            ),
            "h2_policy_quote_topic_downgraded": int(
                h2_stats.get("h2_policy_quote_topic_downgraded") or 0
            ),
            "h2_policy_quote_topic_counter_only_hits": int(
                h2_stats.get("h2_policy_quote_topic_counter_only_hits") or 0
            ),
            "obligation_pipeline_funnel": {
                "extracted": len(obligations),
                "compare_queued": len(compare_queue),
                "compare_pre_ipc": len(obligations) - len(compare_queue),
                "llm_batches": compare_stats.get("obligation_compare_llm_batches", 0),
                "llm_batches_failed": compare_stats.get("obligation_compare_llm_batches_failed", 0),
                "llm_items_returned": len(llm_items),
                "llm_unique_obligations_returned": len(unique_obligation_ids),
                "llm_ipc_count": llm_ipc_count,
                "omitted_from_batch": compare_stats.get("obligation_compare_omitted", 0),
                "single_retry_batches": compare_stats.get("obligation_compare_single_retries", 0),
                "single_recovered": compare_stats.get("obligation_compare_single_recovered", 0),
                "policy_id_backfilled": compare_stats.get("obligation_compare_policy_id_backfilled", 0),
                "post_validation_compared": compare_count,
                "post_validation_ipc": ipc_count,
                "skip_by_reason": evidence_skip,
            },
            "routing_summary": build_routing_summary(
                obligation_count=len(obligations),
                alias_hit_count=int(extract_stats.get("obligation_alias_hit_count") or 0),
                ipc_count=ipc_count,
                compare_count=compare_count,
                wrong_policy_blocked=rejected,
                planner_calls_snapshot=prior_stats.get("routing_planner_calls"),
                catalog_search_calls_snapshot=prior_stats.get("routing_catalog_search_calls"),
            ),
        }
    )

    return {
        "obligation_compare_items": [item.model_dump(mode="json") for item in validated],
        "obligation_findings": [finding.model_dump(mode="json") for finding in findings],
        "compliance_stats": compliance_stats,
        "warnings": compare_warnings,
    }
