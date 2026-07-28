"""Phase B production-safe unit tests (flags default OFF)."""

from __future__ import annotations

from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from document_core.schemas.chunk import ChunkRole, DocumentKind, IndexedChunk, RetrievalHit

from review_agent.config import (
    ReviewSettings,
    build_runtime_settings_snapshot,
    resolve_retrieval_profile_label,
)
from review_agent.schemas.section_classify import SectionCategoryResult
from review_agent.services.multi_retrieval import (
    _query_for_attempt,
    _resolve_fusion_weight,
    multi_retrieve_for_section,
)
from review_agent.services.section_query_builder import (
    PhaseBEvalArmUnsafe,
    assert_phase_b_eval_arm_safe,
    build_compact_concept_query,
    resolve_section_family,
)


def _section(
    *,
    title: str = "Payment Terms",
    text: str = "Customer shall pay fees within thirty (30) days. Privacy Policy may apply.",
    categories: list[str] | None = None,
) -> tuple[IndexedChunk, SectionCategoryResult]:
    section = IndexedChunk(
        chunk_id="s1",
        document_id=uuid4(),
        tenant_id="demo",
        kind=DocumentKind.CONTRACT,
        chunk_role=ChunkRole.PARENT,
        section_id="4.1",
        section_path="4.1",
        title=title,
        text=text,
    )
    classification = SectionCategoryResult(
        section_id=section.section_id,
        categories=categories or ["payment"],
        query_terms=["payment terms"],
    )
    return section, classification


def test_phase_b_flags_default_off():
    """Code defaults (not env) must keep Phase B / SR-01 precision flags safe."""
    assert ReviewSettings.model_fields["retrieval_compact_concept_query_enabled"].default is False
    assert ReviewSettings.model_fields["retrieval_meaning_first_keeps_category_filter"].default is False
    assert ReviewSettings.model_fields["retrieval_dynamic_fusion_enabled"].default is False
    assert ReviewSettings.model_fields["retrieval_meaning_first_enabled"].default is False
    assert ReviewSettings.model_fields["retrieval_category_hard_filter"].default is True
    assert ReviewSettings.model_fields["retrieval_skip_fts_when_dense_meta_ok"].default is False
    assert ReviewSettings.model_fields["retrieval_skip_fts_tenant_allowlist"].default == ""
    assert ReviewSettings.model_fields["retrieval_fts_compact_query_enabled"].default is False
    assert ReviewSettings.model_fields["retrieval_fts_compact_query_max_terms"].default == 12


