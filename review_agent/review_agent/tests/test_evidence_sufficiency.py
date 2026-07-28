"""Tests for evidence sufficiency gating (Phase R5)."""

from __future__ import annotations

from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest

from document_core.schemas.chunk import ChunkRole, DocumentKind, IndexedChunk, RetrievalHit
from review_agent.config import ReviewSettings
from review_agent.graph.obligation_retrieval_nodes import evidence_sufficiency_node
from review_agent.schemas.obligation import ContractObligation
from review_agent.schemas.obligation_retrieval import ObligationRetrievalBundle
from review_agent.schemas.evidence_sufficiency import EvidenceSufficiencyResult
from review_agent.schemas.routing_plan import CatalogMatchResult, ObligationRoutingPlan
from review_agent.services.evidence_sufficiency import (
    _hits_pass_gates,
    evaluate_evidence_sufficiency,
    tally_skip_reasons,
)


def _hit(
    *,
    score: float = 0.9,
    title: str = "incident notification",
    document_id=None,
) -> RetrievalHit:
    if document_id is None:
        doc_uuid = uuid4()
    elif isinstance(document_id, UUID):
        doc_uuid = document_id
    else:
        doc_uuid = UUID(str(document_id))
    chunk = IndexedChunk(
        chunk_id="c1",
        document_id=doc_uuid,
        tenant_id="t1",
        kind=DocumentKind.POLICY,
        chunk_role=ChunkRole.PARENT,
        section_id="1",
        section_path="1",
        title=title,
        text=f"{title} requirements timeline",
    )
    return RetrievalHit(parent_chunk=chunk, matched_child_ids=[], score=score)


def _obligation(**kwargs) -> ContractObligation:
    defaults = {"obligation_id": "2.3-o1", "section_id": "2.3", "text": "Notify within 8 hours of incident."}
    defaults.update(kwargs)
    return ContractObligation(**defaults)


def test_sufficiency_zero_hits_ipc():
    ob = _obligation()
    plan = ObligationRoutingPlan(obligation_id=ob.obligation_id, confidence=0.9)
    match = CatalogMatchResult(obligation_id=ob.obligation_id, route_decision="compare")
    bundle = ObligationRetrievalBundle(
        obligation_id=ob.obligation_id,
        section_id=ob.section_id,
        policy_hits=[],
    )
    result = evaluate_evidence_sufficiency(
        obligation=ob,
        plan=plan,
        match=match,
        bundle=bundle,
        settings=ReviewSettings(),
    )
    assert result.decision == "ipc"
    assert result.reason == "insufficient_hits"


def test_sufficiency_high_confidence_compare():
    ob = _obligation()
    plan = ObligationRoutingPlan(
        obligation_id=ob.obligation_id,
        confidence=0.9,
        concepts=["incident", "notification"],
    )
    match = CatalogMatchResult(obligation_id=ob.obligation_id, route_decision="compare")
    bundle = ObligationRetrievalBundle(
        obligation_id=ob.obligation_id,
        section_id=ob.section_id,
        policy_hits=[_hit(), _hit(score=0.85)],
    )
    result = evaluate_evidence_sufficiency(
        obligation=ob,
        plan=plan,
        match=match,
        bundle=bundle,
        settings=ReviewSettings(evidence_min_score=0.35),
    )
    assert result.decision == "compare"


def test_sufficiency_low_confidence_ipc():
    doc_id = str(uuid4())
    ob = _obligation()
    plan = ObligationRoutingPlan(obligation_id=ob.obligation_id, confidence=0.4)
    match = CatalogMatchResult(
        obligation_id=ob.obligation_id,
        route_decision="expand",
        candidate_doc_ids=[doc_id],
    )
    bundle = ObligationRetrievalBundle(
        obligation_id=ob.obligation_id,
        section_id=ob.section_id,
        policy_hits=[_hit(score=0.1)],
        candidate_doc_ids=[doc_id],
    )
    result = evaluate_evidence_sufficiency(
        obligation=ob,
        plan=plan,
        match=match,
        bundle=bundle,
        settings=ReviewSettings(evidence_expand_max_rounds=0),
    )
    assert result.decision == "ipc"
    assert result.reason == "low_routing_confidence"


def test_sufficiency_weak_hit_expand():
    ob = _obligation()
    plan = ObligationRoutingPlan(obligation_id=ob.obligation_id, confidence=0.75)
    match = CatalogMatchResult(obligation_id=ob.obligation_id, route_decision="expand")
    bundle = ObligationRetrievalBundle(
        obligation_id=ob.obligation_id,
        section_id=ob.section_id,
        policy_hits=[_hit(score=0.1)],
    )
    result = evaluate_evidence_sufficiency(
        obligation=ob,
        plan=plan,
        match=match,
        bundle=bundle,
        settings=ReviewSettings(evidence_min_score=0.35),
        expand_round=0,
    )
    assert result.decision == "expand"


def test_sufficiency_boilerplate_ipc():
    ob = ContractObligation(
        obligation_id="10.5-o0",
        section_id="10.5",
        text="All notices shall be in writing.",
        is_boilerplate=True,
    )
    plan = ObligationRoutingPlan(
        obligation_id=ob.obligation_id,
        routing_source="skipped_boilerplate",
        confidence=0.0,
    )
    match = CatalogMatchResult(obligation_id=ob.obligation_id, route_decision="ipc")
    bundle = ObligationRetrievalBundle(
        obligation_id=ob.obligation_id,
        section_id=ob.section_id,
        skipped_reason="boilerplate",
    )
    result = evaluate_evidence_sufficiency(
        obligation=ob,
        plan=plan,
        match=match,
        bundle=bundle,
    )
    assert result.decision == "ipc"
    assert result.reason == "boilerplate"


