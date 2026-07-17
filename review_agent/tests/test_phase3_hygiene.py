"""Phase 3 hygiene — RS-22, RS-2, RS-13 (no threshold / Slice-1 changes)."""

from __future__ import annotations

from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from document_core.schemas.chunk import ChunkRole, DocumentKind, IndexedChunk, RetrievalHit
from review_agent.config import ReviewSettings
from review_agent.graph.obligation_retrieval_nodes import evidence_sufficiency_node
from review_agent.schemas.obligation import ContractObligation
from review_agent.schemas.obligation_retrieval import ObligationRetrievalBundle
from review_agent.schemas.routing_plan import CatalogMatchResult, ObligationRoutingPlan
from review_agent.services.evidence_sufficiency import evaluate_evidence_sufficiency
from review_agent.services.ipc_classification import classify_ipc_reason_class


def _hit(*, score: float = 0.9, title: str = "incident notification") -> RetrievalHit:
    chunk = IndexedChunk(
        chunk_id="c1",
        document_id=uuid4(),
        tenant_id="t1",
        kind=DocumentKind.POLICY,
        chunk_role=ChunkRole.PARENT,
        section_id="1",
        section_path="1",
        title=title,
        text=f"{title} requirements timeline",
    )
    return RetrievalHit(parent_chunk=chunk, matched_child_ids=[], score=score)


def test_rs22_low_conf_gates_pass_returns_compare():
    """RS-22: gates_pass under low routing conf → compare (explicit return path)."""
    ob = ContractObligation(
        obligation_id="2.3-o1",
        section_id="2.3",
        text="Scope covers Products Support and Advisory Services.",
    )
    plan = ObligationRoutingPlan(
        obligation_id=ob.obligation_id,
        confidence=0.0,
        concepts=["scope"],
        routing_source="llm",
    )
    match = CatalogMatchResult(
        obligation_id=ob.obligation_id,
        route_decision="expand",
        candidate_doc_ids=["doc-1", "doc-2"],
        candidate_scores={"doc-1": 0.73, "doc-2": 0.45},
    )
    bundle = ObligationRetrievalBundle(
        obligation_id=ob.obligation_id,
        section_id=ob.section_id,
        policy_hits=[_hit(score=0.88, title="unrelated section xyz")],
        candidate_doc_ids=["doc-1"],
    )
    result = evaluate_evidence_sufficiency(
        obligation=ob,
        plan=plan,
        match=match,
        bundle=bundle,
        settings=ReviewSettings(
            evidence_min_score=0.35,
            evidence_min_concept_overlap=0.15,
            evidence_catalog_strong_defer_enabled=True,
            evidence_rerank_bypass_enabled=False,
            evidence_expand_max_rounds=0,
        ),
        expand_round=2,
    )
    assert result.decision == "compare"
    assert result.reason == "evidence_sufficient"


def test_rs2_unknown_obligation_ipc_reason_stays_unknown():
    """RS-2: obligation_ipc + unknown evidence_reason → unknown (dead fallthrough removed)."""
    assert (
        classify_ipc_reason_class(
            gap_type="",
            source="obligation_ipc",
            rationale="",
            routing_audit={"evidence_reason": "totally_unknown_reason_xyz"},
        )
        == "unknown"
    )


def test_rs13_expand_budget_exhausted_classifies_retrieval_weak():
    assert (
        classify_ipc_reason_class(
            gap_type="",
            source="obligation_ipc",
            rationale="",
            routing_audit={"evidence_reason": "expand_budget_exhausted"},
        )
        == "retrieval_weak"
    )


@pytest.mark.asyncio
async def test_rs13_max_rounds_zero_relabels_expand_and_counts_ipc(monkeypatch):
    """Node: if evaluate returns expand but max_rounds=0 → ipc + ipc_count.

    Note: evaluate itself never emits expand when max_rounds=0 (expand_round < 0
    is impossible). This test stubs evaluate so the node leftover path is covered.
    """
    from review_agent.schemas.evidence_sufficiency import EvidenceSufficiencyResult

    doc_id = str(uuid4())
    oid = "ob-budget-0"
    obligations = [
        ContractObligation(
            obligation_id=oid,
            section_id="s1",
            text="Vendor must notify security incidents within eight hours.",
        )
    ]
    plans = {
        oid: ObligationRoutingPlan(
            obligation_id=oid,
            confidence=0.75,
            concepts=["incident", "notification"],
        ).model_dump(mode="json")
    }
    matches = {
        oid: CatalogMatchResult(
            obligation_id=oid,
            candidate_doc_ids=[doc_id],
            route_decision="expand",
        ).model_dump(mode="json")
    }
    bundles = {
        oid: ObligationRetrievalBundle(
            obligation_id=oid,
            section_id="s1",
            policy_hits=[_hit(score=0.12)],
            candidate_doc_ids=[doc_id],
        ).model_dump(mode="json")
    }

    def _stub_evaluate(**_kwargs):
        return EvidenceSufficiencyResult(
            obligation_id=oid,
            decision="expand",
            reason="insufficient_evidence",
            hit_count=1,
            max_relevance_score=0.12,
            expand_round=0,
        )

    monkeypatch.setattr(
        "review_agent.graph.obligation_retrieval_nodes.get_settings",
        lambda: ReviewSettings(
            obligation_routing_enabled=True,
            obligation_routing_tenant_allowlist="t1",
            evidence_sufficiency_enabled=True,
            evidence_expand_max_rounds=0,
        ),
    )
    monkeypatch.setattr(
        "review_agent.graph.obligation_retrieval_nodes.obligation_routing_active",
        lambda *_a, **_k: True,
    )
    monkeypatch.setattr(
        "review_agent.graph.obligation_retrieval_nodes.evaluate_evidence_sufficiency",
        _stub_evaluate,
    )

    out = await evidence_sufficiency_node(
        {
            "tenant_id": "t1",
            "obligations": [o.model_dump(mode="json") for o in obligations],
            "obligation_retrieval_by_id": bundles,
            "obligation_routing_by_id": plans,
            "obligation_catalog_match_by_id": matches,
            "indexed_policies": [{"document_id": doc_id, "title": "InfoSec"}],
        },
        AsyncMock(),
    )
    evidence = out.get("obligation_evidence_by_id") or {}
    assert oid in evidence
    row = evidence[oid]
    assert row["decision"] == "ipc"
    assert row["reason"] == "expand_budget_exhausted"
    stats = out.get("compliance_stats") or {}
    assert stats.get("obligation_evidence_ipc_count") == 1
    assert stats.get("obligation_evidence_expand_count") == 0
    assert stats.get("obligation_compare_ready_count") == 0
