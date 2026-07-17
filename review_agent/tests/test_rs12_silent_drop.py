"""Phase 2 — RS-12 / RS-12b silent-drop fixes."""

from __future__ import annotations

from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest

from document_core.schemas.chunk import ChunkRole, DocumentKind, IndexedChunk, RetrievalHit
from review_agent.config import ReviewSettings
from review_agent.graph.obligation_retrieval_nodes import (
    evidence_sufficiency_node,
    obligation_retrieval_node,
)
from review_agent.schemas.obligation import ContractObligation
from review_agent.schemas.obligation_retrieval import ObligationRetrievalBundle
from review_agent.schemas.routing_plan import CatalogMatchResult, ObligationRoutingPlan
from review_agent.services.evidence_sufficiency import evaluate_evidence_sufficiency
from review_agent.services.ipc_classification import classify_ipc_reason_class


def _hit(*, score: float = 0.42, doc_id: str | None = None) -> RetrievalHit:
    did = UUID(doc_id) if doc_id else uuid4()
    chunk = IndexedChunk(
        chunk_id="c1",
        document_id=did,
        tenant_id="t1",
        kind=DocumentKind.POLICY,
        chunk_role=ChunkRole.PARENT,
        section_id="1",
        section_path="1",
        title="Vendor Management Policy",
        text="vendor payment and invoice controls",
    )
    return RetrievalHit(parent_chunk=chunk, matched_child_ids=[], score=score)


@pytest.mark.asyncio
async def test_rs12_retrieval_error_emits_fallback_bundle(monkeypatch):
    oid = "ob-fail"
    ob = ContractObligation(
        obligation_id=oid,
        section_id="s1",
        text="Customer shall pay invoices within thirty days.",
    )
    plan = ObligationRoutingPlan(
        obligation_id=oid,
        confidence=0.7,
        concepts=["payment", "invoice"],
    )
    match = CatalogMatchResult(
        obligation_id=oid,
        candidate_doc_ids=[str(uuid4())],
        route_decision="compare",
    )

    async def _boom(*_args, **_kwargs):
        raise RuntimeError("mcp timeout")

    monkeypatch.setattr(
        "review_agent.graph.obligation_retrieval_nodes.get_settings",
        lambda: ReviewSettings(
            obligation_routing_enabled=True,
            obligation_retrieval_enabled=True,
        ),
    )
    monkeypatch.setattr(
        "review_agent.graph.obligation_retrieval_nodes.obligation_routing_active",
        lambda *_a, **_k: True,
    )
    monkeypatch.setattr(
        "review_agent.graph.obligation_retrieval_nodes.retrieve_for_obligation",
        _boom,
    )

    out = await obligation_retrieval_node(
        {
            "tenant_id": "t1",
            "obligations": [ob.model_dump(mode="json")],
            "obligation_routing_by_id": {oid: plan.model_dump(mode="json")},
            "obligation_catalog_match_by_id": {oid: match.model_dump(mode="json")},
            "indexed_policies": [],
            "contract_sections": [],
        },
        AsyncMock(),
    )
    bundles = out.get("obligation_retrieval_by_id") or {}
    assert oid in bundles
    bundle = ObligationRetrievalBundle.model_validate(bundles[oid])
    assert bundle.skipped_reason == "retrieval_error"
    assert "mcp timeout" in str((bundle.retrieval_meta or {}).get("error") or "")
    assert out["compliance_stats"]["obligation_retrieval_errors"] == 1

    # Downstream evidence must surface honest IPC, not vanish.
    result = evaluate_evidence_sufficiency(
        obligation=ob,
        plan=plan,
        match=match,
        bundle=bundle,
        settings=ReviewSettings(),
    )
    assert result.decision == "ipc"
    assert result.reason == "retrieval_error"