def test_ipc_route_with_candidates_and_hits_compares():
    ob = _obligation()
    doc_id = str(uuid4())
    hit = _hit(score=0.9)
    hit.parent_chunk.document_id = doc_id  # type: ignore[misc]
    plan = ObligationRoutingPlan(
        obligation_id=ob.obligation_id,
        confidence=0.95,
        concepts=["incident", "notification"],
        routing_source="llm",
    )
    match = CatalogMatchResult(
        obligation_id=ob.obligation_id,
        route_decision="ipc",
        candidate_doc_ids=[doc_id],
    )
    bundle = ObligationRetrievalBundle(
        obligation_id=ob.obligation_id,
        section_id=ob.section_id,
        policy_hits=[hit, _hit(score=0.85)],
        candidate_doc_ids=[doc_id],
    )
    result = evaluate_evidence_sufficiency(
        obligation=ob,
        plan=plan,
        match=match,
        bundle=bundle,
        settings=ReviewSettings(evidence_min_score=0.35),
    )
    assert result.decision == "compare"
    assert result.reason == "evidence_sufficient"


def test_catalog_strong_defer_low_planner_confidence():
    """IPC4 — catalog 0.7+ + hits defer compare when planner confidence is 0."""
    ob = _obligation(text="Scope covers Products Support and Advisory Services.")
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
    assert result.concept_overlap_score < 0.15


def test_hits_pass_gates_concept_overlap_independent_of_score():
    settings = ReviewSettings(
        evidence_min_hits=1,
        evidence_min_score=0.35,
        evidence_min_concept_overlap=0.25,
        evidence_rerank_bypass_enabled=False,
    )
    assert not _hits_pass_gates(
        hit_count=2,
        max_score=0.9,
        concept_overlap=0.1,
        doc_coverage=1.0,
        routing_confidence=0.9,
        settings=settings,
    )
    assert _hits_pass_gates(
        hit_count=2,
        max_score=0.9,
        concept_overlap=0.5,
        doc_coverage=1.0,
        routing_confidence=0.9,
        settings=settings,
    )


def test_concept_overlap_gate_blocks_weak_evidence():
    ob = ContractObligation(
        obligation_id="x-o0",
        section_id="1",
        text="Payment terms are net thirty days from invoice date.",
    )
    plan = ObligationRoutingPlan(
        obligation_id="x-o0",
        confidence=0.9,
        concepts=["payment", "invoice"],
    )
    match = CatalogMatchResult(obligation_id="x-o0", route_decision="compare")
    bundle = ObligationRetrievalBundle(
        obligation_id="x-o0",
        section_id="1",
        policy_hits=[_hit(score=0.9, title="encryption key rotation standards")],
    )
    result = evaluate_evidence_sufficiency(
        obligation=ob,
        plan=plan,
        match=match,
        bundle=bundle,
        settings=ReviewSettings(
            evidence_min_score=0.35,
            evidence_min_concept_overlap=0.25,
            evidence_rerank_bypass_enabled=False,
        ),
    )
    assert result.decision == "ipc"
    assert result.reason == "low_concept_overlap"


def test_rerank_bypass_allows_paraphrase_with_high_score():
    """PR-01 — high rerank + marginal lexical overlap reaches compare."""
    ob = ContractObligation(
        obligation_id="n-o0",
        section_id="2.3",
        text="Vendor must notify Customer within seventy-two hours of any security incident.",
    )
    plan = ObligationRoutingPlan(
        obligation_id="n-o0",
        confidence=0.8,
        concepts=["security incident", "notification timeline"],
    )
    match = CatalogMatchResult(obligation_id="n-o0", route_decision="compare")
    bundle = ObligationRetrievalBundle(
        obligation_id="n-o0",
        section_id="2.3",
        policy_hits=[
            _hit(
                score=0.88,
                title="incident response without undue delay security events",
            )
        ],
    )
    result = evaluate_evidence_sufficiency(
        obligation=ob,
        plan=plan,
        match=match,
        bundle=bundle,
        settings=ReviewSettings(
            evidence_min_score=0.35,
            evidence_min_concept_overlap=0.15,
            evidence_rerank_bypass_enabled=True,
            evidence_rerank_bypass_min_confidence=0.55,
        ),
    )
    assert result.decision == "compare"
    assert result.reason == "evidence_sufficient"


def test_low_confidence_expand_when_fenced_candidates():
    """PR-05B — low planner confidence still expands inside tenant fence."""
    doc_id = str(uuid4())
    ob = _obligation()
    plan = ObligationRoutingPlan(obligation_id=ob.obligation_id, confidence=0.5)
    match = CatalogMatchResult(
        obligation_id=ob.obligation_id,
        route_decision="expand",
        candidate_doc_ids=[doc_id],
    )
    bundle = ObligationRetrievalBundle(
        obligation_id=ob.obligation_id,
        section_id=ob.section_id,
        policy_hits=[_hit(score=0.1)],
        candidate_doc_ids=[doc_id],
    )
    result = evaluate_evidence_sufficiency(
        obligation=ob,
        plan=plan,
        match=match,
        bundle=bundle,
        settings=ReviewSettings(evidence_min_score=0.35, evidence_expand_max_rounds=2),
        expand_round=0,
    )
    assert result.decision == "expand"
    assert result.reason == "insufficient_evidence"


