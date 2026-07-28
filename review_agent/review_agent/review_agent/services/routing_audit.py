"""Build obligation routing audit blobs for findings and artifacts (Phase R7 + W5b-2 S0)."""

from __future__ import annotations

from typing import Any

from review_agent.schemas.evidence_sufficiency import EvidenceSufficiencyResult
from review_agent.schemas.obligation_retrieval import ObligationRetrievalBundle
from review_agent.schemas.routing_plan import CatalogMatchResult, ObligationRoutingPlan
from review_agent.services.routing_topic_gate import (
    evaluate_topic_gate,
    is_off_topic,
)


def _title_for_doc(document_id: str, indexed_policies: list[dict]) -> str:
    for entry in indexed_policies:
        if str(entry.get("document_id") or "") == document_id:
            return str(entry.get("title") or "").strip()
    return ""


def build_routing_audit(
    *,
    obligation_id: str,
    section_id: str,
    plan: ObligationRoutingPlan,
    match: CatalogMatchResult,
    bundle: ObligationRetrievalBundle | None,
    evidence: EvidenceSufficiencyResult | None,
    indexed_policies: list[dict] | None = None,
    obligation_text: str = "",
    section_title: str = "",
    dimension: str = "",
) -> dict[str, Any]:
    policies = indexed_policies or []
    candidate_ids = list(match.candidate_doc_ids or [])
    candidate_titles = [_title_for_doc(doc_id, policies) for doc_id in candidate_ids]
    hit_count = (
        evidence.hit_count
        if evidence
        else len((bundle.policy_hits if bundle else []) or [])
    )
    max_score = float(evidence.max_relevance_score) if evidence else 0.0
    concept_overlap = float(evidence.concept_overlap_score) if evidence else 0.0
    doc_coverage = float(evidence.candidate_doc_coverage) if evidence else 0.0
    expand_round = int(evidence.expand_round) if evidence else 0
    decision = evidence.decision if evidence else ""
    reason = evidence.reason if evidence else ""

    topic = evaluate_topic_gate(
        obligation_text=obligation_text or "",
        section_title=section_title or "",
        dimension=dimension or "",
        candidate_titles=candidate_titles,
    )
    # Informational only — never upgrades recoverable / topic_match alone (Slice-0 DA).
    lexical_overlap_pass = concept_overlap >= 0.15

    nested_evidence = {
        "decision": decision,
        "reason": reason,
        "hit_count": hit_count,
        "max_relevance_score": max_score,
        "concept_overlap_score": concept_overlap,
        "candidate_doc_coverage": doc_coverage,
        "expand_round": expand_round,
        "topic_match": topic.match,
        "topic_match_reason": topic.reason,
        "off_topic": is_off_topic(topic),
        "catalog_top_score": float(evidence.catalog_top_score) if evidence else 0.0,
        "shadow_catalog_strong_defer": bool(
            evidence.shadow_catalog_strong_defer if evidence else False
        ),
        "shadow_low_routing_rerank_defer": bool(
            evidence.shadow_low_routing_rerank_defer if evidence else False
        ),
        "shadow_low_routing_strict_defer": bool(
            evidence.shadow_low_routing_strict_defer if evidence else False
        ),
    }

    return {
        "obligation_id": obligation_id,
        "section_id": section_id,
        "section_title": section_title or "",
        "routing_source": plan.routing_source,
        "routing_confidence": plan.confidence,
        "candidate_doc_ids": candidate_ids,
        "candidate_titles": candidate_titles,
        "candidate_scores": dict(match.candidate_scores or {}),
        "rejected": list(match.rejected or []),
        "queries_used": list(
            (bundle.queries_used if bundle else [])
            or match.queries_used
            or plan.search_queries
        ),
        "catalog_match_source": match.routing_source,
        "evidence_decision": decision,
        "evidence_reason": reason,
        "hit_count": hit_count,
        "expand_round": expand_round,
        "max_relevance_score": max_score,
        "concept_overlap_score": concept_overlap,
        "candidate_doc_coverage": doc_coverage,
        "topic_match": topic.match,
        "topic_match_reason": topic.reason,
        "topic_obl_domains": list(topic.obl_domains),
        "topic_title_domains": list(topic.title_domains),
        "off_topic": is_off_topic(topic),
        "lexical_overlap_pass": lexical_overlap_pass,
        "evidence": nested_evidence,
    }