@pytest.mark.asyncio
async def test_rs12_missing_plan_still_emits_bundle(monkeypatch):
    """Error handler must not throw if plan validate fails / plan absent."""
    oid = "ob-no-plan"
    ob = ContractObligation(obligation_id=oid, section_id="s1", text="Pay fees.")
    match = CatalogMatchResult(obligation_id=oid, route_decision="compare")

    async def _boom(*_args, **_kwargs):
        raise RuntimeError("down")

    monkeypatch.setattr(
        "review_agent.graph.obligation_retrieval_nodes.get_settings",
        lambda: ReviewSettings(
            obligation_routing_enabled=True,
            obligation_retrieval_enabled=True,
        ),
    )
    monkeypatch.setattr(
        "review_agent.graph.obligation_retrieval_nodes.obligation_routing_active",
        lambda *_a, **_k: True,
    )
    monkeypatch.setattr(
        "review_agent.graph.obligation_retrieval_nodes.retrieve_for_obligation",
        _boom,
    )

    # plans_raw entry is corrupt / incomplete — validate may fail; still emit bundle.
    out = await obligation_retrieval_node(
        {
            "tenant_id": "t1",
            "obligations": [ob.model_dump(mode="json")],
            "obligation_routing_by_id": {oid: {"obligation_id": oid}},  # incomplete-ish ok
            "obligation_catalog_match_by_id": {oid: match.model_dump(mode="json")},
            "indexed_policies": [],
            "contract_sections": [],
        },
        AsyncMock(),
    )
    bundles = out.get("obligation_retrieval_by_id") or {}
    assert oid in bundles
    assert bundles[oid]["skipped_reason"] == "retrieval_error"


@pytest.mark.asyncio
async def test_rs12b_expand_error_preserves_prior_hits(monkeypatch):
    doc_id = str(uuid4())
    oid = "ob-expand-fail"
    # Weak prior hits → first pass decides expand; expand then fails.
    prior_hit = _hit(score=0.12, doc_id=doc_id)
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
            concepts=["incident", "notification", "security"],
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
            policy_hits=[prior_hit],
            candidate_doc_ids=[doc_id],
            concepts=["incident", "notification", "security"],
        ).model_dump(mode="json")
    }

    async def _expand_boom(*_args, **_kwargs):
        raise RuntimeError("expand mcp fail")

    monkeypatch.setattr(
        "review_agent.graph.obligation_retrieval_nodes.get_settings",
        lambda: ReviewSettings(
            obligation_routing_enabled=True,
            obligation_routing_tenant_allowlist="t1",
            evidence_sufficiency_enabled=True,
            evidence_expand_concurrency=2,
            evidence_min_score=0.35,
            evidence_expand_max_rounds=2,
            evidence_min_concept_overlap=0.99,
            evidence_catalog_strong_defer_enabled=False,
            evidence_expand_exhausted_defer_enabled=False,
            evidence_low_routing_rerank_defer_enabled=False,
            evidence_rerank_bypass_enabled=False,
        ),
    )
    monkeypatch.setattr(
        "review_agent.graph.obligation_retrieval_nodes.retrieve_for_obligation",
        _expand_boom,
    )
    monkeypatch.setattr(
        "review_agent.graph.obligation_retrieval_nodes.obligation_routing_active",
        lambda *_a, **_k: True,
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
    assert oid in evidence, "expand failure must not silently drop obligation"
    row = evidence[oid]
    assert row["decision"] == "ipc"
    assert row["reason"] == "expand_error"
    assert row["hit_count"] >= 1
    assert float(row["max_relevance_score"]) == pytest.approx(0.12)
    stats = out.get("compliance_stats") or {}
    assert stats.get("obligation_evidence_expand_errors") == 1
    assert stats.get("obligation_evidence_ipc_count") >= 1
    assert stats.get("obligation_evidence_expand_count") == 1


def test_ipc_class_retrieval_and_expand_error():
    assert (
        classify_ipc_reason_class(
            gap_type="",
            source="obligation_ipc",
            rationale="",
            routing_audit={"evidence_reason": "retrieval_error"},
        )
        == "retrieval_weak"
    )
    assert (
        classify_ipc_reason_class(
            gap_type="",
            source="obligation_ipc",
            rationale="",
            routing_audit={"evidence_reason": "expand_error"},
        )
        == "retrieval_weak"
    )