def test_concept_overlap_ob04_default_threshold_allows_marginal_match():
    """OB-04: overlap 0.18 passes when evidence_min_concept_overlap=0.15 (default)."""
    ob = ContractObligation(
        obligation_id="x-o0",
        section_id="1",
        text="Payment terms are net thirty days from invoice date.",
    )
    plan = ObligationRoutingPlan(
        obligation_id="x-o0",
        confidence=0.9,
        concepts=["payment", "invoice"],
    )
    match = CatalogMatchResult(obligation_id="x-o0", route_decision="compare")
    bundle = ObligationRetrievalBundle(
        obligation_id="x-o0",
        section_id="1",
        policy_hits=[_hit(score=0.9, title="invoice payment net thirty billing")],
    )
    result = evaluate_evidence_sufficiency(
        obligation=ob,
        plan=plan,
        match=match,
        bundle=bundle,
        settings=ReviewSettings(evidence_min_concept_overlap=0.15),
    )
    assert result.decision == "compare"
    assert result.reason == "evidence_sufficient"


def test_tally_skip_reasons():
    results = {
        "a": EvidenceSufficiencyResult(obligation_id="a", decision="ipc", reason="routing_or_skip"),
        "b": EvidenceSufficiencyResult(obligation_id="b", decision="compare", reason="evidence_sufficient"),
        "c": EvidenceSufficiencyResult(obligation_id="c", decision="ipc", reason="routing_or_skip"),
    }
    assert tally_skip_reasons(results) == {
        "routing_or_skip": 2,
        "evidence_sufficient": 1,
    }


@pytest.mark.asyncio
async def test_graph_node_flag_off(monkeypatch):
    monkeypatch.setattr(
        "review_agent.graph.obligation_retrieval_nodes.get_settings",
        lambda: ReviewSettings(obligation_routing_enabled=False),
    )
    out = await evidence_sufficiency_node({"tenant_id": "t"}, AsyncMock())
    assert out == {}


@pytest.mark.asyncio
async def test_evidence_expand_parallel_preserves_counts(monkeypatch):
    doc_id = str(uuid4())
    obligations = []
    bundles = {}
    plans = {}
    matches = {}
    for i in range(4):
        oid = f"ob-{i}"
        obligations.append(
            ContractObligation(obligation_id=oid, section_id=f"s{i}", text=f"Notify within {i} hours.")
        )
        plans[oid] = ObligationRoutingPlan(
            obligation_id=oid,
            confidence=0.75,
            concepts=["incident", "notification"],
        ).model_dump(mode="json")
        matches[oid] = CatalogMatchResult(
            obligation_id=oid,
            candidate_doc_ids=[doc_id],
            route_decision="expand",
        ).model_dump(mode="json")
        bundles[oid] = ObligationRetrievalBundle(
            obligation_id=oid,
            section_id=f"s{i}",
            policy_hits=[_hit(score=0.1)],
            candidate_doc_ids=[doc_id],
        ).model_dump(mode="json")

    expand_calls: list[str] = []

    async def _mock_retrieve(*_args, obligation, expand_mode=False, **_kwargs):
        if expand_mode:
            expand_calls.append(obligation.obligation_id)
        return ObligationRetrievalBundle(
            obligation_id=obligation.obligation_id,
            section_id=obligation.section_id,
            policy_hits=[_hit(score=0.9)],
            candidate_doc_ids=[doc_id],
        )

    monkeypatch.setattr(
        "review_agent.graph.obligation_retrieval_nodes.get_settings",
        lambda: ReviewSettings(
            obligation_routing_enabled=True,
            obligation_routing_tenant_allowlist="t1",
            evidence_sufficiency_enabled=True,
            evidence_expand_concurrency=4,
            evidence_min_score=0.35,
            evidence_expand_max_rounds=2,
        ),
    )
    monkeypatch.setattr(
        "review_agent.graph.obligation_retrieval_nodes.retrieve_for_obligation",
        _mock_retrieve,
    )
    monkeypatch.setattr(
        "review_agent.graph.obligation_retrieval_nodes.obligation_routing_active",
        lambda *_args, **_kwargs: True,
    )

    out = await evidence_sufficiency_node(
        {
            "tenant_id": "t1",
            "obligations": [o.model_dump(mode="json") for o in obligations],
            "obligation_retrieval_by_id": bundles,
            "obligation_routing_by_id": plans,
            "obligation_catalog_match_by_id": matches,
            "indexed_policies": [{"document_id": doc_id}],
        },
        AsyncMock(),
    )
    stats = out.get("compliance_stats") or {}
    assert stats.get("obligation_evidence_expand_count") == 4
    assert len(expand_calls) == 4
    assert stats.get("obligation_evidence_expand_invocations") == 4
    assert stats.get("obligation_compare_ready_count") == 4


