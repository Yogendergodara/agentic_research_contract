"""Tests for verdict trust gates (Phase VT)."""

from __future__ import annotations

from uuid import uuid4

from document_core.schemas.compliance import ComplianceFinding, ComplianceStatus, Severity
from review_agent.config import ReviewSettings
from review_agent.services.verdict_trust import apply_verdict_trust_gates, calibrate_finding_confidence


def _finding(**overrides) -> ComplianceFinding:
    base = ComplianceFinding(
        finding_id="f1",
        dimension_id="4:payment",
        dimension_label="payment",
        status=ComplianceStatus.COMPLIANT,
        severity=Severity.IMPORTANT,
        contract_quote="Pay within thirty days.",
        policy_quote="",
        contract_section_id="4",
        policy_document_id=uuid4(),
        rationale="Payment aligns with policy framework.",
        metadata={
            "confidence": 0.98,
            "routing_audit": {"routing_confidence": 0.12},
        },
    )
    return base.model_copy(update=overrides)


def test_compliant_without_policy_quote_downgraded():
    findings, warnings, stats = apply_verdict_trust_gates([_finding()])
    assert findings[0].status == ComplianceStatus.INCONCLUSIVE
    assert findings[0].metadata.get("verdict_downgrade_reason") == "missing_policy_quote"
    assert stats["verdict_downgrade_empty_policy_quote"] == 1
    assert warnings


def test_compliant_with_policy_quote_kept():
    finding = _finding(
        policy_quote="Invoices shall be paid within thirty days of receipt.",
        grounded=True,
    )
    findings, _, stats = apply_verdict_trust_gates([finding])
    assert findings[0].status == ComplianceStatus.COMPLIANT
    assert stats["verdict_downgrade_empty_policy_quote"] == 0


def test_confidence_capped_by_routing():
    finding = _finding(
        policy_quote="Payment terms require monthly invoicing and net-30 settlement.",
    )
    calibrated = calibrate_finding_confidence(finding)
    assert calibrated.metadata["confidence"] <= 0.12


def test_catalog_gap_tagged_on_ipc():
    ipc = ComplianceFinding(
        finding_id="f2",
        dimension_id="19:gov",
        dimension_label="governing_law",
        status=ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT,
        severity=Severity.INFO,
        contract_section_id="19",
        rationale="No policy text explicitly addresses governing law obligations.",
    )
    findings, _, stats = apply_verdict_trust_gates([ipc])
    assert findings[0].metadata.get("review_outcome") == "catalog_gap"
    assert stats["verdict_catalog_gap_tagged"] == 1


def test_verdict_gates_disabled():
    finding = _finding()
    findings, _, stats = apply_verdict_trust_gates(
        [finding],
        settings=ReviewSettings(verdict_trust_gates_enabled=False),
    )
    assert findings[0].status == ComplianceStatus.COMPLIANT
    assert stats == {}
