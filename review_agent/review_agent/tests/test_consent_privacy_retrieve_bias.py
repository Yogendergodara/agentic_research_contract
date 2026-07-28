"""RW1 — consent Privacy/DPA retrieve bias (default OFF; no FG1 prefer)."""

from __future__ import annotations

from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest

from document_core.schemas.chunk import ChunkRole, DocumentKind, IndexedChunk, RetrievalHit
from review_agent.config import ReviewSettings
from review_agent.schemas.obligation import ContractObligation
from review_agent.schemas.routing_plan import CatalogMatchResult, ObligationRoutingPlan
from review_agent.services.catalog_prefer_hits import (
    consent_retrieve_bias_allowlisted,
    list_privacy_dpa_candidate_ids,
)
from review_agent.services.obligation_retrieval import retrieve_for_obligation


def test_consent_bias_allowlist_exact_only():
    assert consent_retrieve_bias_allowlisted("consent") is True
    assert consent_retrieve_bias_allowlisted("Consent") is True
    assert consent_retrieve_bias_allowlisted("fees") is False
    assert consent_retrieve_bias_allowlisted("limitation_of_liability") is False
    assert consent_retrieve_bias_allowlisted("general") is False
    assert consent_retrieve_bias_allowlisted("data_consent") is False
    assert ReviewSettings.model_fields["obligation_consent_privacy_retrieve_bias"].default is False


def test_consent_bias_allowlist_strict_text_gate_rw1b():
    """RW1b: general-typed customer-consent warranty (6-o0 shape) allowlisted; parks not."""
    consent_warranty = (
        "6.1. Disclosures and Rights. Customer must ensure it has made all "
        "disclosures and obtained all consents for Customer Data processing."
    )
    assert consent_retrieve_bias_allowlisted("general", consent_warranty) is True
    assert consent_retrieve_bias_allowlisted("", consent_warranty) is True
    # Missing duty / data / consent → no
    assert (
        consent_retrieve_bias_allowlisted(
            "general", "Customer must process personal data carefully."
        )
        is False
    )
    assert (
        consent_retrieve_bias_allowlisted(
            "general", "This clause mentions consent without customer duty."
        )
        is False
    )
    # Commercial park topics stay out even if wording overlaps
    taxes = (
        "10.2. Taxes. Taxes Generally. Fees exclusive of sales tax. "
        "Customer must pay consents related fees for personal data filing."
    )
    assert consent_retrieve_bias_allowlisted("general", taxes) is False
    indemnity = (
        "15. Indemnification by Atlassian. Customer must obtain consents "
        "for Customer Data before claiming indemnity."
    )
    assert consent_retrieve_bias_allowlisted("general", indemnity) is False


def test_list_privacy_dpa_candidate_ids_filters_fence():
    dpa = str(uuid4())
    product = str(uuid4())
    match = CatalogMatchResult(
        obligation_id="6-o0",
        candidate_doc_ids=[product, dpa],
        candidate_scores={dpa: 0.9, product: 0.8},
    )
    catalog = [
        {"document_id": dpa, "title": "Atlassian Data Processing Addendum", "policy_ref": "dpa"},
        {"document_id": product, "title": "Product-Specific Terms", "policy_ref": "pst"},
    ]
    assert list_privacy_dpa_candidate_ids(match, catalog) == [dpa]


def _hit(doc_id: str, *, score: float = 0.9) -> RetrievalHit:
    chunk = IndexedChunk(
        chunk_id="c1",
        document_id=UUID(doc_id),
        tenant_id="t1",
        kind=DocumentKind.POLICY,
        chunk_role=ChunkRole.PARENT,
        section_id="1",
        section_path="1",
        title="DPA",
        text="customer obtained all consents",
    )
    return RetrievalHit(parent_chunk=chunk, matched_child_ids=[], score=score)


