"""Phase D — sections compared X/Y + omitted section IDs."""

from __future__ import annotations

import uuid

from document_core.schemas.compliance import (
    ComplianceFinding,
    ComplianceStatus,
    ReviewReport,
    Severity,
)
from review_agent.reports.generator import render_markdown_report
from review_agent.schemas.review_artifact import ReviewArtifact, SectionAuditRow
from review_agent.schemas.section_compare import SectionCompareItem
from review_agent.services.review_coverage_summary import (
    apply_authoritative_compare_coverage,
    summarize_review_coverage,
)


def _sections(*ids: str) -> list[SectionAuditRow]:
    return [SectionAuditRow(section_id=sid, title=f"Section {sid}") for sid in ids]


def _report(findings: list[ComplianceFinding] | None = None) -> ReviewReport:
    return ReviewReport(
        tenant_id="demo",
        contract_document_id=uuid.uuid4(),
        contract_title="Xecurify NDA",
        findings=list(findings or []),
    )


def _compare_item(section_id: str, *, ipc: bool = False) -> SectionCompareItem:
    return SectionCompareItem(
        section_id=section_id,
        dimension_label=f"Dim {section_id}",
        status=(
            ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT
            if ipc
            else ComplianceStatus.COMPLIANT
        ),
        severity=Severity.INFO,
        rationale="compare path",
        confidence=0.5,
    )


def test_authoritative_empty_compared_ids_beats_stale_unique_count():
    artifact = ReviewArtifact(
        run_id="run-empty",
        tenant_id="demo",
        contract_document_id=str(uuid.uuid4()),
        contract_title="NDA",
        sections=_sections("1", "2"),
        compare_items=[],
        compliance_stats={"sections_compared_unique": 28},
        section_coverage={},
    )
    updated, coverage_meta, stats = apply_authoritative_compare_coverage(
        artifact=artifact,
        findings=[],
        coverage_meta={},
        compliance_stats={"sections_compared_unique": 28},
    )
    assert coverage_meta["compared_section_ids"] == []
    assert coverage_meta["omitted_section_ids"] == ["1", "2"]
    assert coverage_meta["compared_count"] == 0
    assert stats["sections_compared_unique"] == 0
    assert "compared_section_ids" in updated.section_coverage

    summary = summarize_review_coverage(report=_report(), artifact=updated)
    assert summary.sections_compared == 0
    assert summary.omitted_section_ids == ["1", "2"]


def test_summarize_prefers_persisted_id_list_over_stale_unique():
    artifact = ReviewArtifact(
        run_id="run-ids",
        tenant_id="demo",
        contract_document_id=str(uuid.uuid4()),
        contract_title="NDA",
        sections=_sections("1", "2", "3"),
        compliance_stats={"sections_compared_unique": 28},
        section_coverage={
            "compared_count": 2,
            "compared_section_ids": ["1", "2"],
            "omitted_section_ids": ["3"],
        },
    )
    summary = summarize_review_coverage(report=_report(), artifact=artifact)
    assert summary.sections_compared == 2
    assert summary.compared_section_ids == ["1", "2"]
    assert summary.omitted_section_ids == ["3"]


def test_summarize_derives_before_stale_unique_when_compare_items_present():
    """AC-style drift: unique=28 but reconstructable entered-compare is lower."""
    artifact = ReviewArtifact(
        run_id="run-derive",
        tenant_id="demo",
        contract_document_id=str(uuid.uuid4()),
        contract_title="NDA",
        sections=_sections("1", "2", "3", "4"),
        compare_items=[
            _compare_item("1"),
            _compare_item("2"),
            _compare_item("3", ipc=True),
        ],
        compliance_stats={"sections_compared_unique": 28},
        section_coverage={"reviewable_count": 4},
    )
    summary = summarize_review_coverage(report=_report(), artifact=artifact)
    assert summary.sections_compared == 3
    assert summary.compared_section_ids == ["1", "2", "3"]
    assert summary.omitted_section_ids == ["4"]


def test_w5b_shaped_render_shows_xy_and_omitted_ids():
    compared = [
        "1",
        "1.1",
        "1.2",
        "2.1",
        "2.2",
        "2.3",
        "3.1",
        "3.2",
        "3.3",
        "4",
        "5",
        "5.1",
        "5.2",
        "5.3",
        "5.4",
        "5.5",
        "6",
        "7",
        "8",
        "9",
        "10.1",
        "11",
    ]
    omitted = ["10.2", "10.3", "10.4", "10.5", "10.6", "10.7"]
    all_ids = compared + omitted
    artifact = ReviewArtifact(
        run_id="run-w5b",
        tenant_id="demo",
        contract_document_id=str(uuid.uuid4()),
        contract_title="Xecurify NDA",
        sections=_sections(*all_ids),
        compare_items=[_compare_item(sid) for sid in compared],
        compliance_stats={
            "sections_compared_unique": 22,
            "discovery_scope_mode": "request",
        },
        discovery={"discovered_policy_document_ids": ["p1"]},
    )
    # Obligation IPC findings on omitted sections (must not count as compared).
    findings = [
        ComplianceFinding(
            finding_id=f"f-{sid}",
            dimension_id=f"{sid}:ipc",
            dimension_label=f"IPC {sid}",
            status=ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT,
            severity=Severity.INFO,
            contract_section_id=sid,
            metadata={"source": "obligation_ipc"},
            rationale="no section compare",
        )
        for sid in omitted
    ]
    report = _report(findings)
    summary = summarize_review_coverage(report=report, artifact=artifact)
    assert summary.sections_compared == 22
    assert summary.sections_reviewable == 28
    assert summary.omitted_section_ids == omitted

    md = render_markdown_report(report, artifact=artifact)
    assert "Section compare coverage: **22/28** compared" in md
    assert "Sections without section compare:" in md
    for sid in omitted:
        assert f"`{sid}`" in md
    assert "REVIEW INCOMPLETE" not in md


def test_full_coverage_render_has_no_omit_line():
    artifact = ReviewArtifact(
        run_id="run-full",
        tenant_id="demo",
        contract_document_id=str(uuid.uuid4()),
        contract_title="VSA",
        sections=_sections("s1", "s2"),
        compare_items=[_compare_item("s1"), _compare_item("s2")],
        compliance_stats={"sections_compared_unique": 2},
        section_coverage={
            "compared_count": 2,
            "compared_section_ids": ["s1", "s2"],
            "omitted_section_ids": [],
            "reviewable_count": 2,
        },
        discovery={"discovered_policy_document_ids": ["p1"]},
    )
    md = render_markdown_report(_report(), artifact=artifact)
    assert "Section compare coverage: **2/2** compared" in md
    assert "Sections without section compare:" not in md


def test_omit_line_caps_at_twelve_ids():
    omitted = [f"s{i}" for i in range(1, 16)]
    artifact = ReviewArtifact(
        run_id="run-cap",
        tenant_id="demo",
        contract_document_id=str(uuid.uuid4()),
        contract_title="Big",
        sections=_sections("c1", *omitted),
        compare_items=[_compare_item("c1")],
        section_coverage={
            "compared_count": 1,
            "compared_section_ids": ["c1"],
            "omitted_section_ids": omitted,
            "reviewable_count": 16,
        },
        compliance_stats={"sections_compared_unique": 1},
    )
    md = render_markdown_report(_report(), artifact=artifact)
    assert "`s1`" in md
    assert "`s12`" in md
    assert "`s13`" not in md
    assert "+3 more (15 total)" in md
