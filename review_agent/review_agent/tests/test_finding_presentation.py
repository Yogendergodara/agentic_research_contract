"""Phase B — finding partition / thin / IPC reason labels."""

from __future__ import annotations

from document_core.schemas.compliance import ComplianceFinding, ComplianceStatus, Severity
from review_agent.reports.finding_presentation import (
    ipc_reason_label,
    is_thin_inconclusive,
    partition_findings_for_report,
    sort_findings_stable,
)
from review_agent.reports.generator import _finding_block, _ipc_finding_block, render_markdown_report
from document_core.schemas.compliance import ReviewReport
import uuid


def _finding(
    *,
    status: ComplianceStatus,
    section_id: str = "1",
    label: str = "Clause",
    finding_id: str = "f1",
    policy_quote: str = "",
    contract_quote: str = "",
    severity: Severity = Severity.IMPORTANT,
    metadata: dict | None = None,
) -> ComplianceFinding:
    return ComplianceFinding(
        finding_id=finding_id,
        dimension_id=f"{section_id}:x",
        dimension_label=label,
        status=status,
        severity=severity,
        contract_section_id=section_id,
        contract_quote=contract_quote,
        policy_quote=policy_quote,
        rationale="test rationale",
        grounded=False,
        metadata=metadata or {},
    )


def test_partition_does_not_mutate_and_splits_ipc():
    findings = [
        _finding(status=ComplianceStatus.NON_COMPLIANT, finding_id="nc"),
        _finding(
            status=ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT,
            finding_id="ipc",
            metadata={"ipc_reason_class": "routing_skip"},
        ),
        _finding(status=ComplianceStatus.COMPLIANT, finding_id="ok", policy_quote="p"),
    ]
    before = list(findings)
    compare, ipc = partition_findings_for_report(findings)
    assert findings == before
    assert [f.finding_id for f in compare] == ["nc", "ok"]
    assert [f.finding_id for f in ipc] == ["ipc"]
    assert all(f.status != ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT for f in compare)


def test_sort_ipc_by_section_then_severity():
    items = [
        _finding(
            status=ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT,
            section_id="2",
            finding_id="a",
            severity=Severity.INFO,
        ),
        _finding(
            status=ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT,
            section_id="1",
            finding_id="b",
            severity=Severity.CRITICAL,
        ),
        _finding(
            status=ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT,
            section_id="1",
            finding_id="c",
            severity=Severity.INFO,
        ),
    ]
    sorted_ids = [f.finding_id for f in sort_findings_stable(items)]
    assert sorted_ids == ["b", "c", "a"]


def test_thin_inconclusive_detection():
    thin = _finding(status=ComplianceStatus.INCONCLUSIVE, policy_quote="")
    fat = _finding(status=ComplianceStatus.INCONCLUSIVE, policy_quote="policy text")
    ipc = _finding(status=ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT, policy_quote="")
    assert is_thin_inconclusive(thin) is True
    assert is_thin_inconclusive(fat) is False
    assert is_thin_inconclusive(ipc) is False


def test_ipc_reason_label_retrieval_weak_covers_phase23_evidence():
    finding = _finding(
        status=ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT,
        metadata={"ipc_reason_class": "retrieval_weak"},
    )
    assert ipc_reason_label(finding) == "Weak policy retrieval"


def test_render_splits_ipc_section_and_preserves_api_findings():
    findings = [
        _finding(status=ComplianceStatus.NON_COMPLIANT, finding_id="nc", section_id="1"),
        _finding(
            status=ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT,
            finding_id="ipc",
            section_id="2",
            metadata={"ipc_reason_class": "catalog_gap", "section_title": "Fees"},
        ),
    ]
    report = ReviewReport(
        tenant_id="demo",
        contract_document_id=uuid.uuid4(),
        contract_title="MSA",
        findings=findings,
    )
    md = render_markdown_report(report)
    assert len(report.findings) == 2
    assert any(f.status == ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT for f in report.findings)
    findings_sec = md.split("## Findings", 1)[1].split("## Insufficient policy context", 1)[0]
    assert "INSUFFICIENT_POLICY_CONTEXT" not in findings_sec
    assert "NON_COMPLIANT" in findings_sec
    assert "## Insufficient policy context (1)" in md
    assert "Catalog / policy library gap" in md
    assert "Insufficient policy context: **1** finding(s)" in md
    assert "2 — Fees" in md


def test_render_all_ipc_honest_empty_findings():
    findings = [
        _finding(
            status=ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT,
            finding_id="ipc1",
            metadata={"ipc_reason_class": "routing_skip"},
        ),
    ]
    report = ReviewReport(
        tenant_id="demo",
        contract_document_id=uuid.uuid4(),
        contract_title="MSA",
        findings=findings,
    )
    md = render_markdown_report(report)
    assert "_No compare findings (non-IPC)._" in md
    assert "_No findings produced._" not in md
    assert "## Insufficient policy context (1)" in md


def test_thin_line_in_finding_block():
    finding = _finding(
        status=ComplianceStatus.INCONCLUSIVE,
        policy_quote="",
        contract_quote="some contract text",
        metadata={"downgrade_source": "quote_validate"},
    )
    block = "\n".join(_finding_block(finding))
    assert "Evidence:** thin" in block
    assert "quote_validate" in block
    assert "Policy quote" in block


def test_ipc_finding_block_no_cite():
    finding = _finding(
        status=ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT,
        metadata={"ipc_reason_class": "unknown", "cite_claim": False},
    )
    block = "\n".join(_ipc_finding_block(finding))
    assert "**Grounded:** n/a" in block
    assert "no cite to verify" in block
    assert "(ungrounded)" not in block
