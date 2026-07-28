"""H2 — policy_quote topic guard (default OFF)."""

from __future__ import annotations

from document_core.schemas.compliance import (
    ComplianceFinding,
    ComplianceStatus,
    Severity,
)
from review_agent.config import ReviewSettings
from review_agent.services.policy_quote_topic_guard import (
    apply_policy_quote_topic_guard,
    apply_policy_quote_topic_guard_stats,
    policy_quote_topic_mismatch,
)


_MARKETING_PQ = (
    "Here at Atlassian, our goal is to help you and your team do the best work "
    "of your lives, every day. To do this, we need to keep our products and "
    "services running smoothly, quickly, and without distraction."
)

_INDEMNITY_CQ = (
    "15.1. IP Indemnification . Atlassian must: (a) defend Customer from and "
    "against any third-party claim to the extent alleging that the Products, "
    "when used by Customer"
)

_DMCA_PQ = (
    "If you believe that any content in our Services violates your copyright, "
    "you should notify Atlassian's copyright agent in writing pursuant to the "
    "Digital Millennium Copyright Act (“ DMCA ”), 17 U.S.C. § 512(c)(3). If you"
)

_NOTICES_CQ = (
    "Notices to Atlassian must be provided according to the details provided "
    "at https://www.atlassian.com/legal#how-do-i-provide-legal-notices-to-atlassian"
)

_DSR_PQ = (
    "Processing, Atlassian must provide reasonable and timely assistance to "
    "Customer to enable Customer to respond to requests for exercising a "
    "data subject’s"
)

_ACCESS_PQ = (
    "Customer must not (and must not permit anyone else to): (a) install, "
    "access or attempt to access, configure or use any Commercial Component "
    "(including any APIs, tools, databases or other aspects of any Commercial "
    "Component"
)

_GENERAL_CQ = (
    "Customer may choose to use the Products with third-party platforms, apps, "
    "add-ons, services or products, including offerings made available through "
    "the Atlassian Marketplace"
)


def _finding(
    *,
    status: ComplianceStatus = ComplianceStatus.COMPLIANT,
    dimension_label: str = "indemnification",
    policy_quote: str = "",
    contract_quote: str = "",
    rationale: str = "test",
    source: str = "obligation_compare",
    grounded: bool = True,
) -> ComplianceFinding:
    return ComplianceFinding(
        finding_id="h2-test",
        dimension_id="s:o:p",
        dimension_label=dimension_label,
        status=status,
        severity=Severity.IMPORTANT,
        contract_quote=contract_quote,
        policy_quote=policy_quote,
        contract_section_id="15",
        rationale=rationale,
        grounded=grounded,
        metadata={"source": source, "obligation_id": "15-o0"},
    )


def test_config_default_off():
    assert (
        ReviewSettings.model_fields[
            "obligation_policy_quote_topic_guard_enabled"
        ].default
        is False
    )
    assert (
        ReviewSettings.model_fields[
            "obligation_policy_quote_topic_guard_counter_only"
        ].default
        is False
    )


def test_indemnity_marketing_compliant_downgrades_to_inc():
    f = _finding(
        dimension_label="indemnification",
        policy_quote=_MARKETING_PQ,
        contract_quote=_INDEMNITY_CQ,
    )
    out, stats = apply_policy_quote_topic_guard([f], counter_only=False)
    assert stats["h2_policy_quote_topic_detected"] == 1
    assert stats["h2_policy_quote_topic_downgraded"] == 1
    assert out[0].status == ComplianceStatus.INCONCLUSIVE
    assert out[0].policy_quote == _MARKETING_PQ  # keep quotes
    assert out[0].contract_quote == _INDEMNITY_CQ
    assert out[0].grounded is False
    assert out[0].metadata["h2_policy_quote_topic_fail"] is True
    assert "marketing_policy_quote" in out[0].metadata["h2_fail_reasons"]
    assert out[0].metadata["prior_status"] == "COMPLIANT"


