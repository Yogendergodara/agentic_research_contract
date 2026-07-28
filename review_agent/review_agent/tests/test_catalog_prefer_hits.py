"""FG1 — prefer top DPA/Privacy catalog hits (production-safe, default OFF)."""

from uuid import uuid4

from document_core.schemas.chunk import ChunkRole, DocumentKind, IndexedChunk, RetrievalHit

from review_agent.schemas.routing_plan import CatalogMatchResult
from review_agent.services.catalog_prefer_hits import (
    dimension_in_prefer_allowlist,
    is_privacy_or_dpa_policy,
    prefer_catalog_privacy_hits,
)


def _hit(doc_id: str, *, text: str = "body", score: float = 0.9) -> RetrievalHit:
    chunk = IndexedChunk(
        chunk_id=f"c-{doc_id[:8]}",
        document_id=doc_id,
        tenant_id="t1",
        kind=DocumentKind.POLICY,
        chunk_role=ChunkRole.PARENT,
        section_id="s1",
        section_path="s1",
        title="Policy",
        text=text,
    )
    return RetrievalHit(parent_chunk=chunk, matched_child_ids=[], score=score)


def test_allowlist_excludes_bare_data_retention():
    assert dimension_in_prefer_allowlist(obligation_type="data_processing")
    assert dimension_in_prefer_allowlist(obligation_type="subprocessor")
    assert not dimension_in_prefer_allowlist(obligation_type="data_retention")
    assert not dimension_in_prefer_allowlist(obligation_type="data_subject_rights")
    assert not dimension_in_prefer_allowlist(obligation_type="payment")


def test_privacy_detector_title_and_ref():
    assert is_privacy_or_dpa_policy(title="Atlassian Data Processing Addendum")
    assert is_privacy_or_dpa_policy(policy_ref="atlassian-data-processing-addendum")
    assert is_privacy_or_dpa_policy(title="Privacy Policy")
    assert not is_privacy_or_dpa_policy(title="Atlassian Third-Party Code Policy")


def test_flag_off_unchanged():
    dpa = str(uuid4())
    wrong = str(uuid4())
    hits = [_hit(wrong), _hit(dpa)]
    match = CatalogMatchResult(
        obligation_id="o1",
        candidate_doc_ids=[dpa, wrong],
        candidate_scores={dpa: 0.62, wrong: 0.1},
    )
    indexed = [
        {"document_id": dpa, "title": "Data Processing Addendum", "policy_ref": "dpa"},
        {"document_id": wrong, "title": "Third-Party Code Policy", "policy_ref": "tpc"},
    ]
    result = prefer_catalog_privacy_hits(
        hits,
        match=match,
        obligation_type="data_processing",
        indexed_policies=indexed,
        enabled=False,
    )
    assert result.outcome == "unchanged"
    assert len(result.hits) == 2


def test_prefer_filters_to_dpa_only():
    dpa = str(uuid4())
    wrong = str(uuid4())
    hits = [_hit(wrong, text="third party", score=0.99), _hit(dpa, text="dpa text", score=0.8)]
    match = CatalogMatchResult(
        obligation_id="o1",
        candidate_doc_ids=[dpa, wrong],
        candidate_scores={dpa: 0.62, wrong: 0.1},
    )
    indexed = [
        {"document_id": dpa, "title": "Data Processing Addendum", "policy_ref": "data-processing"},
        {"document_id": wrong, "title": "Third-Party Code Policy", "policy_ref": "third-party"},
    ]
    result = prefer_catalog_privacy_hits(
        hits,
        match=match,
        obligation_type="data_processing",
        indexed_policies=indexed,
        enabled=True,
    )
    assert result.outcome == "preferred"
    assert result.preferred_doc_id == dpa
    assert len(result.hits) == 1
    assert str(result.hits[0].parent_chunk.document_id) == dpa


def test_empty_preferred_hits_ipc_no_wrong_fallback():
    dpa = str(uuid4())
    wrong = str(uuid4())
    hits = [_hit(wrong, text="wrong only")]
    match = CatalogMatchResult(
        obligation_id="o1",
        candidate_doc_ids=[dpa, wrong],
        candidate_scores={dpa: 0.62, wrong: 0.1},
    )
    indexed = [
        {"document_id": dpa, "title": "Data Processing Addendum", "policy_ref": "dpa"},
        {"document_id": wrong, "title": "Third-Party Code Policy", "policy_ref": "tpc"},
    ]
    result = prefer_catalog_privacy_hits(
        hits,
        match=match,
        obligation_type="subprocessor",
        indexed_policies=indexed,
        enabled=True,
    )
    assert result.outcome == "empty_ipc"
    assert result.hits == []
    assert result.preferred_doc_id == dpa


def test_no_dpa_candidate_unchanged():
    wrong = str(uuid4())
    hits = [_hit(wrong)]
    match = CatalogMatchResult(
        obligation_id="o1",
        candidate_doc_ids=[wrong],
        candidate_scores={wrong: 0.4},
    )
    indexed = [
        {"document_id": wrong, "title": "Product-Specific Terms", "policy_ref": "pst"},
    ]
    result = prefer_catalog_privacy_hits(
        hits,
        match=match,
        obligation_type="data_processing",
        indexed_policies=indexed,
        enabled=True,
    )
    assert result.outcome == "unchanged"
    assert len(result.hits) == 1


def test_payment_dim_unchanged_even_with_dpa():
    dpa = str(uuid4())
    hits = [_hit(dpa)]
    match = CatalogMatchResult(
        obligation_id="o1",
        candidate_doc_ids=[dpa],
        candidate_scores={dpa: 0.9},
    )
    indexed = [
        {"document_id": dpa, "title": "Data Processing Addendum", "policy_ref": "dpa"},
    ]
    result = prefer_catalog_privacy_hits(
        hits,
        match=match,
        obligation_type="payment",
        indexed_policies=indexed,
        enabled=True,
    )
    assert result.outcome == "unchanged"