@pytest.mark.asyncio
async def test_consent_bias_off_leaves_full_fence(monkeypatch):
    dpa = str(uuid4())
    product = str(uuid4())
    captured: list[list[UUID]] = []

    async def _mock_attempt(client, **kwargs):
        captured.append(list(kwargs.get("filter_doc_ids") or []))
        return [_hit(product)], {"final_count": 1}

    monkeypatch.setattr(
        "review_agent.services.obligation_retrieval.retrieve_hybrid_attempt",
        _mock_attempt,
    )
    ob = ContractObligation(
        obligation_id="6-o0",
        section_id="6",
        text="Customer must obtain consents for Customer Data.",
        obligation_type="consent",
    )
    plan = ObligationRoutingPlan(
        obligation_id="6-o0",
        search_queries=["customer consent"],
        confidence=0.9,
    )
    match = CatalogMatchResult(
        obligation_id="6-o0",
        candidate_doc_ids=[product, dpa],
        route_decision="compare",
    )
    bundle = await retrieve_for_obligation(
        AsyncMock(),
        obligation=ob,
        plan=plan,
        match=match,
        tenant_id="t1",
        contract_type=None,
        policy_type=None,
        settings=ReviewSettings(
            retrieval_relevance_gate_enabled=False,
            obligation_consent_privacy_retrieve_bias=False,
            obligation_retrieval_max_queries=2,
            obligation_retrieval_section_hit_reuse=False,
        ),
        policy_catalog=[
            {"document_id": dpa, "title": "Atlassian Data Processing Addendum"},
            {"document_id": product, "title": "Product-Specific Terms"},
        ],
    )
    assert set(str(x) for x in captured[0]) == {product, dpa}
    assert "consent_privacy_retrieve_bias_offered" not in (bundle.retrieval_meta or {})


@pytest.mark.asyncio
async def test_consent_bias_on_narrows_to_privacy_dpa(monkeypatch):
    dpa = str(uuid4())
    product = str(uuid4())
    captured_filters: list[list[UUID]] = []
    captured_queries: list[str] = []

    async def _mock_attempt(client, **kwargs):
        captured_filters.append(list(kwargs.get("filter_doc_ids") or []))
        captured_queries.append(str(kwargs.get("query") or ""))
        return [_hit(dpa)], {"final_count": 1}

    monkeypatch.setattr(
        "review_agent.services.obligation_retrieval.retrieve_hybrid_attempt",
        _mock_attempt,
    )
    ob = ContractObligation(
        obligation_id="6-o0",
        section_id="6",
        text="Customer must obtain consents for Customer Data.",
        obligation_type="consent",
    )
    plan = ObligationRoutingPlan(
        obligation_id="6-o0",
        search_queries=["customer consent"],
        confidence=0.9,
    )
    match = CatalogMatchResult(
        obligation_id="6-o0",
        candidate_doc_ids=[product, dpa],
        candidate_scores={dpa: 0.7, product: 0.5},
        route_decision="compare",
    )
    bundle = await retrieve_for_obligation(
        AsyncMock(),
        obligation=ob,
        plan=plan,
        match=match,
        tenant_id="t1",
        contract_type=None,
        policy_type=None,
        settings=ReviewSettings(
            retrieval_relevance_gate_enabled=False,
            obligation_consent_privacy_retrieve_bias=True,
            obligation_retrieval_max_queries=4,
            obligation_retrieval_section_hit_reuse=False,
            obligation_retrieval_adaptive_ladder=False,
        ),
        policy_catalog=[
            {"document_id": dpa, "title": "Atlassian Data Processing Addendum"},
            {"document_id": product, "title": "Product-Specific Terms"},
        ],
    )
    assert set(str(x) for x in captured_filters[0]) == {dpa}
    assert bundle.candidate_doc_ids == [dpa]
    assert bundle.retrieval_meta.get("consent_privacy_retrieve_bias_offered") is True
    assert bundle.retrieval_meta.get("consent_privacy_retrieve_bias_accepted") is True
    assert any("obtained all consents" in q for q in captured_queries)


