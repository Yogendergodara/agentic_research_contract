"""RA-5/RA-6: fail-open branch failures must mark review incomplete."""

from __future__ import annotations

import uuid

from document_core.schemas.compliance import ReviewReport
from review_agent.schemas.review_artifact import ReviewArtifact, SectionAuditRow
from review_agent.services.review_coverage_summary import summarize_review_coverage


def _report() -> ReviewReport:
    return ReviewReport(
        tenant_id="demo",
        contract_document_id=uuid.uuid4(),
        contract_title="MSA",
        findings=[],
    )


def _artifact(**stats: object) -> ReviewArtifact:
    return ReviewArtifact(
        run_id="run-1",
        tenant_id="demo",
        contract_document_id=str(uuid.uuid4()),
        contract_title="MSA",
        sections=[SectionAuditRow(section_id="s1", title="Term")],
        compliance_stats=dict(stats),
    )


def test_grounding_fail_open_marks_incomplete():
    summary = summarize_review_coverage(
        report=_report(),
        artifact=_artifact(grounding_fail_open=True),
    )
    assert summary.is_incomplete
    assert "grounding branch failed (fail-open)" in summary.incomplete_reasons


def test_section_compare_fail_open_marks_incomplete_without_duplicate_compare_count():
    summary = summarize_review_coverage(
        report=_report(),
        artifact=_artifact(section_compare_failed=True),
    )
    assert summary.is_incomplete
    assert "section compare branch failed (fail-open)" in summary.incomplete_reasons
    assert not any("section compare failure(s)" in r for r in summary.incomplete_reasons)


def test_obligation_compare_fail_open_marks_incomplete_with_dropped_count():
    summary = summarize_review_coverage(
        report=_report(),
        artifact=_artifact(
            obligation_compare_failed=True,
            obligation_compare_degraded=True,
            obligation_compare_dropped_count=12,
        ),
    )
    assert summary.is_incomplete
    assert any(
        "obligation compare branch failed (fail-open, 12 obligation(s) not compared)"
        in r
        for r in summary.incomplete_reasons
    )


def test_per_section_compare_failures_still_reported_when_branch_did_not_fail_open():
    from document_core.schemas.compliance import ComplianceFinding, ComplianceStatus, Severity

    report = ReviewReport(
        tenant_id="demo",
        contract_document_id=uuid.uuid4(),
        contract_title="MSA",
        findings=[
            ComplianceFinding(
                finding_id="f1",
                dimension_id="1:x",
                dimension_label="Cap",
                status=ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT,
                severity=Severity.INFO,
                contract_section_id="1",
                metadata={"gap_type": "compare_failed"},
            )
        ],
    )
    summary = summarize_review_coverage(report=report, artifact=_artifact())
    assert summary.is_incomplete
    assert any("1 section compare failure(s)" in r for r in summary.incomplete_reasons)
    assert not any("fail-open" in r for r in summary.incomplete_reasons)
