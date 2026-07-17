"""Phase 3 — findings_counts helper tests."""

from __future__ import annotations

import re
from uuid import uuid4

from document_core.schemas.compliance import (
    ComplianceFinding,
    ComplianceStatus,
    ReviewReport,
    Severity,
)
from review_agent.reports.generator import _render_executive_summary
from review_agent.services.findings_counts import compute_findings_counts


def _finding(
    *,
    status: ComplianceStatus = ComplianceStatus.NON_COMPLIANT,
    severity: Severity = Severity.CRITICAL,
    finding_id: str = "f1",
) -> ComplianceFinding:
    return ComplianceFinding(
        finding_id=finding_id,
        dimension_id="7:x",
        dimension_label="Indemnity",
        status=status,
        severity=severity,
        contract_quote="Vendor shall indemnify.",
        rationale="test",
    )


def test_empty_findings_all_zero():
    counts = compute_findings_counts([])
    assert counts["total"] == 0
    assert counts["critical"] == 0
    assert counts["non_compliant"] == 0


def test_mixed_severity_and_status():
    findings = [
        _finding(severity=Severity.CRITICAL, status=ComplianceStatus.NON_COMPLIANT),
        _finding(
            finding_id="f2",
            severity=Severity.IMPORTANT,
            status=ComplianceStatus.POLICY_CONFLICT,
        ),
        _finding(
            finding_id="f3",
            severity=Severity.INFO,
            status=ComplianceStatus.COMPLIANT,
        ),
    ]
    counts = compute_findings_counts(findings)
    assert counts["total"] == 3
    assert counts["critical"] == 1
    assert counts["important"] == 1
    assert counts["info"] == 1
    assert counts["non_compliant"] == 1
    assert counts["policy_conflict"] == 1
    assert counts["compliant"] == 1


def test_executive_summary_critical_matches_helper():
    findings = [
        _finding(severity=Severity.CRITICAL, status=ComplianceStatus.NON_COMPLIANT),
        _finding(
            finding_id="f2",
            severity=Severity.IMPORTANT,
            status=ComplianceStatus.NON_COMPLIANT,
        ),
    ]
    report = ReviewReport(
        tenant_id="demo",
        contract_document_id=uuid4(),
        contract_title="NDA",
        findings=findings,
        metadata={"reviewable_section_count": 5, "discovered_policy_document_ids": ["p1"]},
    )
    counts = compute_findings_counts(findings)
    lines = _render_executive_summary(report, None)
    text = "\n".join(lines)
    match = re.search(r"\*\*(\d+)\*\* critical", text)
    assert match is not None
    assert int(match.group(1)) == counts["critical"]