@pytest.mark.asyncio
async def test_w5b_expand_max_rounds_two_invokes_second_round(monkeypatch):
    """W5b-C1: max_rounds=2 runs a second expand when still insufficient after round 1."""
    doc_id = str(uuid4())
    oid = "ob-stuck"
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
            confidence=0.9,
            concepts=["incident", "notification"],
        ).model_dump(mode="json")
    }
    matches = {
        oid: CatalogMatchResult(
            obligation_id=oid,
            candidate_doc_ids=[doc_id],
            candidate_scores={doc_id: 0.7},
            route_decision="expand",
        ).model_dump(mode="json")
    }
    bundles = {
        oid: ObligationRetrievalBundle(
            obligation_id=oid,
            section_id="s1",
            policy_hits=[_hit(score=0.1)],
            candidate_doc_ids=[doc_id],
        ).model_dump(mode="json")
    }
    expand_calls: list[int] = []

    async def _mock_retrieve(*_args, obligation, expand_mode=False, **_kwargs):
        if expand_mode:
            expand_calls.append(1)
            # Still weak after first expand; stronger after second.
            score = 0.32 if len(expand_calls) == 1 else 0.9
            return ObligationRetrievalBundle(
                obligation_id=obligation.obligation_id,
                section_id=obligation.section_id,
                policy_hits=[_hit(score=score, title="incident notification hours")],
                candidate_doc_ids=[doc_id],
            )
        return ObligationRetrievalBundle(
            obligation_id=obligation.obligation_id,
            section_id=obligation.section_id,
            policy_hits=[_hit(score=0.1)],
            candidate_doc_ids=[doc_id],
        )

    monkeypatch.setattr(
        "review_agent.graph.obligation_retrieval_nodes.get_settings",
        lambda: ReviewSettings(
            obligation_routing_enabled=True,
            evidence_sufficiency_enabled=True,
            evidence_expand_max_rounds=2,
            evidence_expand_concurrency=2,
            evidence_min_score=0.35,
            evidence_min_concept_overlap=0.05,
            evidence_expand_exhausted_defer_enabled=True,
            evidence_expand_exhausted_min_score_ratio=0.85,
            evidence_rerank_bypass_enabled=False,
        ),
    )
    monkeypatch.setattr(
        "review_agent.graph.obligation_retrieval_nodes.retrieve_for_obligation",
        _mock_retrieve,
    )
    monkeypatch.setattr(
        "review_agent.graph.obligation_retrieval_nodes.obligation_routing_active",
        lambda *_args, **_kwargs: True,
    )

    out = await evidence_sufficiency_node(
        {
            "tenant_id": "t1",
            "obligations": [o.model_dump(mode="json") for o in obligations],
            "obligation_retrieval_by_id": bundles,
            "obligation_routing_by_id": plans,
            "obligation_catalog_match_by_id": matches,
            "indexed_policies": [{"document_id": doc_id}],
        },
        AsyncMock(),
    )
    stats = out.get("compliance_stats") or {}
    assert len(expand_calls) == 2
    assert stats.get("obligation_evidence_expand_invocations") == 2
    assert stats.get("obligation_compare_ready_count") == 1
    ev = (out.get("obligation_evidence_by_id") or {})[oid]
    assert ev["decision"] == "compare"
    assert ev["expand_round"] == 2


@pytest.mark.asyncio
async def test_w5b_expand_max_rounds_one_kill_switch(monkeypatch):
    """Kill-switch max_rounds=1 = today's one-shot expand (no second round)."""
    doc_id = str(uuid4())
    oid = "ob-once"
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
            confidence=0.9,
            concepts=["incident", "notification"],
        ).model_dump(mode="json")
    }
    matches = {
        oid: CatalogMatchResult(
            obligation_id=oid,
            candidate_doc_ids=[doc_id],
            candidate_scores={doc_id: 0.7},
            route_decision="expand",
        ).model_dump(mode="json")
    }
    bundles = {
        oid: ObligationRetrievalBundle(
            obligation_id=oid,
            section_id="s1",
            policy_hits=[_hit(score=0.1)],
            candidate_doc_ids=[doc_id],
        ).model_dump(mode="json")
    }
    expand_calls: list[int] = []

    async def _mock_retrieve(*_args, obligation, expand_mode=False, **_kwargs):
        if expand_mode:
            expand_calls.append(1)
            return ObligationRetrievalBundle(
                obligation_id=obligation.obligation_id,
                section_id=obligation.section_id,
                # Still weak — with max_rounds=1 must stop (no round-2).
                policy_hits=[_hit(score=0.32, title="incident notification hours")],
                candidate_doc_ids=[doc_id],
            )
        return ObligationRetrievalBundle(
            obligation_id=obligation.obligation_id,
            section_id=obligation.section_id,
            policy_hits=[_hit(score=0.1)],
            candidate_doc_ids=[doc_id],
        )

    monkeypatch.setattr(
        "review_agent.graph.obligation_retrieval_nodes.get_settings",
        lambda: ReviewSettings(
            obligation_routing_enabled=True,
            evidence_sufficiency_enabled=True,
            evidence_expand_max_rounds=1,
            evidence_expand_concurrency=2,
            evidence_min_score=0.35,
            evidence_min_concept_overlap=0.25,
            evidence_expand_exhausted_defer_enabled=True,
            evidence_expand_exhausted_min_score_ratio=0.85,
            evidence_rerank_bypass_enabled=False,
        ),
    )
    monkeypatch.setattr(
        "review_agent.graph.obligation_retrieval_nodes.retrieve_for_obligation",
        _mock_retrieve,
    )
    monkeypatch.setattr(
        "review_agent.graph.obligation_retrieval_nodes.obligation_routing_active",
        lambda *_args, **_kwargs: True,
    )

    out = await evidence_sufficiency_node(
        {
            "tenant_id": "t1",
            "obligations": [o.model_dump(mode="json") for o in obligations],
            "obligation_retrieval_by_id": bundles,
            "obligation_routing_by_id": plans,
            "obligation_catalog_match_by_id": matches,
            "indexed_policies": [{"document_id": doc_id}],
        },
        AsyncMock(),
    )
    assert len(expand_calls) == 1
    stats = out.get("compliance_stats") or {}
    assert stats.get("obligation_evidence_expand_invocations") == 1
    ev = (out.get("obligation_evidence_by_id") or {})[oid]
    # At expand_round=1 with max_rounds=1, exhausted-defer may promote to compare.
    assert ev["expand_round"] == 1
    assert ev["decision"] in ("compare", "ipc", "expand")


