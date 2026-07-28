"""Tests for RC-07 recovery gap promotion."""

from __future__ import annotations

from uuid import uuid4

from document_core.schemas.chunk import ChunkRole, DocumentKind, IndexedChunk, RetrievalHit
from document_core.schemas.compliance import ComplianceFinding, ComplianceStatus, Severity
from review_agent.schemas.section_compare import SectionCompareItem
from review_agent.schemas.section_retrieval import SectionRetrievalBundle
from review_agent.services.recovery_gap_candidates import (
    count_sections_with_compare_findings,
    list_sections_with_compare_findings,
    promote_recovery_compare_omitted_gaps,
)


def _hit(doc_id: str | None = None) -> RetrievalHit:
    chunk = IndexedChunk(
        chunk_id="c1",
        document_id=uuid4() if doc_id is None else doc_id,
        tenant_id="t1",
        kind=DocumentKind.POLICY,
        chunk_role=ChunkRole.PARENT,
        section_id="1",
        section_path="1",
        title="Policy",
        text="Indemnification clause text.",
    )
    return RetrievalHit(parent_chunk=chunk, matched_child_ids=[], score=0.8)


def _bundle(section_id: str, *, with_hits: bool = True) -> SectionRetrievalBundle:
    return SectionRetrievalBundle(
        section_id=section_id,
        policy_hits=[_hit()] if with_hits else [],
        categories=["privacy"],
    )


def _obligation_ipc(section_id: str) -> ComplianceFinding:
    return ComplianceFinding(
        finding_id="f-obl",
        dimension_id=f"{section_id}:obl",
        dimension_label="obligation",
        status=ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT,
        contract_section_id=section_id,
        metadata={"source": "obligation_ipc"},
    )


def test_promotes_hit_backed_obligation_ipc_section():
    bundles = {"15": _bundle("15")}
    compare_items: list[SectionCompareItem] = []
    omitted, gaps, promoted = promote_recovery_compare_omitted_gaps(
        compare_items=compare_items,
        bundles=bundles,
        obligation_findings=[_obligation_ipc("15")],
        section_findings=[],
        compare_omitted_gap_ids=[],
        gap_section_ids=[],
    )
    assert promoted == ["15"]
    assert omitted == ["15"]
    assert gaps == ["15"]


def test_skips_when_playbook_compare_non_compliant_exists():
    bundles = {"15": _bundle("15")}
    compare_items = [
        SectionCompareItem(
            section_id="15",
            dimension_label="Indemnity",
            status=ComplianceStatus.NON_COMPLIANT,
            severity=Severity.CRITICAL,
            contract_quote="Cap liability.",
            policy_quote="Unlimited indemnity.",
            rationale="Conflict.",
            confidence=0.9,
        )
    ]
    omitted, gaps, promoted = promote_recovery_compare_omitted_gaps(
        compare_items=compare_items,
        bundles=bundles,
        obligation_findings=[_obligation_ipc("15")],
        section_findings=[],
        compare_omitted_gap_ids=[],
        gap_section_ids=[],
    )
    assert promoted == []
    assert omitted == []
    assert gaps == []


def test_idempotent_when_already_listed():
    bundles = {"19": _bundle("19")}
    omitted, gaps, promoted = promote_recovery_compare_omitted_gaps(
        compare_items=[],
        bundles=bundles,
        obligation_findings=[_obligation_ipc("19")],
        section_findings=[],
        compare_omitted_gap_ids=["19"],
        gap_section_ids=["19"],
    )
    assert promoted == []
    assert omitted == ["19"]