def test_notices_dmca_suspect_downgrades():
    f = _finding(
        dimension_label="notices",
        policy_quote=_DMCA_PQ,
        contract_quote=_NOTICES_CQ,
        rationale="Notices under section 20.5",
    )
    mismatch, reasons, family = policy_quote_topic_mismatch(f)
    assert family == "notices"
    assert mismatch is True
    assert "dmca_quote_for_general_notices_duty" in reasons
    out, _ = apply_policy_quote_topic_guard([f])
    assert out[0].status == ComplianceStatus.INCONCLUSIVE


def test_dsr_assistance_true_rescue_untouched():
    f = _finding(
        status=ComplianceStatus.INCONCLUSIVE,
        dimension_label="Assistance with Data Subject Rights",
        policy_quote=_DSR_PQ,
        contract_quote="",
        source="obligation_compare",
    )
    # INC is out of scope even if source matches
    mismatch, _, family = policy_quote_topic_mismatch(f)
    assert family == "data_subject"
    assert mismatch is False

    # Even COMPLIANT with good DSR quote must pass
    f_c = _finding(
        status=ComplianceStatus.COMPLIANT,
        dimension_label="Assistance with Data Subject Rights",
        policy_quote=_DSR_PQ,
        contract_quote="",
    )
    mismatch_c, _, _ = policy_quote_topic_mismatch(f_c)
    assert mismatch_c is False
    out, stats = apply_policy_quote_topic_guard([f_c])
    assert stats["h2_policy_quote_topic_downgraded"] == 0
    assert out[0].status == ComplianceStatus.COMPLIANT


def test_general_non_marketing_left_alone():
    """v1: 7-o0-style general + access text without marketing stays C."""
    f = _finding(
        dimension_label="general",
        policy_quote=_ACCESS_PQ,
        contract_quote=_GENERAL_CQ,
    )
    mismatch, _, family = policy_quote_topic_mismatch(f)
    assert family == "general"
    assert mismatch is False
    out, stats = apply_policy_quote_topic_guard([f])
    assert stats["h2_policy_quote_topic_downgraded"] == 0
    assert out[0].status == ComplianceStatus.COMPLIANT


def test_disabled_is_noop():
    f = _finding(
        dimension_label="indemnification",
        policy_quote=_MARKETING_PQ,
        contract_quote=_INDEMNITY_CQ,
    )
    out, stats = apply_policy_quote_topic_guard_stats(
        [f], enabled=False, counter_only=False
    )
    assert stats["h2_policy_quote_topic_detected"] == 0
    assert out[0].status == ComplianceStatus.COMPLIANT


def test_counter_only_detects_no_downgrade():
    f = _finding(
        dimension_label="indemnification",
        policy_quote=_MARKETING_PQ,
        contract_quote=_INDEMNITY_CQ,
    )
    out, stats = apply_policy_quote_topic_guard([f], counter_only=True)
    assert stats["h2_policy_quote_topic_detected"] == 1
    assert stats["h2_policy_quote_topic_downgraded"] == 0
    assert stats["h2_policy_quote_topic_counter_only_hits"] == 1
    assert out[0].status == ComplianceStatus.COMPLIANT


def test_empty_policy_quote_on_compliant_fails():
    f = _finding(
        dimension_label="indemnification",
        policy_quote="",
        contract_quote=_INDEMNITY_CQ,
    )
    out, stats = apply_policy_quote_topic_guard([f])
    assert stats["h2_policy_quote_topic_downgraded"] == 1
    assert out[0].status == ComplianceStatus.INCONCLUSIVE
    assert "empty_policy_quote" in out[0].metadata["h2_fail_reasons"]


def test_section_first_source_skipped():
    f = _finding(
        dimension_label="indemnification",
        policy_quote=_MARKETING_PQ,
        contract_quote=_INDEMNITY_CQ,
        source="section_first_final",
    )
    mismatch, _, _ = policy_quote_topic_mismatch(f)
    assert mismatch is False
