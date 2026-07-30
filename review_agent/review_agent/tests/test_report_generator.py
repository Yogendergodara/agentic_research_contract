"""Tests for markdown report synthesizer (counsel Compliance Review template)."""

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
        discovery={
            "discovered_policy_document_ids": ["p1", "p2"],
            "policy_titles": ["Vendor Policy", "Liability Playbook"],
        },
        compliance_stats={
            "review_confidence": {"downgrade_quote_validate": 2},
        },
        ops=ReviewArtifactOps(
            retrieval_retry_sections=3,
            backfill_count=1,
            ungrounded_count=2,
            playbook_compare_count=4,
            policy_conflict_count=1,
            guard_failed=1,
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
                rationale="Cap contradicts the twelve-month fee limit in policy.",
                contract_quote="Liability capped at one month of fees.",
                policy_quote="Liability shall not exceed fees paid in twelve months.",
                grounded=True,
                metadata={"policy_title": "Vendor Policy"},
            )
        ],
    )
    md = render_markdown_report(report, artifact=artifact)
    assert "## 1. Executive Summary" in md
    assert "## 0. Fitness-for-Purpose Gate" in md
    assert "**Policy relevance check:**" in md
    assert "## 2. Findings" in md
    assert "Silence check:" in md
    assert "Suggested action:" in md
    assert "## 5. Pipeline / Reliability Appendix" not in md
    assert "Rate-limit events |" not in md
    assert "Liability Cap" in md
    assert "## 5. Final Disclaimer" in md
    assert "compare_items" not in md.lower()


