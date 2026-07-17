"""RA-3: sections_compared must count unique sections, not compare_items."""

from __future__ import annotations

import uuid

from document_core.schemas.compliance import ReviewReport
from review_agent.schemas.review_artifact import ReviewArtifact, SectionAuditRow
from review_agent.services.engine_diagnosis import build_engine_diagnosis
from review_agent.services.review_coverage_summary import summarize_review_coverage


def test_summarize_prefers_unique_sections_over_compare_items():
    artifact = ReviewArtifact(
        run_id="run-1",
        tenant_id="demo",
        contract_document_id=str(uuid.uuid4()),
        contract_title="VSA",
        sections=[
            SectionAuditRow(section_id="s1", title="Payment"),
            SectionAuditRow(section_id="s2", title="FM"),
        ],
        discovery={"discovered_policy_document_ids": ["p1"]},
        compliance_stats={
            "compare_items": 5,
            "sections_compared_unique": 2,
            "sections_with_policy": 2,
        },
    )
    report = ReviewReport(
        tenant_id="demo",
        contract_document_id=uuid.uuid4(),
        contract_title="VSA",
        findings=[],
    )
    summary = summarize_review_coverage(report=report, artifact=artifact)
    assert summary.sections_compared == 2
    assert summary.sections_reviewable == 2


def test_engine_diagnosis_keeps_compare_items_separate_from_sections_compared():
    stats = {
        "compliance_mode": "section_first",
        "sections_total": 3,
        "compare_items": 7,
        "sections_compared_unique": 3,
        "sections_with_policy": 3,
    }
    diagnosis = build_engine_diagnosis(
        state={"section_coverage": {"reviewable_count": 3}, "compliance_stats": stats},
        findings=[],
        compliance_stats=stats,
        final_verify_stats={},
        gap_status_summary={},
        review_confidence={},
    )
    assert diagnosis["section_pipeline"]["sections_compared"] == 3
    assert diagnosis["section_pipeline"]["compare_items"] == 7


def test_summarize_legacy_fallback_to_compare_items_when_unique_missing():
    artifact = ReviewArtifact(
        run_id="run-legacy",
        tenant_id="demo",
        contract_document_id=str(uuid.uuid4()),
        contract_title="MSA",
        sections=[SectionAuditRow(section_id="s1", title="Term")],
        compliance_stats={"compare_items": 4},
    )
    report = ReviewReport(
        tenant_id="demo",
        contract_document_id=uuid.uuid4(),
        contract_title="MSA",
        findings=[],
    )
    summary = summarize_review_coverage(report=report, artifact=artifact)
    assert summary.sections_compared == 4