def test_promotes_ipc_compare_only_when_section_has_mixed_findings():
    """T2-0a: compare ran IPC-only but section also has a resolved obligation row elsewhere."""
    bundles = {"20": _bundle("20")}
    compare_items = [
        SectionCompareItem(
            section_id="20",
            dimension_label="Privacy",
            status=ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT,
            severity=Severity.INFO,
            rationale="Coverage gate.",
            confidence=0.4,
        )
    ]
    obligation_nc = ComplianceFinding(
        finding_id="f-obl-nc",
        dimension_id="20:obl",
        dimension_label="obligation",
        status=ComplianceStatus.NON_COMPLIANT,
        contract_section_id="20",
        metadata={"source": "obligation_compare"},
    )
    omitted, gaps, promoted = promote_recovery_compare_omitted_gaps(
        compare_items=compare_items,
        bundles=bundles,
        obligation_findings=[obligation_nc],
        section_findings=[],
        compare_omitted_gap_ids=[],
        gap_section_ids=[],
    )
    assert promoted == []
    assert omitted == []


def test_promotes_when_compare_ipc_only_and_playbook_inconclusive():
    bundles = {"21": _bundle("21")}
    compare_items = [
        SectionCompareItem(
            section_id="21",
            dimension_label="SLA",
            status=ComplianceStatus.INCONCLUSIVE,
            severity=Severity.IMPORTANT,
            rationale="Uncertain alignment on service levels.",
            confidence=0.4,
        )
    ]
    section_ipc = ComplianceFinding(
        finding_id="f-sec",
        dimension_id="21:sla",
        dimension_label="SLA",
        status=ComplianceStatus.INCONCLUSIVE,
        contract_section_id="21",
        metadata={"source": "playbook_compare", "confidence": 0.4},
    )
    omitted, gaps, promoted = promote_recovery_compare_omitted_gaps(
        compare_items=compare_items,
        bundles=bundles,
        obligation_findings=[],
        section_findings=[section_ipc],
        compare_omitted_gap_ids=[],
        gap_section_ids=[],
    )
    assert promoted == ["21"]
    assert "21" in omitted


def test_count_sections_with_compare_findings_includes_final_verify_source():
    compare_items = [
        SectionCompareItem(
            section_id="s1",
            dimension_label="A",
            status=ComplianceStatus.COMPLIANT,
            severity=Severity.INFO,
            rationale="Section is compliant with policy.",
            confidence=0.9,
        )
    ]
    final_finding = ComplianceFinding(
        finding_id="f-final",
        dimension_id="s2:final",
        dimension_label="B",
        status=ComplianceStatus.NON_COMPLIANT,
        contract_section_id="s2",
        metadata={"source": "section_first_final"},
        rationale="Gap after final verify.",
    )
    assert count_sections_with_compare_findings(
        compare_items=compare_items,
        findings=[final_finding],
    ) == 2


def test_count_sections_with_compare_findings_includes_ipc_without_calling_it_compliant():
    ipc_item = SectionCompareItem(
        section_id="s-ipc",
        dimension_label="Policy context",
        status=ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT,
        severity=Severity.INFO,
        rationale="Comparison completed but policy evidence was insufficient.",
        confidence=0.3,
    )
    assert count_sections_with_compare_findings(
        compare_items=[ipc_item],
        findings=[],
    ) == 1
    assert list_sections_with_compare_findings(
        compare_items=[ipc_item],
        findings=[],
    ) == ["s-ipc"]


def test_list_sections_with_compare_findings_matches_count_invariant():
    compare_items = [
        SectionCompareItem(
            section_id="a",
            dimension_label="A",
            status=ComplianceStatus.COMPLIANT,
            severity=Severity.INFO,
            rationale="Section is compliant with policy.",
            confidence=0.9,
        ),
        SectionCompareItem(
            section_id="a",
            dimension_label="A2",
            status=ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT,
            severity=Severity.INFO,
            rationale="Policy context was insufficient.",
            confidence=0.2,
        ),
    ]
    finding = ComplianceFinding(
        finding_id="f-b",
        dimension_id="b:final",
        dimension_label="B",
        status=ComplianceStatus.NON_COMPLIANT,
        contract_section_id="b",
        metadata={"source": "section_first_final"},
        rationale="gap",
    )
    ids = list_sections_with_compare_findings(
        compare_items=compare_items,
        findings=[finding],
    )
    assert ids == ["a", "b"]
    assert count_sections_with_compare_findings(
        compare_items=compare_items,
        findings=[finding],
    ) == len(ids)
