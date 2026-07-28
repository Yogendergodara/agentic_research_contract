"""Tests for markdown report synthesizer (P5.3/P5.4)."""

from __future__ import annotations

import uuid

from document_core.schemas.compliance import ComplianceFinding, ComplianceStatus, ReviewReport, Severity
from review_agent.reports.generator import render_markdown_report
from review_agent.schemas.review_artifact import ReviewArtifact, ReviewArtifactOps, SectionAuditRow


def test_render_markdown_includes_summary_and_ops():
    artifact = ReviewArtifact(
        run_id="run-1",
        tenant_id="demo",
        contract_document_id=str(uuid.uuid4()),
        contract_title="MSA",
        sections=[SectionAuditRow(section_id="s1", title="Liability")],
        discovery={"discovered_policy_document_ids": ["p1", "p2"]},
        compliance_stats={
            "review_confidence": {"downgrade_quote_validate": 2},
        },
        ops=ReviewArtifactOps(
            retrieval_retry_sections=3,
            backfill_count=1,
            ungrounded_count=2,
            playbook_compare_count=4,
            policy_conflict_count=1,
        ),
    )
    report = ReviewReport(
        tenant_id="demo",
        contract_document_id=uuid.uuid4(),
        contract_title="MSA",
        findings=[
            ComplianceFinding(
                finding_id="f1",
                dimension_id="s1:x",
                dimension_label="Liability Cap",
                status=ComplianceStatus.NON_COMPLIANT,
                severity=Severity.CRITICAL,
                contract_section_id="s1",
                rationale="Cap too low.",
            )
        ],
    )
    md = render_markdown_report(report, artifact=artifact)
    assert "## Executive summary" in md
    assert "downgraded at compare quote validate" in md
    assert "**2** finding(s) downgraded at compare quote validate" in md
    assert "## Appendix: Pipeline operations" in md
    assert "Retrieval retries (sections) | 3" in md
    assert "Playbook compare findings | 4" in md
    assert "## Findings" in md
    assert "Liability Cap" in md
    assert "compare_items" not in md.lower()


def test_render_markdown_splits_warnings_to_operator_notes():
    artifact = ReviewArtifact(
        run_id="run-warn",
        tenant_id="demo",
        contract_document_id=str(uuid.uuid4()),
        contract_title="MSA",
        ops=ReviewArtifactOps(),
    )
    report = ReviewReport(
        tenant_id="demo",
        contract_document_id=uuid.uuid4(),
        contract_title="MSA — Acme / Vendor",
        findings=[],
        warnings=[
            "config_advisory:warn:E2:empty allowlist",
            "obligation compare omitted for section 2",
            "finding ungrounded: f-1",
            "counsel_highlights unavailable: Expecting value",
        ],
    )
    # A0: title keeps U+2014 em dash (not replaced with ASCII)
    assert "\u2014" in report.contract_title
    assert "\ufffd" not in report.contract_title

    md = render_markdown_report(report, artifact=artifact)
    # API-facing list unchanged
    assert len(report.warnings) == 4
    assert any(w.startswith("config_advisory:") for w in report.warnings)

    warn_section = md.split("## Warnings", 1)[1].split("## Findings", 1)[0]
    assert "config_advisory:" not in warn_section
    assert "obligation compare omitted" not in warn_section
    assert "finding ungrounded: f-1" in warn_section
    assert "Worth seeing unavailable (see Operator notes)." in warn_section
    assert "Expecting value" not in warn_section

    assert "## Appendix: Operator notes" in md
    ops_notes = md.split("## Appendix: Operator notes", 1)[1]
    assert "config_advisory:" in ops_notes
    assert "obligation compare omitted" in ops_notes
    assert "counsel_highlights unavailable:" in ops_notes
    assert "## Appendix: Pipeline operations" in md



def test_render_markdown_renders_degraded_count():
    artifact = ReviewArtifact(
        run_id="run-2",
        tenant_id="demo",
        contract_document_id=str(uuid.uuid4()),
        contract_title="NDA",
        ops=ReviewArtifactOps(
            retrieval_zero_hit_sections=2,
            degraded_section_count=2,
            retrieval_zero_hit_section_ids=["6", "7"],
        ),
    )
    report = ReviewReport(
        tenant_id="demo",
        contract_document_id=uuid.uuid4(),
        contract_title="NDA",
        findings=[],
    )
    md = render_markdown_report(report, artifact=artifact)
    assert "Degraded sections | 2" in md
    assert "Zero-hit section IDs | 6, 7" in md


def test_render_markdown_flags_incomplete_extract_coverage() -> None:
    artifact = ReviewArtifact(
        run_id="run-3",
        tenant_id="demo",
        contract_document_id=str(uuid.uuid4()),
        contract_title="SSA",
        compliance_stats={
            "extract_sections_expected": 10,
            "extract_sections_covered": 6,
            "review_confidence": {"downgrade_quote_validate": 0},
        },
        ops=ReviewArtifactOps(),
    )
    report = ReviewReport(
        tenant_id="demo",
        contract_document_id=uuid.uuid4(),
        contract_title="SSA",
        findings=[],
    )
    md = render_markdown_report(report, artifact=artifact)
    assert "Obligation extract coverage: **60.0%**" in md
    assert "**REVIEW INCOMPLETE:**" in md


def test_render_markdown_reports_degraded_sections_and_incomplete():
    artifact = ReviewArtifact(
        run_id="run-4",
        tenant_id="demo",
        contract_document_id=str(uuid.uuid4()),
        contract_title="VSA",
        sections=[
            SectionAuditRow(section_id="s1", title="Payment"),
            SectionAuditRow(section_id="s2", title="FM"),
        ],
        discovery={"discovered_policy_document_ids": ["p1"]},
        compliance_stats={
            "compare_items": 1,
            "llm_rate_limit_events": 5,
        },
        degraded_sections=[{"section_id": "s2", "error_code": "compare_failed"}],
        ops=ReviewArtifactOps(degraded_section_count=1),
    )
    report = ReviewReport(
        tenant_id="demo",
        contract_document_id=uuid.uuid4(),
        contract_title="VSA",
        findings=[],
    )
    md = render_markdown_report(report, artifact=artifact)
    assert "Section compare coverage:" in md
    assert "**REVIEW INCOMPLETE:**" in md
    assert "rate-limit" in md.lower()


def test_render_markdown_without_artifact_still_works():
    report = ReviewReport(
        tenant_id="demo",
        contract_document_id=uuid.uuid4(),
        contract_title="NDA",
        findings=[],
        metadata={"reviewable_section_count": 5, "discovered_policy_document_ids": ["a"]},
    )
    md = render_markdown_report(report)
    assert "## Executive summary" in md
    assert "## Findings" in md
    assert "## Pipeline operations" not in md
    assert "## Appendix: Pipeline operations" not in md


def test_render_markdown_includes_universal_counsel_disclaimer():
    report = ReviewReport(
        tenant_id="demo",
        contract_document_id=uuid.uuid4(),
        contract_title="MSA",
        findings=[],
    )
    md = render_markdown_report(report)
    assert "Assistive review only" in md
    assert "not a substitute for professional judgment" in md
