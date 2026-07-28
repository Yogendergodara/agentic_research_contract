"""FG2 — scoped privacy re-retrieve (default OFF)."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from document_core.schemas.chunk import ChunkRole, DocumentKind, IndexedChunk, RetrievalHit

from review_agent.config import ReviewSettings
from review_agent.schemas.obligation import ContractObligation
from review_agent.schemas.obligation_retrieval import ObligationRetrievalBundle
from review_agent.schemas.routing_plan import CatalogMatchResult, ObligationRoutingPlan
from review_agent.services.catalog_prefer_rerestrieve import (
    maybe_rerestrieve_preferred_privacy,
)


def _hit(doc_id: str, *, score: float = 0.9) -> RetrievalHit:
    chunk = IndexedChunk(
        chunk_id=f"c-{doc_id[:8]}",
        document_id=doc_id,
        tenant_id="t1",
        kind=DocumentKind.POLICY,
        chunk_role=ChunkRole.PARENT,
        section_id="s1",
        section_path="s1",
        title="Policy",
        text="body",
    )
    return RetrievalHit(parent_chunk=chunk, matched_child_ids=[], score=score)


@pytest.mark.asyncio
async def test_rerestrieve_flag_off_noop():
    dpa = str(uuid4())
    wrong = str(uuid4())
    match = CatalogMatchResult(
        obligation_id="7-o2",
        candidate_doc_ids=[dpa, wrong],
        candidate_scores={dpa: 0.6, wrong: 0.8},
    )
    bundle = ObligationRetrievalBundle(
        obligation_id="7-o2",
        section_id="7",
        policy_hits=[_hit(wrong)],
    )
    settings = ReviewSettings(compare_prefer_privacy_rerestrieve=False)
    out, meta = await maybe_rerestrieve_preferred_privacy(
        AsyncMock(),
        obligation=ContractObligation(
            obligation_id="7-o2",
            section_id="7",
            text="data processing",
            obligation_type="data_processing",
        ),
        plan=ObligationRoutingPlan(obligation_id="7-o2", concepts=["data_processing"]),
        match=match,
        bundle=bundle,
        tenant_id="t1",
        contract_type="saas",
        policy_type=None,
        settings=settings,
        policy_catalog=[
            {"document_id": dpa, "title": "Data Processing Addendum", "policy_ref": "dpa"},
            {"document_id": wrong, "title": "Third-Party Code Policy", "policy_ref": "tpc"},
        ],
    )
    assert meta["outcome"] == "skipped"
    assert len(out.policy_hits) == 1
    assert str(out.policy_hits[0].parent_chunk.document_id) == wrong


@pytest.mark.asyncio
async def test_rerestrieve_filters_when_preferred_already_present():
    dpa = str(uuid4())
    wrong = str(uuid4())
    match = CatalogMatchResult(
        obligation_id="7-o2",
        candidate_doc_ids=[dpa, wrong],
        candidate_scores={dpa: 0.7, wrong: 0.9},
    )
    bundle = ObligationRetrievalBundle(
        obligation_id="7-o2",
        section_id="7",
        policy_hits=[_hit(wrong, score=0.99), _hit(dpa, score=0.5)],
    )
    settings = ReviewSettings(compare_prefer_privacy_rerestrieve=True)
    out, meta = await maybe_rerestrieve_preferred_privacy(
        AsyncMock(),
        obligation=ContractObligation(
            obligation_id="7-o2",
            section_id="7",
            text="process customer data",
            obligation_type="data_processing",
        ),
        plan=ObligationRoutingPlan(obligation_id="7-o2", concepts=["data_processing"]),
        match=match,
        bundle=bundle,
        tenant_id="t1",
        contract_type="saas",
        policy_type=None,
        settings=settings,
        policy_catalog=[
            {"document_id": dpa, "title": "Data Processing Addendum", "policy_ref": "dpa"},
            {"document_id": wrong, "title": "Third-Party Code Policy", "policy_ref": "tpc"},
        ],
    )
    assert meta["outcome"] == "filtered_to_preferred"
    assert len(out.policy_hits) == 1
    assert str(out.policy_hits[0].parent_chunk.document_id) == dpa


@pytest.mark.asyncio
async def test_rerestrieve_scoped_call_replaces_wrong_hits():
    dpa = str(uuid4())
    wrong = str(uuid4())
    match = CatalogMatchResult(
        obligation_id="7-o1",
        candidate_doc_ids=[dpa, wrong],
        candidate_scores={dpa: 0.75, wrong: 0.79},
    )
    bundle = ObligationRetrievalBundle(
        obligation_id="7-o1",
        section_id="7",
        policy_hits=[_hit(wrong)],
    )
    settings = ReviewSettings(compare_prefer_privacy_rerestrieve=True)
    scoped = ObligationRetrievalBundle(
        obligation_id="7-o1",
        section_id="7",
        policy_hits=[_hit(dpa, score=0.88)],
    )
    with patch(
        "review_agent.services.catalog_prefer_rerestrieve.retrieve_for_obligation",
        new_callable=AsyncMock,
        return_value=scoped,
    ) as mocked:
        out, meta = await maybe_rerestrieve_preferred_privacy(
            AsyncMock(),
            obligation=ContractObligation(
                obligation_id="7-o1",
                section_id="7",
                text="subprocessors",
                obligation_type="subprocessor",
            ),
            plan=ObligationRoutingPlan(obligation_id="7-o1", concepts=["subprocessor"]),
            match=match,
            bundle=bundle,
            tenant_id="t1",
            contract_type="saas",
            policy_type=None,
            settings=settings,
            policy_catalog=[
                {"document_id": dpa, "title": "Data Processing Addendum", "policy_ref": "dpa"},
                {"document_id": wrong, "title": "Third-Party Code Policy", "policy_ref": "tpc"},
            ],
        )
    assert meta["outcome"] == "rerestrieved"
    assert mocked.await_count == 1
    call_kwargs = mocked.await_args.kwargs
    assert call_kwargs["match"].candidate_doc_ids == [dpa]
    assert call_kwargs["expand_mode"] is True
    assert len(out.policy_hits) == 1
    assert str(out.policy_hits[0].parent_chunk.document_id) == dpa


@pytest.mark.asyncio
async def test_rerestrieve_empty_does_not_fallback_to_wrong_doc():
    dpa = str(uuid4())
    wrong = str(uuid4())
    match = CatalogMatchResult(
        obligation_id="7-o2",
        candidate_doc_ids=[dpa, wrong],
        candidate_scores={dpa: 0.6, wrong: 0.8},
    )
    bundle = ObligationRetrievalBundle(
        obligation_id="7-o2",
        section_id="7",
        policy_hits=[_hit(wrong)],
    )
    settings = ReviewSettings(compare_prefer_privacy_rerestrieve=True)
    empty = ObligationRetrievalBundle(
        obligation_id="7-o2",
        section_id="7",
        policy_hits=[],
    )
    with patch(
        "review_agent.services.catalog_prefer_rerestrieve.retrieve_for_obligation",
        new_callable=AsyncMock,
        return_value=empty,
    ):
        out, meta = await maybe_rerestrieve_preferred_privacy(
            AsyncMock(),
            obligation=ContractObligation(
                obligation_id="7-o2",
                section_id="7",
                text="data processing",
                obligation_type="data_processing",
            ),
            plan=ObligationRoutingPlan(obligation_id="7-o2", concepts=["data_processing"]),
            match=match,
            bundle=bundle,
            tenant_id="t1",
            contract_type="saas",
            policy_type=None,
            settings=settings,
            policy_catalog=[
                {"document_id": dpa, "title": "Data Processing Addendum", "policy_ref": "dpa"},
                {"document_id": wrong, "title": "Third-Party Code Policy", "policy_ref": "tpc"},
            ],
        )
    assert meta["outcome"] == "empty_after_rerestrieve"
    assert out.policy_hits == []


@pytest.mark.asyncio
async def test_rerestrieve_skips_data_subject_rights():
    dpa = str(uuid4())
    match = CatalogMatchResult(
        obligation_id="6-o2",
        candidate_doc_ids=[dpa],
        candidate_scores={dpa: 0.7},
    )
    bundle = ObligationRetrievalBundle(
        obligation_id="6-o2",
        section_id="6",
        policy_hits=[_hit(str(uuid4()))],
    )
    settings = ReviewSettings(compare_prefer_privacy_rerestrieve=True)
    out, meta = await maybe_rerestrieve_preferred_privacy(
        AsyncMock(),
        obligation=ContractObligation(
            obligation_id="6-o2",
            section_id="6",
            text="PHI",
            obligation_type="data_subject_rights",
        ),
        plan=ObligationRoutingPlan(obligation_id="6-o2", concepts=["data_subject_rights"]),
        match=match,
        bundle=bundle,
        tenant_id="t1",
        contract_type="saas",
        policy_type=None,
        settings=settings,
        policy_catalog=[
            {"document_id": dpa, "title": "Data Processing Addendum", "policy_ref": "dpa"},
        ],
    )
    assert meta["outcome"] == "skipped"
    assert meta.get("skip_reason") == "dim_not_allowlisted"
    assert len(out.policy_hits) == 1
