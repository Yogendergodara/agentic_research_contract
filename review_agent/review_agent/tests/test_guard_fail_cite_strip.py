"""Tests for C2 redesign — guard-fail cite strip (default OFF)."""

from __future__ import annotations

from document_core.schemas.compliance import ComplianceFinding, ComplianceStatus, Severity
from review_agent.config import ReviewSettings
from review_agent.services.grounding_metrics import is_cite_ungrounded, is_ipc_no_cite
from review_agent.services.guard_fail_cite_strip import (
    parse_guard_fail_cite_strip_sources,
    should_strip_guard_fail_cite,
    strip_guard_fail_to_ipc_no_cite,
)
from review_agent.services.guard_pass import _downgrade_finding


def _playbook_finding(**overrides) -> ComplianceFinding:
    base = ComplianceFinding(
        finding_id="xec-8",
        dimension_id="8:eq",
        dimension_label="Equitable Relief for Breach Compliance",
        status=ComplianceStatus.NON_COMPLIANT,
        severity=Severity.IMPORTANT,
        contract_section_id="8",
        contract_quote=(
            "The Receiving Party acknowledges that any breach or threatened breach "
            "of this Agreement may cause irreparable harm."
        ),
        policy_quote="Data access logs reviewed after departure.",
        rationale="Contract equitable relief aligns with policy accountability.",
        grounded=True,
        metadata={
            "source": "playbook_compare",
            "quote_validated_at_compare": True,
        },
    )
    return base.model_copy(update=overrides)


def test_c2_flags_default_on_after_full4_gate():
    assert ReviewSettings.model_fields["guard_fail_cite_strip_enabled"].default is True
    default_sources = ReviewSettings.model_fields["guard_fail_cite_strip_sources"].default
    assert "playbook_compare" in parse_guard_fail_cite_strip_sources(str(default_sources))


def test_should_strip_only_allowlisted_sources():
    f = _playbook_finding()
    assert should_strip_guard_fail_cite(f, enabled=True) is True
    other = _playbook_finding(metadata={"source": "section_first_final", "quote_validated_at_compare": True})
    assert should_strip_guard_fail_cite(other, enabled=True) is False
    assert should_strip_guard_fail_cite(f, enabled=False) is False


def test_strip_leaves_cite_ung():
    out = strip_guard_fail_to_ipc_no_cite(_playbook_finding(), reason="mismatch")
    assert out.status == ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT
    assert out.contract_quote == ""
    assert out.policy_quote == ""
    assert out.metadata.get("unsupported_cite_stripped_to_ipc") is True
    assert out.metadata.get("guard_failed") is True
    assert is_ipc_no_cite(out) is True
    assert is_cite_ungrounded(out) is False


def test_downgrade_strips_when_flag_on():
    settings = ReviewSettings(guard_fail_cite_strip_enabled=True)
    out = _downgrade_finding(_playbook_finding(), reason="guard mismatch", settings=settings)
    assert out.status == ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT
    assert is_cite_ungrounded(out) is False


def test_downgrade_inconclusive_when_flag_off():
    settings = ReviewSettings(guard_fail_cite_strip_enabled=False)
    out = _downgrade_finding(_playbook_finding(), reason="guard mismatch", settings=settings)
    assert out.status == ComplianceStatus.INCONCLUSIVE
    assert out.contract_quote
    assert is_cite_ungrounded(out) is True


def test_obligation_source_in_default_allowlist():
    f = _playbook_finding(
        metadata={
            "source": "obligation_compare",
            "quote_validated_at_compare": True,
        }
    )
    settings = ReviewSettings(guard_fail_cite_strip_enabled=True)
    out = _downgrade_finding(f, reason="family mismatch", settings=settings)
    assert is_cite_ungrounded(out) is False
    assert out.metadata.get("unsupported_cite_stripped_to_ipc") is True