@pytest.mark.asyncio
async def test_consent_bias_on_general_type_with_warranty_text(monkeypatch):
    """RW1b: 6-o0 typed general still narrows fence when warranty text matches."""
    dpa = str(uuid4())
    product = str(uuid4())
    captured_filters: list[list[UUID]] = []

    async def _mock_attempt(client, **kwargs):
        captured_filters.append(list(kwargs.get("filter_doc_ids") or []))
        return [_hit(dpa)], {"final_count": 1}

    monkeypatch.setattr(
        "review_agent.services.obligation_retrieval.retrieve_hybrid_attempt",
        _mock_attempt,
    )
    ob = ContractObligation(
        obligation_id="6-o0",
        section_id="6",
        text=(
            "6.1. Disclosures and Rights. Customer must ensure it has made all "
            "disclosures and obtained all consents for Customer Data."
        ),
        obligation_type="general",
    )
    plan = ObligationRoutingPlan(
        obligation_id="6-o0",
        search_queries=["customer obligations"],
        confidence=0.9,
    )
    match = CatalogMatchResult(
        obligation_id="6-o0",
        candidate_doc_ids=[product, dpa],
        candidate_scores={dpa: 0.7, product: 0.5},
        route_decision="compare",
    )
    bundle = await retrieve_for_obligation(
        AsyncMock(),
        obligation=ob,
        plan=plan,
        match=match,
        tenant_id="t1",
        contract_type=None,
        policy_type=None,
        settings=ReviewSettings(
            retrieval_relevance_gate_enabled=False,
            obligation_consent_privacy_retrieve_bias=True,
            obligation_retrieval_max_queries=4,
            obligation_retrieval_section_hit_reuse=False,
            obligation_retrieval_adaptive_ladder=False,
        ),
        policy_catalog=[
            {"document_id": dpa, "title": "Atlassian Data Processing Addendum"},
            {"document_id": product, "title": "Product-Specific Terms"},
        ],
    )
    assert set(str(x) for x in captured_filters[0]) == {dpa}
    assert bundle.retrieval_meta.get("consent_privacy_retrieve_bias_offered") is True
    assert bundle.retrieval_meta.get("consent_privacy_retrieve_bias_accepted") is True


@pytest.mark.asyncio
async def test_consent_bias_on_skips_non_consent_types(monkeypatch):
    fees_doc = str(uuid4())
    dpa = str(uuid4())
    captured: list[list[UUID]] = []

    async def _mock_attempt(client, **kwargs):
        captured.append(list(kwargs.get("filter_doc_ids") or []))
        return [_hit(fees_doc)], {"final_count": 1}

    monkeypatch.setattr(
        "review_agent.services.obligation_retrieval.retrieve_hybrid_attempt",
        _mock_attempt,
    )
    ob = ContractObligation(
        obligation_id="10.2-o0",
        section_id="10.2",
        text="Customer pays all applicable taxes.",
        obligation_type="fees",
    )
    plan = ObligationRoutingPlan(
        obligation_id="10.2-o0",
        search_queries=["taxes"],
        confidence=0.8,
    )
    match = CatalogMatchResult(
        obligation_id="10.2-o0",
        candidate_doc_ids=[fees_doc, dpa],
        route_decision="compare",
    )
    bundle = await retrieve_for_obligation(
        AsyncMock(),
        obligation=ob,
        plan=plan,
        match=match,
        tenant_id="t1",
        contract_type=None,
        policy_type=None,
        settings=ReviewSettings(
            retrieval_relevance_gate_enabled=False,
            obligation_consent_privacy_retrieve_bias=True,
            obligation_retrieval_max_queries=2,
            obligation_retrieval_section_hit_reuse=False,
        ),
        policy_catalog=[
            {"document_id": dpa, "title": "Atlassian Data Processing Addendum"},
            {"document_id": fees_doc, "title": "Product-Specific Terms"},
        ],
    )
    assert set(str(x) for x in captured[0]) == {fees_doc, dpa}
    assert "consent_privacy_retrieve_bias_offered" not in (bundle.retrieval_meta or {})
