"""Phase SC — section compare coverage recovery tests."""

from __future__ import annotations

from uuid import uuid4

import pytest
from document_core.schemas.chunk import ChunkRole, DocumentKind, IndexedChunk, RetrievalHit
from document_core.schemas.compliance import ComplianceFinding, ComplianceStatus, Severity
from review_agent.config import ReviewSettings
from review_agent.graph.section_compare_nodes import _ipc_fallback_section_ids_for_cutover
from review_agent.schemas.evidence_sufficiency import EvidenceSufficiencyResult
from review_agent.schemas.section_compare import SectionCompareItem
from review_agent.services.compare_failed_recovery import (
    apply_deferred_compare_failed_retry,
    is_deferred_retry_candidate,
)
from review_agent.services.unclear_recompare import eligible_for_unclear_recompare


def _section(section_id: str) -> IndexedChunk:
    return IndexedChunk(
        chunk_id=f"c-{section_id}",
        document_id=uuid4(),
        tenant_id="demo",
        kind=DocumentKind.CONTRACT,
        chunk_role=ChunkRole.PARENT,
        section_id=section_id,
        section_path=section_id,
        title=f"Section {section_id}",
        text="Contract text " * 10,
    )


def _hit() -> RetrievalHit:
    return RetrievalHit(
        parent_chunk=IndexedChunk(
            chunk_id="p1",
            document_id=uuid4(),
            tenant_id="demo",
            kind=DocumentKind.POLICY,
            chunk_role=ChunkRole.PARENT,
            section_id="p1",
            section_path="p1",
            title="Policy",
            text="Policy text",
        ),
        score=0.9,
    )


def test_compare_failed_eligible_without_policy_quote():
    finding = ComplianceFinding(
        finding_id="f1",
        dimension_id="15:general",
        dimension_label="Indemnification",
        status=ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT,
        severity=Severity.INFO,
        contract_section_id="15",
        rationale="Section compare failed: 429 rate limit exceeded",
        metadata={"source": "section_compare_failed", "gap_type": "compare_failed"},
    )
    assert eligible_for_unclear_recompare(finding) is True


def test_ipc_fallback_prefers_obligation_findings_over_evidence():
    state = {
        "obligations": [
            {"obligation_id": "2.3-o0", "section_id": "2.3", "text": "Notify"},
            {"obligation_id": "10.1-o0", "section_id": "10.1", "text": "Law"},
        ],
        "obligation_evidence_by_id": {
            "2.3-o0": EvidenceSufficiencyResult(
                obligation_id="2.3-o0",
                decision="ipc",
                reason="insufficient_hits",
            ).model_dump(mode="json"),
            "10.1-o0": EvidenceSufficiencyResult(
                obligation_id="10.1-o0",
                decision="compare",
                reason="evidence_sufficient",
            ).model_dump(mode="json"),
        },
        "obligation_findings": [
            {
                "finding_id": "obl-10.1",
                "dimension_id": "10.1:obl",
                "dimension_label": "Law",
                "status": "INSUFFICIENT_POLICY_CONTEXT",
                "severity": "info",
                "contract_section_id": "10.1",
                "rationale": "No policy match",
            }
        ],
    }
    assert _ipc_fallback_section_ids_for_cutover(state, ReviewSettings())[0] == {
        "10.1",
        "2.3",
    }


def test_deferred_retry_candidate_rate_limited_only():
    item = SectionCompareItem(
        section_id="9",
        dimension_label="Data",
        status=ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT,
        severity=Severity.INFO,
        rationale="Section compare failed: 429 rate limit exceeded",
    )
    hits = {"9": [_hit()]}
    assert is_deferred_retry_candidate(item, hits_by_section=hits, rate_limited_only=True)
    timeout_item = item.model_copy(
        update={"rationale": "Section compare failed: invalid json from model"}
    )
    assert not is_deferred_retry_candidate(
        timeout_item, hits_by_section=hits, rate_limited_only=True
    )


@pytest.mark.asyncio
async def test_deferred_retry_replaces_failure_items(monkeypatch):
    section = _section("9")
    failed = SectionCompareItem(
        section_id="9",
        dimension_label="Data",
        status=ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT,
        severity=Severity.INFO,
        rationale="Section compare failed: 429 rate limit",
    )
    recovered = SectionCompareItem(
        section_id="9",
        dimension_label="Data Protection",
        status=ComplianceStatus.COMPLIANT,
        severity=Severity.INFO,
        contract_quote="Data protected.",
        policy_quote="Policy requires protection.",
        rationale="Aligned.",
        confidence=0.9,
    )

    async def _fake_invoke(*_args, **_kwargs):
        return [recovered]

    async def _no_sleep(_delay: float) -> None:
        return None

    monkeypatch.setattr(
        "review_agent.services.compare_failed_recovery.asyncio.sleep",
        _no_sleep,
    )

    cfg = ReviewSettings(
        compare_deferred_retry_enabled=True,
        compare_deferred_retry_delay_seconds=0.0,
        compare_deferred_retry_max_sections=8,
    )
    merged, warnings, stats = await apply_deferred_compare_failed_retry(
        [failed],
        [section],
        {"9": [_hit()]},
        contract_type="msa",
        memory_context="",
        extra_context_by_section=None,
        cfg=cfg,
        playbook_hints_by_document=None,
        categories_by_section=None,
        invoke_single_section_compare=_fake_invoke,
    )
    assert stats["compare_deferred_retry_recovered"] == 1
    assert len(merged) == 1
    assert merged[0].status == ComplianceStatus.COMPLIANT
    assert any("recovered" in w for w in warnings)
