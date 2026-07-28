"""Tests for C1 quote-label topic guard (default OFF)."""

from __future__ import annotations

from document_core.schemas.compliance import ComplianceStatus, Severity
from review_agent.config import ReviewSettings
from review_agent.schemas.section_compare import SectionCompareItem
from review_agent.services.grounding_metrics import is_cite_ungrounded, is_ipc_no_cite
from review_agent.services.quote_label_topic_guard import (
    apply_quote_label_topic_guard,
    apply_quote_label_topic_guard_stats,
    quote_label_topic_mismatch,
)
from review_agent.services.section_category_lexical import infer_categories_from_text
from review_agent.services.section_merge import section_items_to_findings


def _ssa_like_item(**overrides) -> SectionCompareItem:
    base = dict(
        section_id="8",
        dimension_label="Mutual Confidentiality Obligations",
        status=ComplianceStatus.NON_COMPLIANT,
        severity=Severity.IMPORTANT,
        contract_quote=(
            "This Agreement shall be governed by the laws of India. "
            "Disputes shall be resolved by arbitration seated in Pune, Maharashtra."
        ),
        policy_quote=(
            "Vendor agreements shall include mutual confidentiality obligations "
            "covering non-public information shared between the parties."
        ),
        rationale=(
            "The contract quote does not include any confidentiality obligations, "
            "mutual or otherwise, as required by the policy."
        ),
        confidence=0.8,
    )
    base.update(overrides)
    return SectionCompareItem(**base)


def test_infer_ssa_quote_gets_governing_law():
    cats = infer_categories_from_text(
        "This Agreement shall be governed by the laws of India. "
        "Disputes shall be resolved by arbitration seated in Pune."
    )
    assert "governing_law" in cats


def test_ssa_like_mismatch_detected():
    assert quote_label_topic_mismatch(_ssa_like_item()) is True


def test_aligned_confidentiality_not_mismatch():
    item = _ssa_like_item(
        contract_quote=(
            "Each party shall keep confidential all non-public information "
            "received from the other party."
        ),
        rationale="Contract confidentiality obligations align with policy mutual CI terms.",
    )
    assert quote_label_topic_mismatch(item) is False


def test_broad_only_quote_no_false_positive():
    item = _ssa_like_item(
        contract_quote="The parties agree to comply with applicable security controls.",
        dimension_label="General Compliance",
        rationale="Security controls are referenced at a high level only.",
    )
    # security is BROAD — should not fire specific-vs-specific mismatch
    assert quote_label_topic_mismatch(item) is False


def test_counter_only_detects_without_downgrade():
    items, stats = apply_quote_label_topic_guard([_ssa_like_item()], counter_only=True)
    assert stats["quote_label_topic_mismatch_detected"] == 1
    assert stats["quote_label_topic_mismatch_downgraded"] == 0
    assert items[0].status == ComplianceStatus.NON_COMPLIANT
    assert items[0].contract_quote


def test_fail_closed_ipc_clears_quotes_and_cite_ung():
    items, stats = apply_quote_label_topic_guard([_ssa_like_item()], counter_only=False)
    assert stats["quote_label_topic_mismatch_downgraded"] == 1
    out = items[0]
    assert out.status == ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT
    assert out.severity == Severity.INFO
    assert out.contract_quote == ""
    assert out.policy_quote == ""
    assert "Quote-label topic mismatch" in out.rationale

    findings = section_items_to_findings([out], dedupe=False)
    assert len(findings) == 1
    f = findings[0]
    assert is_ipc_no_cite(f) is True
    assert is_cite_ungrounded(f) is False


def test_flag_off_noop():
    items, stats = apply_quote_label_topic_guard_stats(
        [_ssa_like_item()],
        enabled=False,
        counter_only=False,
    )
    assert stats["quote_label_topic_mismatch_detected"] == 0
    assert items[0].status == ComplianceStatus.NON_COMPLIANT


def test_c1_c2_flags_default_on_after_full4_gate():
    """C1+C2 full-4 PASS 2026-07-20 — defaults ON; kill via env=false."""
    assert (
        ReviewSettings.model_fields["compare_quote_label_topic_guard_enabled"].default
        is True
    )
    assert (
        ReviewSettings.model_fields["compare_quote_label_topic_counter_only"].default
        is False
    )
    assert (
        ReviewSettings.model_fields["compare_quote_label_topic_guard_on_findings"].default
        is True
    )
    assert ReviewSettings.model_fields["guard_fail_cite_strip_enabled"].default is True


def test_absence_claim_on_gov_law_must_detect():
    """Must-fail class: absence confidentiality claim on gov-law quote."""
    item = _ssa_like_item(
        status=ComplianceStatus.INCONCLUSIVE,
        rationale=(
            "The rationale introduces that the contract does not include any "
            "confidentiality obligations."
        ),
    )
    assert quote_label_topic_mismatch(item) is True


def test_c1_extend_findings_path_ssa_like():
    from document_core.schemas.compliance import ComplianceFinding
    from review_agent.services.quote_label_topic_guard import (
        apply_quote_label_topic_guard_to_findings,
    )

    finding = ComplianceFinding(
        finding_id="f1",
        dimension_id="8:final",
        dimension_label="Mutual Confidentiality Obligations",
        status=ComplianceStatus.NON_COMPLIANT,
        severity=Severity.IMPORTANT,
        contract_section_id="8",
        contract_quote=(
            "This Agreement shall be governed by the laws of India. "
            "Disputes shall be resolved by arbitration seated in Pune, Maharashtra."
        ),
        policy_quote="Vendor agreements shall include mutual confidentiality obligations.",
        rationale=(
            "The contract section does not include any confidentiality obligations, "
            "let alone mutual ones."
        ),
        grounded=True,
        metadata={"source": "section_first_final"},
    )
    out, stats = apply_quote_label_topic_guard_to_findings([finding], counter_only=False)
    assert stats["quote_label_topic_mismatch_findings_downgraded"] == 1
    assert out[0].status == ComplianceStatus.INSUFFICIENT_POLICY_CONTEXT
    assert out[0].contract_quote == ""
    assert out[0].metadata.get("grounding_skip_reason") == "ipc_no_quote_claim"
    assert is_cite_ungrounded(out[0]) is False
    assert is_ipc_no_cite(out[0]) is True
