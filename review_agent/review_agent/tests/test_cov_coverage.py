"""Phase COV — coverage completion tests."""

from __future__ import annotations

from document_core.schemas.compliance import ComplianceFinding, ComplianceStatus, Severity
from review_agent.config import ReviewSettings
from review_agent.graph.section_compare_nodes import (
    _ipc_fallback_section_ids_for_cutover,
    _obligation_sections_without_findings,
)
from review_agent.services.config_advisory import effective_unclear_recompare_max_sections
from review_agent.services.ipc_classification import classify_ipc_reason_class
from review_agent.services.verdict_trust import calibrate_finding_confidence


def test_silent_obligation_sections_without_findings():
    state = {
        "obligations": [
            {"obligation_id": "1-o0", "section_id": "1", "text": "a"},
            {"obligation_id": "2-o0", "section_id": "2", "text": "b"},
        ],
        "obligation_findings": [
            {
                "finding_id": "f1",
                "dimension_id": "1:o",
                "dimension_label": "One",
                "status": "COMPLIANT",
                "severity": "info",
                "contract_section_id": "1",
                "rationale": "ok",
            }
        ],
    }
    assert _obligation_sections_without_findings(state) == {"2"}


def test_ipc_fallback_includes_silent_sections():
    state = {
        "obligations": [
            {"obligation_id": "1-o0", "section_id": "1", "text": "a"},
            {"obligation_id": "2-o0", "section_id": "2", "text": "b"},
            {"obligation_id": "3-o0", "section_id": "3", "text": "c"},
        ],
        "obligation_findings": [
            {
                "finding_id": "f2",
                "dimension_id": "2:o",
                "dimension_label": "Two",
                "status": "INSUFFICIENT_POLICY_CONTEXT",
                "severity": "info",
                "contract_section_id": "2",
                "rationale": "ipc",
            }
        ],
    }
    fallback, forced = _ipc_fallback_section_ids_for_cutover(state, ReviewSettings())
    assert fallback == {"1", "2", "3"}
    assert forced == 0


def test_unclear_recompare_cap_boosted_for_compare_failed():
    settings = ReviewSettings(
        final_verify_unclear_recompare_max_sections=8,
        final_verify_unclear_recompare_cap_mode="adaptive",
    )
    base = effective_unclear_recompare_max_sections(
        settings, reviewable_sections=21, compare_failed_count=0
    )
    boosted = effective_unclear_recompare_max_sections(
        settings, reviewable_sections=21, compare_failed_count=11
    )
    assert boosted > base
    assert boosted >= 13


def test_ipc_reason_routing_skip():
    assert (
        classify_ipc_reason_class(
            source="obligation_ipc",
            routing_audit={"evidence": {"reason": "low_routing_confidence"}},
        )
        == "routing_skip"
    )


def test_ipc_confidence_capped_for_routing_skip():
    finding = ComplianceFinding(
        finding_id="f1",
        dimension_id="s:1",
        dimension_label="Payment",
        status=ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT,
        severity=Severity.INFO,
        contract_section_id="5",
        metadata={
            "confidence": 0.95,
            "routing_audit": {
                "routing_confidence": 0.2,
                "evidence": {"reason": "low_routing_confidence"},
            },
            "ipc_reason_class": "routing_skip",
        },
    )
    calibrated = calibrate_finding_confidence(finding)
    assert float(calibrated.metadata["confidence"]) <= 0.35
