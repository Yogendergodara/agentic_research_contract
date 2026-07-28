"""Tests for SQ-LLM section retrieval queries from obligation extract."""

from __future__ import annotations

from uuid import uuid4

from document_core.schemas.chunk import ChunkRole, DocumentKind, IndexedChunk
from review_agent.config import ReviewSettings
from review_agent.schemas.section_classify import SectionCategoryResult
from review_agent.services.multi_retrieval import _query_for_attempt
from review_agent.services.section_retrieval_llm_queries import (
    sanitize_section_retrieval_queries,
)


def test_sanitize_accepts_good_policy_phrase():
    accepted, rejected = sanitize_section_retrieval_queries(
        ["data retention period for customer personal information"],
        section_title="Data Retention",
    )
    assert accepted == ["data retention period for customer personal information"]
    assert rejected == 0


def test_sanitize_rejects_short_generic_and_uuid_and_title():
    accepted, rejected = sanitize_section_retrieval_queries(
        [
            "hi",
            "security",
            "11111111-1111-1111-1111-111111111111",
            "Data Retention",
            "acceptable use policy customer prohibitions",
        ],
        section_title="Data Retention",
        min_tokens=3,
    )
    assert accepted == ["acceptable use policy customer prohibitions"]
    assert rejected >= 3


def test_query_attempt_flag_off_ignores_llm_queries():
    section = IndexedChunk(
        chunk_id="c1",
        document_id=uuid4(),
        tenant_id="t1",
        kind=DocumentKind.CONTRACT,
        chunk_role=ChunkRole.PARENT,
        section_id="5",
        section_path="5",
        title="Confidentiality",
        text="Customer shall keep confidential information secret.",
    )
    classification = SectionCategoryResult(
        section_id="5",
        categories=["confidentiality"],
        query_terms=["confidentiality"],
        substantive=True,
    )
    query, _, _, meta = _query_for_attempt(
        classification,
        section,
        0,
        settings=ReviewSettings(
            section_retrieval_llm_queries_from_extract=False,
            retrieval_meaning_first_enabled=True,
            retrieval_compact_concept_query_enabled=False,
        ),
        llm_retrieval_queries=["privacy policy personal data confidentiality duties"],
    )
    assert meta.get("section_retrieval_query_source") == "meaning_first"
    assert "privacy policy" not in query.lower() or query.startswith("Confidentiality")


def test_query_attempt_flag_on_prefers_llm_query():
    section = IndexedChunk(
        chunk_id="c1",
        document_id=uuid4(),
        tenant_id="t1",
        kind=DocumentKind.CONTRACT,
        chunk_role=ChunkRole.PARENT,
        section_id="5",
        section_path="5",
        title="Confidentiality",
        text="Customer shall keep confidential information secret.",
    )
    classification = SectionCategoryResult(
        section_id="5",
        categories=["confidentiality"],
        query_terms=["confidentiality"],
        substantive=True,
    )
    llm_q = "confidentiality obligations for customer data in privacy policy"
    query, _, _, meta = _query_for_attempt(
        classification,
        section,
        0,
        settings=ReviewSettings(
            section_retrieval_llm_queries_from_extract=True,
            retrieval_meaning_first_enabled=True,
            retrieval_compact_concept_query_enabled=False,
        ),
        llm_retrieval_queries=[llm_q],
    )
    assert query == llm_q
    assert meta.get("section_retrieval_query_source") == "extract_llm"
    assert meta.get("query_builder") == "extract_llm"


def test_query_attempt_flag_on_falls_back_when_no_queries():
    section = IndexedChunk(
        chunk_id="c1",
        document_id=uuid4(),
        tenant_id="t1",
        kind=DocumentKind.CONTRACT,
        chunk_role=ChunkRole.PARENT,
        section_id="5",
        section_path="5",
        title="Confidentiality",
        text="Customer shall keep confidential information secret for five years.",
    )
    classification = SectionCategoryResult(
        section_id="5",
        categories=["confidentiality"],
        query_terms=["confidentiality"],
        substantive=True,
    )
    query, _, _, meta = _query_for_attempt(
        classification,
        section,
        0,
        settings=ReviewSettings(
            section_retrieval_llm_queries_from_extract=True,
            retrieval_meaning_first_enabled=True,
            retrieval_compact_concept_query_enabled=False,
        ),
        llm_retrieval_queries=None,
    )
    assert meta.get("section_retrieval_query_source") == "meaning_first"
    assert "Confidentiality" in query or "confidential" in query.lower()
