"""Phase C L0+L1 (+ inert L2) production-safe unit tests — flags default OFF."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest
from document_core.schemas.chunk import ChunkRole, DocumentKind, IndexedChunk, RetrievalHit

from review_agent.config import ReviewSettings, build_runtime_settings_snapshot
from review_agent.schemas.obligation import ContractObligation
from review_agent.schemas.routing_plan import CatalogMatchResult, ObligationRoutingPlan
from review_agent.schemas.section_retrieval import SectionRetrievalBundle
from review_agent.services.obligation_coverage import (
    explicit_mentions_unmatched,
    obligation_hits_coverage_ok,
)
from review_agent.services.obligation_retrieval import (
    _ladder_exit_sufficient,
    retrieve_for_obligation,
)


def _hit(
    doc_id: str,
    *,
    chunk_id: str = "c1",
    score: float = 0.8,
    title: str = "Security Practices",
    text: str = "encryption controls",
    categories: list[str] | None = None,
) -> RetrievalHit:
    chunk = IndexedChunk(
        chunk_id=chunk_id,
        document_id=UUID(doc_id) if len(doc_id) == 36 else uuid4(),
        tenant_id="t1",
        kind=DocumentKind.POLICY,
        chunk_role=ChunkRole.PARENT,
        section_id="1",
        section_path="1",
        title=title,
        text=text,
        metadata={"categories": categories or []},
    )
    if len(doc_id) == 36:
        chunk = chunk.model_copy(update={"document_id": UUID(doc_id)})
    return RetrievalHit(parent_chunk=chunk, matched_child_ids=[], score=score)


def _base_settings(**kwargs) -> ReviewSettings:
    defaults = {
        "retrieval_relevance_gate_enabled": False,
        "obligation_retrieval_max_queries": 3,
        "evidence_min_hits": 1,
        "evidence_min_score": 0.35,
        # Phase C defaults must remain OFF / None in production-safe path.
        "obligation_retrieval_ladder_exit_min_score": None,
        "obligation_retrieval_exit_after_relevance_enabled": False,
        "obligation_retrieval_family_coverage_exit_enabled": False,
        "obligation_retrieval_ladder_shadow_enabled": False,
    }
    defaults.update(kwargs)
    return ReviewSettings(**defaults)


def _compare_match_plan():
    doc_id = str(uuid4())
    ob = ContractObligation(obligation_id="x-o0", section_id="2.3", text="incident")
    plan = ObligationRoutingPlan(
        obligation_id="x-o0",
        search_queries=["q1 breach", "q2 response", "q3 timeline"],
        confidence=0.9,
    )
    match = CatalogMatchResult(
        obligation_id="x-o0",
        candidate_doc_ids=[doc_id],
        route_decision="compare",
    )
    return doc_id, ob, plan, match


def test_phase_c_flags_default_off():
    fields = ReviewSettings.model_fields
    assert fields["obligation_retrieval_ladder_exit_min_score"].default is None
    assert fields["obligation_retrieval_exit_after_relevance_enabled"].default is False
    assert fields["obligation_retrieval_family_coverage_exit_enabled"].default is False
    assert fields["obligation_retrieval_ladder_shadow_enabled"].default is False


def test_c0_snapshot_includes_obligation_knobs(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("SR01_RETRIEVAL_BOOTSTRAP_APPLIED", raising=False)
    monkeypatch.delenv("SR01_RETRIEVAL_OPT_OUT", raising=False)
    core = MagicMock()
    core.reranker_enabled = False
    core.reranker_backend = "cross_encoder"
    core.reranker_fusion_retrieval_weight = 0.10
    # Explicit knobs — avoid local .env contamination of ReviewSettings().
    review = ReviewSettings(
        obligation_retrieval_skip_resolved_sections=True,
        obligation_retrieval_section_hit_reuse=True,
        obligation_retrieval_keep_best_fallback=True,
        obligation_retrieval_ladder_exit_min_score=None,
        obligation_retrieval_exit_after_relevance_enabled=False,
        obligation_retrieval_family_coverage_exit_enabled=False,
        obligation_retrieval_ladder_shadow_enabled=False,
        ipc3_boilerplate_substantive_override_enabled=False,
        evidence_min_hits=1,
        evidence_min_score=0.35,
    )
    snap = build_runtime_settings_snapshot(review, core=core)
    assert snap["obligation_retrieval_skip_resolved_sections"] is True
    assert snap["obligation_retrieval_section_hit_reuse"] is True
    assert snap["obligation_retrieval_keep_best_fallback"] is True
    assert snap["obligation_retrieval_ladder_exit_min_score_set"] is False
    assert snap["obligation_retrieval_ladder_exit_min_score"] == review.evidence_min_score
    assert snap["obligation_retrieval_exit_after_relevance_enabled"] is False
    assert snap["obligation_retrieval_family_coverage_exit_enabled"] is False
    assert snap["obligation_retrieval_ladder_shadow_enabled"] is False
    assert snap["ipc3_boilerplate_substantive_override_enabled"] is False
    assert snap["evidence_min_hits"] == 1
    assert "retrieval_profile_label" in snap


def test_c2_ladder_exit_sufficient_none_matches_evidence_floor():
    cfg = _base_settings(evidence_min_score=0.35)
    assert _ladder_exit_sufficient([_hit(str(uuid4()), score=0.36)], cfg) is True
    assert _ladder_exit_sufficient([_hit(str(uuid4()), score=0.34)], cfg) is False


def test_c2_ladder_exit_sufficient_custom_floor():
    cfg = _base_settings(obligation_retrieval_ladder_exit_min_score=0.60)
    assert _ladder_exit_sufficient([_hit(str(uuid4()), score=0.55)], cfg) is False
    assert _ladder_exit_sufficient([_hit(str(uuid4()), score=0.61)], cfg) is True


@pytest.mark.asyncio
async def test_c1_early_exit_meta_includes_raw_and_post_relevance(monkeypatch):
    doc_id, ob, plan, match = _compare_match_plan()

    async def _mock_attempt(client, *, query, **kwargs):
        return [_hit(doc_id, score=0.9)], {"final_count": 1}

    monkeypatch.setattr(
        "review_agent.services.obligation_retrieval.retrieve_hybrid_attempt",
        _mock_attempt,
    )
    bundle = await retrieve_for_obligation(
        AsyncMock(),
        obligation=ob,
        plan=plan,
        match=match,
        tenant_id="t1",
        contract_type=None,
        policy_type=None,
        settings=_base_settings(obligation_retrieval_adaptive_ladder=True),
    )
    meta = bundle.retrieval_meta or {}
    assert meta.get("ladder_early_exit") is True
    assert meta.get("exit_before_relevance") is True
    assert meta.get("ladder_exit_raw_hit_count") == 1
    assert meta.get("ladder_exit_raw_max_score") == 0.9
    assert meta.get("remaining_queries_skipped") == 2
    assert meta.get("post_relevance_hit_count") == 1
    assert meta.get("shadow_ran") is not True  # shadow default OFF


@pytest.mark.asyncio
async def test_c1_early_exit_pre_relevance_empty_counter(monkeypatch):
    doc_id, ob, plan, match = _compare_match_plan()

    async def _mock_attempt(client, *, query, **kwargs):
        return [_hit(doc_id, score=0.9)], {"final_count": 1}

    monkeypatch.setattr(
        "review_agent.services.obligation_retrieval.retrieve_hybrid_attempt",
        _mock_attempt,
    )

    def _empty_relevance(hits, **kwargs):
        return [], {"relevance_dropped": len(hits), "relevance_gate_applied": True}

    monkeypatch.setattr(
        "review_agent.services.obligation_retrieval._apply_relevance_filter",
        _empty_relevance,
    )
    bundle = await retrieve_for_obligation(
        AsyncMock(),
        obligation=ob,
        plan=plan,
        match=match,
        tenant_id="t1",
        contract_type=None,
        policy_type=None,
        settings=_base_settings(
            obligation_retrieval_adaptive_ladder=True,
            retrieval_relevance_gate_enabled=True,
        ),
    )
    meta = bundle.retrieval_meta or {}
    assert meta.get("ladder_early_exit") is True
    assert meta.get("ladder_early_exit_pre_relevance_empty") is True
    assert meta.get("post_relevance_hit_count") == 0
    assert bundle.policy_hits == []


@pytest.mark.asyncio
async def test_c1_shadow_runs_remaining_without_changing_hits(monkeypatch):
    doc_id, ob, plan, match = _compare_match_plan()
    calls: list[str] = []

    async def _mock_attempt(client, *, query, **kwargs):
        calls.append(query)
        if query == "q1 breach":
            return [_hit(doc_id, chunk_id="early", score=0.9)], {"final_count": 1}
        return [_hit(doc_id, chunk_id="later", score=0.95)], {"final_count": 1}

    monkeypatch.setattr(
        "review_agent.services.obligation_retrieval.retrieve_hybrid_attempt",
        _mock_attempt,
    )
    bundle = await retrieve_for_obligation(
        AsyncMock(),
        obligation=ob,
        plan=plan,
        match=match,
        tenant_id="t1",
        contract_type=None,
        policy_type=None,
        settings=_base_settings(
            obligation_retrieval_adaptive_ladder=True,
            obligation_retrieval_ladder_shadow_enabled=True,
            obligation_retrieval_parallel_queries=False,
        ),
    )
    meta = bundle.retrieval_meta or {}
    assert meta.get("ladder_early_exit") is True
    assert meta.get("shadow_ran") is True
    assert meta.get("shadow_queries_executed") == 2
    # Primary result still early-exit hit only — shadow must not replace.
    assert {h.parent_chunk.chunk_id for h in bundle.policy_hits} == {"early"}
    assert len(calls) == 3  # 1 primary + 2 shadow


@pytest.mark.asyncio
async def test_c4_reuse_offered_accepted_meta(monkeypatch):
    doc_id = str(uuid4())

    async def _mock_attempt(client, **kwargs):
        raise AssertionError("MCP must not run on accepted reuse")

    monkeypatch.setattr(
        "review_agent.services.obligation_retrieval.retrieve_hybrid_attempt",
        _mock_attempt,
    )
    ob = ContractObligation(obligation_id="x-o0", section_id="2.3", text="incident")
    plan = ObligationRoutingPlan(obligation_id="x-o0", search_queries=["q1"], confidence=0.9)
    match = CatalogMatchResult(
        obligation_id="x-o0",
        candidate_doc_ids=[doc_id],
        route_decision="compare",
    )
    section_bundle = SectionRetrievalBundle(
        section_id="2.3",
        categories=["incident"],
        policy_hits=[_hit(doc_id, score=0.85)],
    )
    bundle = await retrieve_for_obligation(
        AsyncMock(),
        obligation=ob,
        plan=plan,
        match=match,
        tenant_id="t1",
        contract_type=None,
        policy_type=None,
        settings=_base_settings(obligation_retrieval_section_hit_reuse=True),
        section_bundle=section_bundle,
    )
    meta = bundle.retrieval_meta or {}
    assert meta.get("section_hit_reuse_offered") is True
    assert meta.get("section_hit_reuse_accepted") is True
    assert meta.get("section_hit_reuse") is True


@pytest.mark.asyncio
async def test_c4_fenced_catalog_miss_propagated():
    ob = ContractObligation(obligation_id="x-o0", section_id="2.3", text="incident")
    plan = ObligationRoutingPlan(obligation_id="x-o0", confidence=0.9)
    match = CatalogMatchResult(
        obligation_id="x-o0",
        candidate_doc_ids=[],
        route_decision="compare",
        fenced_catalog_miss=True,
    )
    bundle = await retrieve_for_obligation(
        AsyncMock(),
        obligation=ob,
        plan=plan,
        match=match,
        tenant_id="t1",
        contract_type=None,
        policy_type=None,
        settings=_base_settings(),
    )
    assert bundle.skipped_reason == "empty_fence"
    assert bundle.retrieval_meta.get("fenced_catalog_miss") is True


def test_c4_aggregate_counters():
    from review_agent.graph.obligation_retrieval_nodes import (
        _aggregate_obligation_retrieval_stats,
    )
    from review_agent.schemas.obligation_retrieval import ObligationRetrievalBundle

    bundles = {
        "a": ObligationRetrievalBundle(
            obligation_id="a",
            section_id="1",
            retrieval_meta={
                "ladder_early_exit": True,
                "ladder_early_exit_pre_relevance_empty": True,
                "section_hit_reuse_offered": True,
                "section_hit_reuse_rejected": True,
                "section_hit_reuse_reject_reason": "relevance_below_ladder",
                "obligation_relevance_general_fallback": True,
                "fenced_catalog_miss": True,
                "queries_planned": 3,
                "queries_executed": 1,
                "query_steps": [{"q": 1}],
                "shadow_ran": True,
                "would_shadow_improve": True,
            },
        ),
        "b": ObligationRetrievalBundle(
            obligation_id="b",
            section_id="2",
            skipped_reason="section_path_resolved",
            retrieval_meta={"obligation_skip_section_sufficient": True},
        ),
        "c": ObligationRetrievalBundle(
            obligation_id="c",
            section_id="3",
            retrieval_meta={
                "section_hit_reuse_offered": True,
                "section_hit_reuse_accepted": True,
                "section_hit_reuse_evidence_sufficient": True,
                "queries_planned": 0,
                "queries_executed": 0,
                "query_steps": [],
            },
        ),
    }
    stats = _aggregate_obligation_retrieval_stats(bundles)
    assert stats["obligation_retrieval_ladder_early_exit_count"] == 1
    assert stats["ladder_early_exit_pre_relevance_empty"] == 1
    assert stats["section_hit_reuse_offered"] == 2
    assert stats["section_hit_reuse_accepted"] == 1
    assert stats["section_hit_reuse_rejected"] == 1
    assert stats["section_hit_reuse_evidence_sufficient"] == 1
    assert stats["section_hit_reuse_reject_relevance_below_ladder"] == 1
    assert stats["obligation_skip_section_sufficient"] == 1
    assert stats["obligation_relevance_general_fallback"] == 1
    assert stats["fenced_catalog_miss"] == 1
    assert stats["obligation_ladder_shadow_ran"] == 1
    assert stats["obligation_ladder_shadow_would_improve"] == 1


@pytest.mark.asyncio
async def test_c1b_flag_off_keeps_raw_early_exit(monkeypatch):
    """L2 C1b OFF: strong raw q1 still early-exits even if relevance would empty."""
    doc_id, ob, plan, match = _compare_match_plan()
    calls: list[str] = []

    async def _mock_attempt(client, *, query, **kwargs):
        calls.append(query)
        return [_hit(doc_id, score=0.9)], {"final_count": 1}

    monkeypatch.setattr(
        "review_agent.services.obligation_retrieval.retrieve_hybrid_attempt",
        _mock_attempt,
    )

    def _empty_relevance(hits, **kwargs):
        return [], {"relevance_dropped": len(hits)}

    monkeypatch.setattr(
        "review_agent.services.obligation_retrieval._apply_relevance_filter",
        _empty_relevance,
    )
    bundle = await retrieve_for_obligation(
        AsyncMock(),
        obligation=ob,
        plan=plan,
        match=match,
        tenant_id="t1",
        contract_type=None,
        policy_type=None,
        settings=_base_settings(
            obligation_retrieval_adaptive_ladder=True,
            obligation_retrieval_exit_after_relevance_enabled=False,
            retrieval_relevance_gate_enabled=True,
        ),
    )
    assert len(calls) == 1
    assert bundle.retrieval_meta.get("ladder_early_exit") is True
    assert bundle.policy_hits == []


@pytest.mark.asyncio
async def test_c1b_flag_on_continues_when_post_relevance_empty(monkeypatch):
    doc_id, ob, plan, match = _compare_match_plan()
    calls: list[str] = []

    async def _mock_attempt(client, *, query, **kwargs):
        calls.append(query)
        if query == "q1 breach":
            return [_hit(doc_id, chunk_id="weak", score=0.9)], {"final_count": 1}
        return [_hit(doc_id, chunk_id="good", score=0.8)], {"final_count": 1}

    monkeypatch.setattr(
        "review_agent.services.obligation_retrieval.retrieve_hybrid_attempt",
        _mock_attempt,
    )

    def _selective_relevance(hits, **kwargs):
        kept = [h for h in hits if h.parent_chunk.chunk_id != "weak"]
        return kept, {"relevance_dropped": len(hits) - len(kept)}

    monkeypatch.setattr(
        "review_agent.services.obligation_retrieval._apply_relevance_filter",
        _selective_relevance,
    )
    bundle = await retrieve_for_obligation(
        AsyncMock(),
        obligation=ob,
        plan=plan,
        match=match,
        tenant_id="t1",
        contract_type=None,
        policy_type=None,
        settings=_base_settings(
            obligation_retrieval_adaptive_ladder=True,
            obligation_retrieval_exit_after_relevance_enabled=True,
            obligation_retrieval_parallel_queries=False,
            retrieval_relevance_gate_enabled=True,
        ),
    )
    assert len(calls) == 3
    assert bundle.retrieval_meta.get("exit_after_relevance_continued") is True
    assert bundle.retrieval_meta.get("ladder_early_exit") is False
    assert {h.parent_chunk.chunk_id for h in bundle.policy_hits} == {"good"}


def test_c3_coverage_helper_mentions():
    doc_id = str(uuid4())
    hit = _hit(doc_id, title="Incident Response Plan", text="notify within 24h")
    ob = ContractObligation(
        obligation_id="x-o0",
        section_id="2.3",
        text="Comply with Privacy Policy",
        explicit_policy_mentions=["privacy policy"],
        obligation_type="privacy",
    )
    plan = ObligationRoutingPlan(
        obligation_id="x-o0",
        explicit_policy_mentions=["privacy policy"],
        confidence=0.9,
    )
    unmatched = explicit_mentions_unmatched(obligation=ob, plan=plan, hits=[hit])
    assert unmatched
    cfg = _base_settings(obligation_retrieval_family_coverage_exit_enabled=True)
    assert (
        obligation_hits_coverage_ok(
            [hit],
            obligation=ob,
            plan=plan,
            section=None,
            settings=cfg,
        )
        is False
    )


@pytest.mark.asyncio
async def test_c3_flag_off_does_not_block_early_exit(monkeypatch):
    doc_id, ob, plan, match = _compare_match_plan()
    ob = ob.model_copy(
        update={
            "text": "Comply with Privacy Policy",
            "explicit_policy_mentions": ["privacy policy"],
            "obligation_type": "privacy",
        }
    )
    plan = plan.model_copy(update={"explicit_policy_mentions": ["privacy policy"]})
    calls: list[str] = []

    async def _mock_attempt(client, *, query, **kwargs):
        calls.append(query)
        return [
            _hit(doc_id, title="Incident Response", score=0.9, categories=["incident"])
        ], {"final_count": 1}

    monkeypatch.setattr(
        "review_agent.services.obligation_retrieval.retrieve_hybrid_attempt",
        _mock_attempt,
    )
    bundle = await retrieve_for_obligation(
        AsyncMock(),
        obligation=ob,
        plan=plan,
        match=match,
        tenant_id="t1",
        contract_type=None,
        policy_type=None,
        settings=_base_settings(
            obligation_retrieval_adaptive_ladder=True,
            obligation_retrieval_family_coverage_exit_enabled=False,
        ),
    )
    assert len(calls) == 1
    assert bundle.retrieval_meta.get("ladder_early_exit") is True