def test_b0_snapshot_includes_phase_b_knobs(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("SR01_RETRIEVAL_BOOTSTRAP_APPLIED", raising=False)
    monkeypatch.delenv("SR01_RETRIEVAL_OPT_OUT", raising=False)
    core = MagicMock()
    core.reranker_enabled = False
    core.reranker_backend = "cross_encoder"
    core.reranker_fusion_retrieval_weight = 0.10
    review = ReviewSettings(
        retrieval_meaning_first_enabled=False,
        retrieval_category_hard_filter=True,
    )
    snap = build_runtime_settings_snapshot(review, core=core)
    assert "retrieval_scope_fallback_on_category_miss" in snap
    assert "retrieval_compact_concept_query_enabled" in snap
    assert snap["retrieval_compact_concept_query_enabled"] is False
    assert snap["retrieval_dynamic_fusion_enabled"] is False
    assert snap["reranker_fusion_retrieval_weight"] == 0.10
    assert snap["retrieval_profile_label"] == "code_default"


def test_b0_profile_label_sr01_smoke(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SR01_RETRIEVAL_BOOTSTRAP_APPLIED", "true")
    monkeypatch.delenv("SR01_RETRIEVAL_OPT_OUT", raising=False)
    assert resolve_retrieval_profile_label(ReviewSettings()) == "sr01_smoke"


def test_b1_compact_caps_and_excludes_privacy_nouns_for_payment():
    section, classification = _section(
        text=(
            "Customer shall pay all fees. This clause mentions privacy and personal data "
            "only as noise; payment liability and indemnity apply."
        )
    )
    cfg = ReviewSettings(
        retrieval_compact_concept_query_enabled=True,
        retrieval_compact_concept_query_max_chars=300,
    )
    query, meta = build_compact_concept_query(section, classification, cfg)
    assert len(query) <= 300
    assert meta["query_builder"] == "compact_v1"
    assert meta["compact_family"] == "commercial"
    assert "privacy" not in query.casefold()
    assert "personal data" not in query.casefold()
    assert "payment" in query.casefold() or "Payment Terms" in query


def test_b1_compact_named_policy_keys_included():
    section, classification = _section(
        text="Supplier must follow the Privacy Policy and Security Practices Policy."
    )
    # Force privacy family so privacy nouns are allowed; named keys still appended.
    classification = SectionCategoryResult(
        section_id=section.section_id,
        categories=["privacy"],
        query_terms=["privacy"],
    )
    cfg = ReviewSettings(retrieval_compact_concept_query_enabled=True)
    query, meta = build_compact_concept_query(section, classification, cfg)
    assert "named_policy" in meta["compact_parts_used"]
    assert "privacy" in query.casefold()


def test_b1_compact_empty_falls_back_title():
    section, classification = _section(title="Audit Rights", text="", categories=["general"])
    classification = SectionCategoryResult(
        section_id=section.section_id,
        categories=["general"],
        query_terms=[],
    )
    cfg = ReviewSettings(retrieval_compact_concept_query_enabled=True)
    query, meta = build_compact_concept_query(section, classification, cfg)
    assert query
    assert "Audit" in query or meta["compact_parts_used"]


def test_b1_harness_rejects_compact_plus_mf_without_b1b():
    cfg = ReviewSettings(
        retrieval_compact_concept_query_enabled=True,
        retrieval_meaning_first_enabled=True,
        retrieval_meaning_first_keeps_category_filter=False,
    )
    with pytest.raises(PhaseBEvalArmUnsafe):
        assert_phase_b_eval_arm_safe(cfg)


def test_b1_harness_allows_compact_with_b1b_keeps_filter():
    cfg = ReviewSettings(
        retrieval_compact_concept_query_enabled=True,
        retrieval_meaning_first_enabled=True,
        retrieval_meaning_first_keeps_category_filter=True,
    )
    assert_phase_b_eval_arm_safe(cfg)


def test_b1_query_for_attempt_uses_compact_when_flagged():
    section, classification = _section()
    cfg = ReviewSettings(
        retrieval_compact_concept_query_enabled=True,
        retrieval_meaning_first_enabled=False,
    )
    query, _, wants_filter, meta = _query_for_attempt(
        classification, section, 0, settings=cfg
    )
    assert meta["query_builder"] == "compact_v1"
    assert wants_filter is True
    assert len(query) <= 300
    assert query != "payment terms" or "Payment Terms" in query


def test_resolve_section_family_payment_is_commercial():
    assert resolve_section_family(["payment"], "Fees") == "commercial"


def test_b3_fusion_default_when_flag_off():
    core = MagicMock()
    core.reranker_fusion_retrieval_weight = 0.10
    cfg = ReviewSettings(retrieval_dynamic_fusion_enabled=False)
    weight, cond = _resolve_fusion_weight(
        cfg,
        core,
        query="Payment Terms | payment",
        section_title="Payment Terms",
        named_policy_doc_ids=["doc-1"],
        query_builder="compact_v1",
    )
    assert weight == 0.10
    assert cond == "default"


def test_b3_fusion_named_policy_when_flag_on():
    core = MagicMock()
    core.reranker_fusion_retrieval_weight = 0.10
    cfg = ReviewSettings(
        retrieval_dynamic_fusion_enabled=True,
        retrieval_fusion_named_policy_weight=0.20,
    )
    weight, cond = _resolve_fusion_weight(
        cfg,
        core,
        query="x",
        section_title="Payment Terms",
        named_policy_doc_ids=["doc-1"],
        query_builder="compact_v1",
    )
    assert weight == 0.20
    assert cond == "named_policy"


def test_b3_fusion_title_heavy_when_flag_on():
    core = MagicMock()
    core.reranker_fusion_retrieval_weight = 0.10
    cfg = ReviewSettings(
        retrieval_dynamic_fusion_enabled=True,
        retrieval_fusion_title_heavy_weight=0.15,
    )
    weight, cond = _resolve_fusion_weight(
        cfg,
        core,
        query="Payment Terms | payment",
        section_title="Payment Terms",
        named_policy_doc_ids=[],
        query_builder="compact_v1",
    )
    assert weight == 0.15
    assert cond == "title_heavy"


@pytest.mark.asyncio
async def test_unsafe_compact_mf_disables_compact_at_runtime():
    """Compact+MF without B1b must not crash; compact is disabled for the call."""
    section, classification = _section()
    hit = RetrievalHit(
        parent_chunk=IndexedChunk(
            chunk_id="p1",
            document_id=uuid4(),
            tenant_id="demo",
            kind=DocumentKind.POLICY,
            chunk_role=ChunkRole.PARENT,
            section_id="1",
            section_path="1",
            title="Payment Policy",
            text="fees payment",
            metadata={"categories": ["payment"]},
        ),
        score=0.9,
    )

    class FakeClient:
        async def list_policy_ids_by_categories(self, *_a, **_k):
            return [uuid4()]

        async def search_policy_recall(self, req):
            # Compact disabled → meaning-first body query still used.
            assert "Payment Terms" in req.query or "shall pay" in req.query.lower()
            return [hit]

        async def search_policy_fts(self, _req):
            return []

        async def search_policy_by_categories(self, _req, *, categories):
            return []

    settings = ReviewSettings(
        retrieval_max_attempts=1,
        retrieval_compact_concept_query_enabled=True,
        retrieval_meaning_first_enabled=True,
        retrieval_meaning_first_keeps_category_filter=False,
        retrieval_relevance_gate_enabled=False,
        retrieval_skip_hard_filter_for_general=False,
    )
    bundle = await multi_retrieve_for_section(
        FakeClient(),
        tenant_id="demo",
        section=section,
        contract_type="msa",
        policy_type=None,
        settings=settings,
        classification=classification,
    )
    assert bundle.retrieval_meta.get("compact_concept_query_enabled") is False
    assert len(bundle.policy_hits) == 1


@pytest.mark.asyncio
async def test_b1b_keeps_category_filter_when_meaning_first_on():
    section, classification = _section()
    category_calls: list[list[str]] = []
    hit = RetrievalHit(
        parent_chunk=IndexedChunk(
            chunk_id="p1",
            document_id=uuid4(),
            tenant_id="demo",
            kind=DocumentKind.POLICY,
            chunk_role=ChunkRole.PARENT,
            section_id="1",
            section_path="1",
            title="Payment Policy",
            text="fees payment",
            metadata={"categories": ["payment"]},
        ),
        score=0.9,
    )

    class FakeClient:
        async def list_policy_ids_by_categories(self, _tenant, categories, **_kwargs):
            category_calls.append(list(categories))
            return [uuid4()]

        async def search_policy_recall(self, _req):
            return [hit]

        async def search_policy_fts(self, _req):
            return []

        async def search_policy_by_categories(self, _req, *, categories):
            return []

    settings = ReviewSettings(
        retrieval_max_attempts=1,
        retrieval_meaning_first_enabled=True,
        retrieval_meaning_first_keeps_category_filter=True,
        retrieval_category_hard_filter=True,
        retrieval_skip_hard_filter_for_general=False,
        retrieval_relevance_gate_enabled=False,
    )
    bundle = await multi_retrieve_for_section(
        FakeClient(),
        tenant_id="demo",
        section=section,
        contract_type="msa",
        policy_type=None,
        settings=settings,
        classification=classification,
    )
    assert category_calls  # filter kept → category list called
    assert bundle.retrieval_meta["attempts"][0]["category_hard_filter"] is True


@pytest.mark.asyncio
async def test_b1b_default_still_kills_filter_when_meaning_first_on():
    section, classification = _section()
    category_calls: list[list[str]] = []
    hit = RetrievalHit(
        parent_chunk=IndexedChunk(
            chunk_id="p1",
            document_id=uuid4(),
            tenant_id="demo",
            kind=DocumentKind.POLICY,
            chunk_role=ChunkRole.PARENT,
            section_id="1",
            section_path="1",
            title="Payment Policy",
            text="fees payment",
            metadata={"categories": ["payment"]},
        ),
        score=0.9,
    )

    class FakeClient:
        async def list_policy_ids_by_categories(self, _tenant, categories, **_kwargs):
            category_calls.append(list(categories))
            return [uuid4()]

        async def search_policy_recall(self, _req):
            return [hit]

        async def search_policy_fts(self, _req):
            return []

        async def search_policy_by_categories(self, _req, *, categories):
            return []

    settings = ReviewSettings(
        retrieval_max_attempts=1,
        retrieval_meaning_first_enabled=True,
        retrieval_meaning_first_keeps_category_filter=False,
        retrieval_category_hard_filter=True,
        retrieval_skip_hard_filter_for_general=False,
        retrieval_relevance_gate_enabled=False,
    )
    bundle = await multi_retrieve_for_section(
        FakeClient(),
        tenant_id="demo",
        section=section,
        contract_type="msa",
        policy_type=None,
        settings=settings,
        classification=classification,
    )
    assert category_calls == []
    assert bundle.retrieval_meta["attempts"][0]["category_hard_filter"] is False


@pytest.mark.asyncio
async def test_b4_rejected_incompatible_family_counter():
    section, classification = _section(
        title="Payment Terms",
        categories=["payment"],
    )
    privacy_hit = RetrievalHit(
        parent_chunk=IndexedChunk(
            chunk_id="priv1",
            document_id=uuid4(),
            tenant_id="demo",
            kind=DocumentKind.POLICY,
            chunk_role=ChunkRole.PARENT,
            section_id="1",
            section_path="1",
            title="Privacy Policy",
            text="personal data",
            metadata={"categories": ["privacy", "data_subject_rights"]},
        ),
        score=0.95,
    )

    class FakeClient:
        async def list_policy_ids_by_categories(self, *_args, **_kwargs):
            return [uuid4()]

        async def search_policy_recall(self, _req):
            return [privacy_hit]

        async def search_policy_fts(self, _req):
            return []

        async def search_policy_by_categories(self, _req, *, categories):
            return []

    settings = ReviewSettings(
        retrieval_max_attempts=1,
        retrieval_relevance_gate_enabled=True,
        retrieval_coverage_filter_aligned=True,
        retrieval_relevance_keep_best_fallback=False,
    )
    bundle = await multi_retrieve_for_section(
        FakeClient(),
        tenant_id="demo",
        section=section,
        contract_type="msa",
        policy_type=None,
        settings=settings,
        classification=classification,
    )
    assert bundle.retrieval_meta.get("rejected_incompatible_family", 0) >= 1
    # Empty relevant does not clear hits in current gate (pre-existing); counter is the B4 contract.
