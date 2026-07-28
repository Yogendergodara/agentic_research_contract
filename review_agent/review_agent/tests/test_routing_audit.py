"""Tests for routing audit builder (Phase R7 + W5b-2 Slice-0)."""

from __future__ import annotations

from review_agent.schemas.evidence_sufficiency import EvidenceSufficiencyResult
from review_agent.schemas.obligation_retrieval import ObligationRetrievalBundle
from review_agent.schemas.routing_plan import CatalogMatchResult, ObligationRoutingPlan
from review_agent.services.routing_audit import build_routing_audit


def test_audit_blob_complete():
    doc_id = "11111111-1111-1111-1111-111111111111"
    audit = build_routing_audit(
        obligation_id="2.3-o0",
        section_id="2.3",
        plan=ObligationRoutingPlan(
            obligation_id="2.3-o0",
            routing_source="registry_alias",
            confidence=1.0,
            search_queries=["security practices"],
        ),
        match=CatalogMatchResult(
            obligation_id="2.3-o0",
            candidate_doc_ids=[doc_id],
            candidate_scores={doc_id: 1.0},
            routing_source="registry_alias",
        ),
        bundle=ObligationRetrievalBundle(
            obligation_id="2.3-o0",
            section_id="2.3",
            queries_used=["security practices"],
            candidate_doc_ids=[doc_id],
        ),
        evidence=EvidenceSufficiencyResult(
            obligation_id="2.3-o0",
            decision="compare",
            reason="evidence_sufficient",
            hit_count=2,
            max_relevance_score=0.81,
            concept_overlap_score=0.4,
            candidate_doc_coverage=1.0,
        ),
        indexed_policies=[{"document_id": doc_id, "title": "Security Practices Policy"}],
        obligation_text="Maintain information security controls",
        section_title="Security",
        dimension="security",
    )
    assert audit["routing_source"] == "registry_alias"
    assert audit["candidate_doc_ids"] == [doc_id]
    assert audit["candidate_titles"] == ["Security Practices Policy"]
    assert audit["evidence_decision"] == "compare"
    assert audit["hit_count"] == 2
    assert audit["max_relevance_score"] == 0.81
    assert audit["concept_overlap_score"] == 0.4
    assert audit["topic_match"] is True
    assert audit["topic_match_reason"] == "domain_overlap"
    assert audit["off_topic"] is False
    assert isinstance(audit["evidence"], dict)
    assert audit["evidence"]["decision"] == "compare"
    assert audit["evidence"]["max_relevance_score"] == 0.81
    assert audit["evidence"]["topic_match_reason"] == "domain_overlap"
    assert "shadow_catalog_strong_defer" in audit["evidence"]
    assert "shadow_low_routing_strict_defer" in audit["evidence"]
    assert "catalog_top_score" in audit["evidence"]


def test_audit_persists_off_topic_for_payment_vs_privacy():
    doc_id = "22222222-2222-2222-2222-222222222222"
    audit = build_routing_audit(
        obligation_id="pay-o0",
        section_id="4.1",
        plan=ObligationRoutingPlan(
            obligation_id="pay-o0",
            routing_source="llm",
            confidence=0.2,
            search_queries=["payment terms"],
        ),
        match=CatalogMatchResult(
            obligation_id="pay-o0",
            candidate_doc_ids=[doc_id],
            candidate_scores={doc_id: 0.12},
            routing_source="catalog_search",
            route_decision="expand",
        ),
        bundle=None,
        evidence=EvidenceSufficiencyResult(
            obligation_id="pay-o0",
            decision="ipc",
            reason="low_routing_confidence",
            hit_count=1,
            max_relevance_score=0.4,
            concept_overlap_score=0.2,
        ),
        indexed_policies=[{"document_id": doc_id, "title": "Privacy Policy"}],
        obligation_text="Customer shall pay all invoices",
    )
    assert audit["off_topic"] is True
    assert audit["topic_match_reason"] == "domain_mismatch"
    assert audit["evidence"]["reason"] == "low_routing_confidence"