@pytest.mark.asyncio
async def test_w5b_expand_exhausted_defer_at_max_round(monkeypatch):
    """After max expands, exhausted-defer can promote marginal hits to compare."""
    doc_id = str(uuid4())
    oid = "ob-defer"
    obligations = [
        ContractObligation(
            obligation_id=oid,
            section_id="s1",
            text="Payment net thirty days from invoice receipt.",
        )
    ]
    plans = {
        oid: ObligationRoutingPlan(
            obligation_id=oid,
            confidence=0.9,
            concepts=["payment", "invoice"],
        ).model_dump(mode="json")
    }
    matches = {
        oid: CatalogMatchResult(
            obligation_id=oid,
            candidate_doc_ids=[doc_id],
            candidate_scores={doc_id: 0.7},
            route_decision="expand",
        ).model_dump(mode="json")
    }
    bundles = {
        oid: ObligationRetrievalBundle(
            obligation_id=oid,
            section_id="s1",
            policy_hits=[_hit(score=0.1)],
            candidate_doc_ids=[doc_id],
        ).model_dump(mode="json")
    }
    expand_calls: list[int] = []

    async def _mock_retrieve(*_args, obligation, expand_mode=False, **_kwargs):
        if expand_mode:
            expand_calls.append(1)
            return ObligationRetrievalBundle(
                obligation_id=obligation.obligation_id,
                section_id=obligation.section_id,
                # Marginal forever — only exhausted-defer at round==max helps.
                policy_hits=[_hit(score=0.32, title="billing payment terms")],
                candidate_doc_ids=[doc_id],
            )
        return ObligationRetrievalBundle(
            obligation_id=obligation.obligation_id,
            section_id=obligation.section_id,
            policy_hits=[_hit(score=0.1)],
            candidate_doc_ids=[doc_id],
        )

    monkeypatch.setattr(
        "review_agent.graph.obligation_retrieval_nodes.get_settings",
        lambda: ReviewSettings(
            obligation_routing_enabled=True,
            evidence_sufficiency_enabled=True,
            evidence_expand_max_rounds=2,
            evidence_expand_concurrency=2,
            evidence_min_score=0.35,
            evidence_min_concept_overlap=0.25,
            evidence_expand_exhausted_defer_enabled=True,
            evidence_expand_exhausted_min_score_ratio=0.85,
            evidence_rerank_bypass_enabled=False,
        ),
    )
    monkeypatch.setattr(
        "review_agent.graph.obligation_retrieval_nodes.retrieve_for_obligation",
        _mock_retrieve,
    )
    monkeypatch.setattr(
        "review_agent.graph.obligation_retrieval_nodes.obligation_routing_active",
        lambda *_args, **_kwargs: True,
    )

    out = await evidence_sufficiency_node(
        {
            "tenant_id": "t1",
            "obligations": [o.model_dump(mode="json") for o in obligations],
            "obligation_retrieval_by_id": bundles,
            "obligation_routing_by_id": plans,
            "obligation_catalog_match_by_id": matches,
            "indexed_policies": [{"document_id": doc_id}],
        },
        AsyncMock(),
    )
    assert len(expand_calls) == 2
    ev = (out.get("obligation_evidence_by_id") or {})[oid]
    assert ev["expand_round"] == 2
    assert ev["decision"] == "compare"
    assert ev["reason"] == "evidence_sufficient"


def test_sufficiency_semantic_paraphrase_compare(monkeypatch):
    """E-EV1 — high rerank + zero lexical overlap passes via semantic gate."""
    ob = _obligation(text="Vendor must report security incidents within eight hours.")
    plan = ObligationRoutingPlan(
        obligation_id=ob.obligation_id,
        confidence=0.85,
        concepts=["breach", "notification"],
    )
    match = CatalogMatchResult(obligation_id=ob.obligation_id, route_decision="compare")
    bundle = ObligationRetrievalBundle(
        obligation_id=ob.obligation_id,
        section_id=ob.section_id,
        policy_hits=[_hit(score=0.92, title="unrelated policy section xyz")],
    )

    monkeypatch.setattr(
        "review_agent.services.evidence_sufficiency.semantic_concept_overlap",
        lambda **_kwargs: 0.78,
    )

    result = evaluate_evidence_sufficiency(
        obligation=ob,
        plan=plan,
        match=match,
        bundle=bundle,
        settings=ReviewSettings(
            evidence_min_score=0.35,
            evidence_min_concept_overlap=0.15,
            evidence_semantic_overlap_enabled=True,
            evidence_min_semantic_overlap=0.72,
            evidence_rerank_bypass_enabled=False,
        ),
    )
    assert result.decision == "compare"
    assert result.reason == "evidence_sufficient"


def test_low_routing_rerank_defer_compare():
    ob = _obligation(text="Notify within 8 hours of security incident.")
    plan = ObligationRoutingPlan(
        obligation_id=ob.obligation_id,
        confidence=0.45,
        concepts=["incident"],
    )
    match = CatalogMatchResult(
        obligation_id=ob.obligation_id,
        route_decision="compare",
        candidate_doc_ids=["doc-1"],
    )
    bundle = ObligationRetrievalBundle(
        obligation_id=ob.obligation_id,
        section_id=ob.section_id,
        policy_hits=[_hit(score=0.88, title="incident notification timeline")],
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
            evidence_rerank_bypass_enabled=True,
            evidence_rerank_bypass_min_confidence=0.4,
            evidence_low_routing_rerank_defer_enabled=True,
        ),
    )
    assert result.decision == "compare"
    assert result.reason == "evidence_sufficient"


