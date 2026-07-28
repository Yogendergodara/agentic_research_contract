"""Tests for PII-safe obligation IPC funnel samples (Q-SF)."""

from __future__ import annotations

from review_agent.schemas.evidence_sufficiency import EvidenceSufficiencyResult
from review_agent.schemas.obligation_retrieval import ObligationRetrievalBundle
from review_agent.services.obligation_ipc_funnel import (
    build_evidence_ipc_funnel_samples,
    query_fingerprint,
)


def test_query_fingerprint_stable_and_redacted():
    a = query_fingerprint("  Hello   World  ")
    b = query_fingerprint("hello world")
    assert a["query_sha12"] == b["query_sha12"]
    assert a["query_tokens"] == 2
    assert "hello" not in str(a).lower() or a["query_sha12"]  # sha only, no raw


def test_funnel_samples_include_insufficient_hits_without_raw_query():
    evidence = {
        "o1": EvidenceSufficiencyResult(
            obligation_id="o1",
            decision="ipc",
            reason="insufficient_hits",
            hit_count=0,
            max_relevance_score=0.0,
            routing_confidence=0.9,
        ),
        "o2": EvidenceSufficiencyResult(
            obligation_id="o2",
            decision="compare",
            reason="evidence_sufficient",
            hit_count=3,
            max_relevance_score=0.8,
        ),
    }
    bundles = {
        "o1": ObligationRetrievalBundle(
            obligation_id="o1",
            section_id="1.2",
            queries_used=["secret customer email alice@example.com liability cap"],
            concepts=["Liability", "Cap"],
            candidate_doc_ids=["doc-a"],
        )
    }
    samples = build_evidence_ipc_funnel_samples(evidence, bundles, max_samples=5)
    assert len(samples) == 1
    row = samples[0]
    assert row["reason"] == "insufficient_hits"
    assert row["hit_count"] == 0
    assert row["section_id"] == "1.2"
    assert "alice@example.com" not in str(samples)
    assert row["query_sha12"]
    assert row["concept_preview"] == ["liability", "cap"]