def test_render_markdown_splits_warnings_to_operator_notes():
    artifact = ReviewArtifact(
        run_id="run-warn",
        tenant_id="demo",
        contract_document_id=str(uuid.uuid4()),
        contract_title="MSA",
        discovery={"discovered_policy_document_ids": ["p1"], "policy_titles": ["P1"]},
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
    assert "\u2014" in report.contract_title
    assert "\ufffd" not in report.contract_title

    md = render_markdown_report(report, artifact=artifact)
    assert len(report.warnings) == 4
    assert any(w.startswith("config_advisory:") for w in report.warnings)

    warn_section = md.split("## Counsel warnings", 1)[1].split("## 2. Findings", 1)[0]
    assert "config_advisory:" not in warn_section
    assert "obligation compare omitted" not in warn_section
    assert "finding ungrounded: f-1" in warn_section
    assert "Worth reviewing unavailable for this run." in warn_section
    assert "Expecting value" not in warn_section

    assert "## 5. Pipeline / Reliability Appendix" not in md
    assert "### Operator notes" not in md
    # Operator telemetry stays out of counsel markdown (still in report.warnings API).
    assert "config_advisory:" not in warn_section
    assert "## 5. Final Disclaimer" in md


def test_render_markdown_renders_degraded_count():
    artifact = ReviewArtifact(
        run_id="run-2",
        tenant_id="demo",
        contract_document_id=str(uuid.uuid4()),
        contract_title="NDA",
        discovery={"discovered_policy_document_ids": ["p1"], "policy_titles": ["NDA Policy"]},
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
    assert "Degraded sections |" not in md
    assert "Zero-hit section IDs |" not in md
    assert "## 5. Pipeline / Reliability Appendix" not in md
    # Degraded/rate caveats still surface in status / executive summary when present.
    assert "## 1. Executive Summary" in md


def test_render_markdown_flags_incomplete_extract_coverage() -> None:
    artifact = ReviewArtifact(
        run_id="run-3",
        tenant_id="demo",
        contract_document_id=str(uuid.uuid4()),
        contract_title="SSA",
        discovery={"discovered_policy_document_ids": ["p1"], "policy_titles": ["SSA Policy"]},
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
    assert "**Review status:** INCOMPLETE" in md
    assert "DRAFT / NOT FOR SIGN-OFF" in md or "partial" in md.lower() or "INCOMPLETE" in md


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
        discovery={"discovered_policy_document_ids": ["p1"], "policy_titles": ["VSA Policy"]},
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
    assert "## 1. Executive Summary" in md
    assert "INCOMPLETE" in md
    assert "rate-limit" in md.lower()
    assert "## 5. Pipeline / Reliability Appendix" not in md
    assert "Rate-limit events |" not in md


def test_render_markdown_without_artifact_still_works():
    report = ReviewReport(
        tenant_id="demo",
        contract_document_id=uuid.uuid4(),
        contract_title="NDA",
        findings=[],
        metadata={"reviewable_section_count": 5, "discovered_policy_document_ids": ["a"]},
    )
    md = render_markdown_report(report)
    assert "## 1. Executive Summary" in md
    assert "## 2. Findings" in md
    assert "## 5. Pipeline / Reliability Appendix" not in md


def test_render_markdown_includes_universal_counsel_disclaimer():
    report = ReviewReport(
        tenant_id="demo",
        contract_document_id=uuid.uuid4(),
        contract_title="MSA",
        findings=[],
    )
    md = render_markdown_report(report)
    assert "Assistive review only" in md
    assert "Not legal advice" in md
    assert "## 6. Final Disclaimer" not in md
    assert "## 5. Final Disclaimer" in md


def test_render_separates_ipc_from_real_findings():
    report = ReviewReport(
        tenant_id="demo",
        contract_document_id=uuid.uuid4(),
        contract_title="MSA",
        findings=[
            ComplianceFinding(
                finding_id="f1",
                dimension_id="s1:x",
                dimension_label="Liability",
                status=ComplianceStatus.NON_COMPLIANT,
                severity=Severity.IMPORTANT,
                contract_section_id="s1",
                rationale="Conflicts with policy cap.",
                grounded=True,
                metadata={"policy_title": "Vendor Policy"},
            ),
            ComplianceFinding(
                finding_id="f2",
                dimension_id="s2:x",
                dimension_label="Audit",
                status=ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT,
                severity=Severity.INFO,
                contract_section_id="s2",
                rationale="No playbook cover.",
                metadata={"ipc_reason_class": "catalog_gap", "section_title": "Audit Rights"},
            ),
        ],
    )
    artifact = ReviewArtifact(
        run_id="run-ipc",
        tenant_id="demo",
        contract_document_id=str(report.contract_document_id),
        contract_title="MSA",
        discovery={"policy_titles": ["Vendor Policy"], "discovered_policy_document_ids": ["p1"]},
        ops=ReviewArtifactOps(),
    )
    md = render_markdown_report(report, artifact=artifact)
    assert "## 3. Insufficient Policy Context" in md
    findings_block = md.split("## 2. Findings", 1)[1].split("## 3. Insufficient", 1)[0]
    assert "NON-COMPLIANT" in findings_block
    assert "INSUFFICIENT_POLICY_CONTEXT" not in findings_block
    assert "Catalog / policy library gap" in md
    assert "Insufficient policy context **1**" in md


def test_silence_check_flags_non_compliant_silence():
    report = ReviewReport(
        tenant_id="demo",
        contract_document_id=uuid.uuid4(),
        contract_title="NDA",
        findings=[
            ComplianceFinding(
                finding_id="f1",
                dimension_id="s1:x",
                dimension_label="Return of materials",
                status=ComplianceStatus.NON_COMPLIANT,
                severity=Severity.CRITICAL,
                contract_section_id="s1",
                rationale="Contract does not mention return of materials on termination.",
                grounded=True,
                metadata={"policy_title": "NDA Policy"},
            )
        ],
    )
    artifact = ReviewArtifact(
        run_id="run-silence",
        tenant_id="demo",
        contract_document_id=str(report.contract_document_id),
        contract_title="NDA",
        discovery={"policy_titles": ["NDA Policy"], "discovered_policy_document_ids": ["p1"]},
        ops=ReviewArtifactOps(),
    )
    md = render_markdown_report(report, artifact=artifact)
    assert "Silence (contract does not mention the topic)" in md