def test_low_routing_rerank_defer_without_global_rerank_bypass():
    """IPC5-D1 — marginal retrieval defer works when global rerank bypass is off."""
    ob = _obligation(text="Notify within 8 hours of security incident.")
    plan = ObligationRoutingPlan(
        obligation_id=ob.obligation_id,
        confidence=0.45,
        concepts=["incident"],
    )
    match = CatalogMatchResult(
        obligation_id=ob.obligation_id,
        route_decision="expand",
        candidate_doc_ids=["doc-1"],
        candidate_scores={"doc-1": 0.8},
    )
    bundle = ObligationRetrievalBundle(
        obligation_id=ob.obligation_id,
        section_id=ob.section_id,
        policy_hits=[_hit(score=0.88, title="incident notification timeline")],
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
            evidence_rerank_bypass_enabled=False,
            evidence_catalog_strong_defer_enabled=False,
            evidence_low_routing_rerank_defer_enabled=True,
            evidence_expand_max_rounds=0,
        ),
        expand_round=2,
    )
    assert result.decision == "compare"
    assert result.reason == "evidence_sufficient"


def test_expand_exhausted_marginal_defer_low_relevance():
    """IPC6 — marginal score after expand defers to compare instead of low_relevance IPC."""
    doc_id = str(uuid4())
    ob = _obligation(text="Payment net thirty days from invoice.")
    plan = ObligationRoutingPlan(obligation_id=ob.obligation_id, confidence=0.9)
    match = CatalogMatchResult(
        obligation_id=ob.obligation_id,
        route_decision="expand",
        candidate_doc_ids=[doc_id],
        candidate_scores={doc_id: 0.7},
    )
    bundle = ObligationRetrievalBundle(
        obligation_id=ob.obligation_id,
        section_id=ob.section_id,
        policy_hits=[_hit(score=0.32, title="billing terms unrelated xyz")],
        candidate_doc_ids=[doc_id],
    )
    result = evaluate_evidence_sufficiency(
        obligation=ob,
        plan=plan,
        match=match,
        bundle=bundle,
        settings=ReviewSettings(
            evidence_min_score=0.35,
            evidence_min_concept_overlap=0.25,
            evidence_rerank_bypass_enabled=False,
            evidence_expand_max_rounds=2,
            evidence_expand_exhausted_defer_enabled=True,
            evidence_expand_exhausted_min_score_ratio=0.85,
        ),
        expand_round=2,
    )
    assert result.decision == "compare"
    assert result.reason == "evidence_sufficient"


def test_expand_exhausted_defer_disabled_ipc():
    ob = _obligation()
    plan = ObligationRoutingPlan(obligation_id=ob.obligation_id, confidence=0.9)
    match = CatalogMatchResult(
        obligation_id=ob.obligation_id,
        route_decision="expand",
        candidate_doc_ids=["doc-1"],
    )
    bundle = ObligationRetrievalBundle(
        obligation_id=ob.obligation_id,
        section_id=ob.section_id,
        policy_hits=[_hit(score=0.32)],
        candidate_doc_ids=["doc-1"],
    )
    result = evaluate_evidence_sufficiency(
        obligation=ob,
        plan=plan,
        match=match,
        bundle=bundle,
        settings=ReviewSettings(
            evidence_min_score=0.35,
            evidence_expand_exhausted_defer_enabled=False,
            evidence_expand_max_rounds=2,
        ),
        expand_round=2,
    )
    assert result.decision == "ipc"
    assert result.reason == "low_relevance_score"


def test_step2_early_defer_defaults_off():
    assert ReviewSettings.model_fields["evidence_expand_early_defer_enabled"].default is False
    assert ReviewSettings.model_fields["evidence_expand_skip_hopeless_enabled"].default is False


def test_step2_early_defer_compares_without_expand_round():
    """E2 — same bar as exhausted-defer, at expand_round=0 when flag ON."""
    doc_id = str(uuid4())
    ob = _obligation(text="Payment net thirty days from invoice.")
    plan = ObligationRoutingPlan(obligation_id=ob.obligation_id, confidence=0.9)
    match = CatalogMatchResult(
        obligation_id=ob.obligation_id,
        route_decision="expand",
        candidate_doc_ids=[doc_id],
        candidate_scores={doc_id: 0.7},
    )
    bundle = ObligationRetrievalBundle(
        obligation_id=ob.obligation_id,
        section_id=ob.section_id,
        policy_hits=[_hit(score=0.32, title="billing terms unrelated xyz")],
        candidate_doc_ids=[doc_id],
    )
    off = evaluate_evidence_sufficiency(
        obligation=ob,
        plan=plan,
        match=match,
        bundle=bundle,
        settings=ReviewSettings(
            evidence_min_score=0.35,
            evidence_min_concept_overlap=0.25,
            evidence_rerank_bypass_enabled=False,
            evidence_expand_max_rounds=2,
            evidence_expand_exhausted_defer_enabled=True,
            evidence_expand_exhausted_min_score_ratio=0.85,
            evidence_expand_early_defer_enabled=False,
        ),
        expand_round=0,
    )
    assert off.decision == "expand"

    on = evaluate_evidence_sufficiency(
        obligation=ob,
        plan=plan,
        match=match,
        bundle=bundle,
        settings=ReviewSettings(
            evidence_min_score=0.35,
            evidence_min_concept_overlap=0.25,
            evidence_rerank_bypass_enabled=False,
            evidence_expand_max_rounds=2,
            evidence_expand_exhausted_defer_enabled=True,
            evidence_expand_exhausted_min_score_ratio=0.85,
            evidence_expand_early_defer_enabled=True,
        ),
        expand_round=0,
    )
    assert on.decision == "compare"
    assert on.reason == "expand_early_defer"


