"""Request-scoped policy coverage: no false incomplete on narrow packs (Wave 4)."""

from __future__ import annotations

import uuid

from document_core.schemas.compliance import ReviewReport
from review_agent.schemas.review_artifact import ReviewArtifact, SectionAuditRow
from review_agent.services.review_coverage_summary import summarize_review_coverage


def _report() -> ReviewReport:
    return ReviewReport(
        tenant_id="demo",
        contract_document_id=uuid.uuid4(),
        contract_title="NDA",
        findings=[],
    )


def _sections(n: int) -> list[SectionAuditRow]:
    return [
        SectionAuditRow(section_id=f"s{i}", title=f"Section {i}", char_count=200)
        for i in range(1, n + 1)
    ]


def _artifact(*, section_count: int = 10, **stats: object) -> ReviewArtifact:
    return ReviewArtifact(
        run_id="run-1",
        tenant_id="demo",
        contract_document_id=str(uuid.uuid4()),
        contract_title="NDA",
        sections=_sections(section_count),
        compliance_stats=dict(stats),
    )


def test_indexed_scope_coverage_gap_still_marks_incomplete():
    """Indexed path unchanged — gap without degraded sections is incomplete."""
    summary = summarize_review_coverage(
        report=_report(),
        artifact=_artifact(
            section_count=10,
            discovery_scope_mode="indexed",
            sections_compared_unique=3,
            sections_no_policy=7,
        ),
    )
    assert summary.is_incomplete
    assert any(
        "7 reviewable section(s) without compare findings" in r
        for r in summary.incomplete_reasons
    )


def test_indexed_scope_default_when_mode_missing_still_marks_incomplete():
    """Missing discovery_scope_mode behaves as indexed (strict gap check)."""
    summary = summarize_review_coverage(
        report=_report(),
        artifact=_artifact(
            section_count=5,
            sections_compared_unique=2,
        ),
    )
    assert summary.is_incomplete
    assert any("without compare findings" in r for r in summary.incomplete_reasons)


def test_request_scope_narrow_pack_not_incomplete_for_coverage_gap():
    """Session/request scope: expected no_policy sections must not flag incomplete."""
    summary = summarize_review_coverage(
        report=_report(),
        artifact=_artifact(
            section_count=10,
            discovery_scope_mode="request",
            sections_compared_unique=3,
            sections_no_policy=7,
        ),
    )
    assert not any(
        "without compare findings" in r for r in summary.incomplete_reasons
    )
    assert not summary.is_incomplete


def test_request_scope_fail_open_still_marks_incomplete():
    """Real branch failures still mark incomplete on request scope."""
    summary = summarize_review_coverage(
        report=_report(),
        artifact=_artifact(
            section_count=10,
            discovery_scope_mode="request",
            sections_compared_unique=3,
            section_compare_failed=True,
        ),
    )
    assert summary.is_incomplete
    assert "section compare branch failed (fail-open)" in summary.incomplete_reasons


def test_request_scope_degraded_sections_still_marks_incomplete():
    """Retrieval/compare degradation still marks incomplete on request scope."""
    from review_agent.schemas.review_artifact import ReviewArtifactOps

    artifact = _artifact(
        section_count=10,
        discovery_scope_mode="request",
        sections_compared_unique=8,
    )
    artifact.ops = ReviewArtifactOps(degraded_section_count=2)
    summary = summarize_review_coverage(report=_report(), artifact=artifact)
    assert summary.is_incomplete
    assert any(
        "2 section(s) degraded (retrieval/compare failure)" in r
        for r in summary.incomplete_reasons
    )
    assert not any(
        "without compare findings" in r for r in summary.incomplete_reasons
    )