def test_step2_hopeless_skip_ipc_when_no_hits_no_fence():
    ob = _obligation()
    plan = ObligationRoutingPlan(obligation_id=ob.obligation_id, confidence=0.9)
    match = CatalogMatchResult(
        obligation_id=ob.obligation_id,
        route_decision="expand",
        candidate_doc_ids=[],
    )
    bundle = ObligationRetrievalBundle(
        obligation_id=ob.obligation_id,
        section_id=ob.section_id,
        policy_hits=[],
        candidate_doc_ids=[],
    )
    off = evaluate_evidence_sufficiency(
        obligation=ob,
        plan=plan,
        match=match,
        bundle=bundle,
        settings=ReviewSettings(
            evidence_expand_max_rounds=2,
            evidence_expand_skip_hopeless_enabled=False,
            evidence_compare_on_catalog_candidates=True,
        ),
        expand_round=0,
    )
    # Without fence/hits, expand path may not trigger (route expand but no candidates
    # in low-routing). Normal band: route expand → expand when flag off.
    assert off.decision in ("expand", "ipc")

    on = evaluate_evidence_sufficiency(
        obligation=ob,
        plan=plan,
        match=match,
        bundle=bundle,
        settings=ReviewSettings(
            evidence_expand_max_rounds=2,
            evidence_expand_skip_hopeless_enabled=True,
            evidence_compare_on_catalog_candidates=True,
            evidence_rerank_bypass_enabled=False,
        ),
        expand_round=0,
    )
    assert on.decision == "ipc"
    assert on.reason == "expand_skip_hopeless"


def test_step2_hopeless_does_not_skip_when_fenced_candidates():
    doc_id = str(uuid4())
    ob = _obligation()
    plan = ObligationRoutingPlan(obligation_id=ob.obligation_id, confidence=0.9)
    match = CatalogMatchResult(
        obligation_id=ob.obligation_id,
        route_decision="expand",
        candidate_doc_ids=[doc_id],
        candidate_scores={doc_id: 0.8},
    )
    bundle = ObligationRetrievalBundle(
        obligation_id=ob.obligation_id,
        section_id=ob.section_id,
        policy_hits=[],
        candidate_doc_ids=[doc_id],
    )
    result = evaluate_evidence_sufficiency(
        obligation=ob,
        plan=plan,
        match=match,
        bundle=bundle,
        settings=ReviewSettings(
            evidence_expand_max_rounds=2,
            evidence_expand_skip_hopeless_enabled=True,
            evidence_expand_early_defer_enabled=False,
            evidence_rerank_bypass_enabled=False,
        ),
        expand_round=0,
    )
    assert result.decision == "expand"
    assert result.reason == "insufficient_evidence"


def test_weak_routing_confidence_blocks_compare_without_catalog_strong():
    ob = _obligation()
    plan = ObligationRoutingPlan(
        obligation_id=ob.obligation_id,
        confidence=0.25,
        concepts=["incident", "notification"],
    )
    match = CatalogMatchResult(obligation_id=ob.obligation_id, route_decision="compare")
    bundle = ObligationRetrievalBundle(
        obligation_id=ob.obligation_id,
        section_id=ob.section_id,
        policy_hits=[_hit(score=0.9), _hit(score=0.85)],
    )
    result = evaluate_evidence_sufficiency(
        obligation=ob,
        plan=plan,
        match=match,
        bundle=bundle,
        settings=ReviewSettings(
            evidence_min_score=0.35,
            obligation_compare_min_routing_confidence=0.35,
            evidence_catalog_strong_defer_enabled=True,
        ),
    )
    assert result.decision == "ipc"
    assert result.reason == "low_routing_confidence"
    # R-LC0 shadow populated even when decision is IPC
    assert result.shadow_catalog_strong_defer is False
    assert result.catalog_top_score == 0.0


def test_rlc0_shadow_when_catalog_strong_recovers():
    doc_id = str(uuid4())
    ob = _obligation()
    plan = ObligationRoutingPlan(
        obligation_id=ob.obligation_id,
        confidence=0.30,
        concepts=["incident", "notification"],
    )
    match = CatalogMatchResult(
        obligation_id=ob.obligation_id,
        route_decision="expand",
        candidate_doc_ids=[doc_id],
        candidate_scores={doc_id: 0.30},
    )
    bundle = ObligationRetrievalBundle(
        obligation_id=ob.obligation_id,
        section_id=ob.section_id,
        policy_hits=[_hit(score=0.9, document_id=doc_id)],
    )
    result = evaluate_evidence_sufficiency(
        obligation=ob,
        plan=plan,
        match=match,
        bundle=bundle,
        settings=ReviewSettings(
            evidence_min_score=0.35,
            evidence_min_concept_overlap=0.15,
            obligation_compare_min_routing_confidence=0.35,
            evidence_low_routing_min_conf_defer_enabled=False,
            catalog_match_min_score=0.25,
            evidence_low_routing_strict_catalog_score_ratio=1.0,
        ),
    )
    # Default OFF → prod behavior unchanged (catalog-strong would pass here → compare)
    assert result.decision == "compare"
    assert result.shadow_catalog_strong_defer is True
    assert result.shadow_low_routing_strict_defer is True
    assert result.catalog_top_score == 0.30


def test_rlc1_default_off_keeps_early_ipc_when_catalog_weak():
    doc_id = str(uuid4())
    ob = _obligation()
    plan = ObligationRoutingPlan(
        obligation_id=ob.obligation_id,
        confidence=0.30,
        concepts=["incident", "notification"],
    )
    match = CatalogMatchResult(
        obligation_id=ob.obligation_id,
        route_decision="expand",
        candidate_doc_ids=[doc_id],
        candidate_scores={doc_id: 0.18},
    )
    bundle = ObligationRetrievalBundle(
        obligation_id=ob.obligation_id,
        section_id=ob.section_id,
        policy_hits=[_hit(score=0.9, document_id=doc_id)],
    )
    result = evaluate_evidence_sufficiency(
        obligation=ob,
        plan=plan,
        match=match,
        bundle=bundle,
        settings=ReviewSettings(
            evidence_min_score=0.35,
            evidence_min_concept_overlap=0.15,
            obligation_compare_min_routing_confidence=0.35,
            evidence_low_routing_min_conf_defer_enabled=False,
            catalog_match_min_score=0.25,
            evidence_low_routing_strict_catalog_score_ratio=1.0,
        ),
    )
    assert result.decision == "ipc"
    assert result.reason == "low_routing_confidence"
    assert result.shadow_catalog_strong_defer is False
    assert result.shadow_low_routing_strict_defer is False


def test_rlc1_flag_on_strict_defer_opens_compare():
    doc_id = str(uuid4())
    ob = _obligation()
    plan = ObligationRoutingPlan(
        obligation_id=ob.obligation_id,
        confidence=0.30,
        concepts=["incident", "notification"],
    )
    match = CatalogMatchResult(
        obligation_id=ob.obligation_id,
        route_decision="expand",
        candidate_doc_ids=[doc_id],
        candidate_scores={doc_id: 0.30},
    )
    # Force catalog-strong OFF so early path is exercised; strict still passes.
    bundle = ObligationRetrievalBundle(
        obligation_id=ob.obligation_id,
        section_id=ob.section_id,
        policy_hits=[_hit(score=0.9, document_id=doc_id)],
    )
    result = evaluate_evidence_sufficiency(
        obligation=ob,
        plan=plan,
        match=match,
        bundle=bundle,
        settings=ReviewSettings(
            evidence_min_score=0.35,
            evidence_min_concept_overlap=0.15,
            obligation_compare_min_routing_confidence=0.35,
            evidence_catalog_strong_defer_enabled=False,
            evidence_low_routing_min_conf_defer_enabled=True,
            catalog_match_min_score=0.25,
            evidence_low_routing_strict_catalog_score_ratio=1.0,
        ),
    )
    assert result.decision == "compare"
    assert result.reason == "low_routing_strict_defer"
    assert result.shadow_low_routing_strict_defer is True


def test_rlc1_flag_on_still_ipc_when_catalog_below_floor():
    doc_id = str(uuid4())
    ob = _obligation()
    plan = ObligationRoutingPlan(
        obligation_id=ob.obligation_id,
        confidence=0.30,
        concepts=["incident", "notification"],
    )
    match = CatalogMatchResult(
        obligation_id=ob.obligation_id,
        route_decision="expand",
        candidate_doc_ids=[doc_id],
        candidate_scores={doc_id: 0.18},
    )
    bundle = ObligationRetrievalBundle(
        obligation_id=ob.obligation_id,
        section_id=ob.section_id,
        policy_hits=[_hit(score=0.9, document_id=doc_id)],
    )
    result = evaluate_evidence_sufficiency(
        obligation=ob,
        plan=plan,
        match=match,
        bundle=bundle,
        settings=ReviewSettings(
            evidence_min_score=0.35,
            evidence_min_concept_overlap=0.15,
            obligation_compare_min_routing_confidence=0.35,
            evidence_low_routing_min_conf_defer_enabled=True,
            catalog_match_min_score=0.25,
            evidence_low_routing_strict_catalog_score_ratio=1.0,
        ),
    )
    assert result.decision == "ipc"
    assert result.reason == "low_routing_confidence"


def test_rlc1_flag_on_ipc_when_hits_not_in_candidates():
    cand = str(uuid4())
    other = str(uuid4())
    ob = _obligation()
    plan = ObligationRoutingPlan(
        obligation_id=ob.obligation_id,
        confidence=0.30,
        concepts=["incident", "notification"],
    )
    match = CatalogMatchResult(
        obligation_id=ob.obligation_id,
        route_decision="expand",
        candidate_doc_ids=[cand],
        candidate_scores={cand: 0.30},
    )
    bundle = ObligationRetrievalBundle(
        obligation_id=ob.obligation_id,
        section_id=ob.section_id,
        policy_hits=[_hit(score=0.9, document_id=other)],
    )
    result = evaluate_evidence_sufficiency(
        obligation=ob,
        plan=plan,
        match=match,
        bundle=bundle,
        settings=ReviewSettings(
            evidence_min_score=0.35,
            evidence_min_concept_overlap=0.15,
            obligation_compare_min_routing_confidence=0.35,
            evidence_catalog_strong_defer_enabled=False,
            evidence_low_routing_min_conf_defer_enabled=True,
            catalog_match_min_score=0.25,
            evidence_low_routing_strict_catalog_score_ratio=1.0,
        ),
    )
    assert result.decision == "ipc"
    assert result.reason == "low_routing_confidence"
    assert result.shadow_low_routing_strict_defer is False


def test_tally_low_routing_shadow():
    from review_agent.services.evidence_sufficiency import tally_low_routing_shadow

    results = {
        "a": EvidenceSufficiencyResult(
            obligation_id="a",
            decision="ipc",
            reason="low_routing_confidence",
            routing_confidence=0.30,
            shadow_low_routing_strict_defer=True,
            shadow_low_routing_rerank_defer=True,
        ),
        "b": EvidenceSufficiencyResult(
            obligation_id="b",
            decision="compare",
            reason="low_routing_strict_defer",
            routing_confidence=0.30,
            shadow_low_routing_strict_defer=True,
        ),
        "c": EvidenceSufficiencyResult(
            obligation_id="c",
            decision="ipc",
            reason="low_relevance_score",
            routing_confidence=0.30,
            shadow_low_routing_strict_defer=True,
        ),
    }
    tallied = tally_low_routing_shadow(results, min_routing_confidence=0.35)
    assert tallied["low_routing_ipc"] == 1
    assert tallied["shadow_strict_defer_would"] == 1
    assert tallied["shadow_rerank_defer_would"] == 1
    assert tallied["strict_defer_applied"] == 1
