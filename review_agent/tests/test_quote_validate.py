"""Tests for quote validation helpers."""

from document_core.schemas.compliance import ComplianceStatus, Severity
from review_agent.schemas.compliance_llm import ComplianceLLMResult
from review_agent.services.quote_validate import (
    allows_empty_policy_quote,
    anchor_quote_in_haystack,
    quote_is_substring,
    truncate_section,
    validate_and_normalize_quotes,
)


def test_truncate_section_adds_marker():
    text = "word " * 5000
    out = truncate_section(text, max_chars=100)
    assert "truncated" in out


def test_invalid_quotes_downgraded():
    result = ComplianceLLMResult(
        status=ComplianceStatus.NON_COMPLIANT,
        severity=Severity.CRITICAL,
        contract_quote="not in text",
        policy_quote="also missing",
        rationale="Mismatch on liability cap requirements in the agreement.",
        confidence=0.9,
    )
    normalized = validate_and_normalize_quotes(
        result,
        contract_text="Contract limits liability to fees paid.",
        policy_text="Policy limits liability to twelve months fees.",
        preserve_non_compliant_on_quote_fail=False,
    )
    assert normalized.status == ComplianceStatus.INCONCLUSIVE


def test_nc_preserved_when_quote_fail_and_preserve_flag():
    result = ComplianceLLMResult(
        status=ComplianceStatus.NON_COMPLIANT,
        severity=Severity.CRITICAL,
        contract_quote="not in text",
        policy_quote="also missing",
        rationale="Mismatch on liability cap requirements in the agreement.",
        confidence=0.9,
    )
    normalized = validate_and_normalize_quotes(
        result,
        contract_text="Contract limits liability to fees paid.",
        policy_text="Policy limits liability to twelve months fees.",
        preserve_non_compliant_on_quote_fail=True,
    )
    assert normalized.status == ComplianceStatus.INCONCLUSIVE


def test_nc_preserved_when_policy_quote_fails_but_contract_grounded():
    result = ComplianceLLMResult(
        status=ComplianceStatus.NON_COMPLIANT,
        severity=Severity.CRITICAL,
        contract_quote="Contract limits liability to fees paid.",
        policy_quote="not in policy",
        rationale="Mismatch on liability cap requirements in the agreement.",
        confidence=0.9,
    )
    normalized = validate_and_normalize_quotes(
        result,
        contract_text="Contract limits liability to fees paid.",
        policy_text="Policy limits liability to twelve months fees.",
        preserve_non_compliant_on_quote_fail=True,
    )
    assert normalized.status == ComplianceStatus.NON_COMPLIANT
    assert "status preserved" in normalized.rationale


def test_anchor_paraphrased_quote_finds_verbatim_span():
    haystack = (
        "The Supplier's liability shall not exceed the fees paid "
        "in the preceding twelve (12) months of service."
    )
    candidate = (
        "liability shall not exceed the fees paid in the preceding "
        "twelve (12) months of service"
    )
    anchored = anchor_quote_in_haystack(candidate, haystack)
    assert anchored
    assert anchored in haystack


def test_validate_nc_kept_after_anchor():
    contract_text = (
        "The Supplier's liability shall not exceed the fees paid "
        "in the preceding three (3) months of service."
    )
    policy_text = "Liability cap must be no less than twelve (12) months of fees."
    result = ComplianceLLMResult(
        status=ComplianceStatus.NON_COMPLIANT,
        severity=Severity.CRITICAL,
        contract_quote=(
            "liability shall not exceed the fees paid in the preceding "
            "three (3) months of service"
        ),
        policy_quote="Liability cap must be no less than twelve (12) months of fees.",
        rationale="Contract cap is below policy minimum.",
        confidence=0.9,
    )
    normalized = validate_and_normalize_quotes(
        result,
        contract_text=contract_text,
        policy_text=policy_text,
    )
    assert normalized.status == ComplianceStatus.NON_COMPLIANT
    assert normalized.contract_quote in contract_text


def test_bullet_quote_matches_contract_text() -> None:
    contract_text = "Support and respect internationally proclaimed human rights"
    assert quote_is_substring(
        "• Support and respect internationally proclaimed human rights",
        contract_text,
    )


def test_compliant_empty_policy_quote_allowed_when_aligned() -> None:
    contract_text = "Is or becomes publicly available through no act or omission"
    result = ComplianceLLMResult(
        status=ComplianceStatus.COMPLIANT,
        severity=Severity.INFO,
        contract_quote="Is or becomes publicly available through no act or omission",
        policy_quote="",
        rationale="Contract aligns with the policy exclusion for public information.",
        confidence=0.9,
    )
    normalized = validate_and_normalize_quotes(
        result,
        contract_text=contract_text,
        policy_text="Sensitive Data means protected information.",
    )
    assert normalized.status == ComplianceStatus.COMPLIANT
    assert allows_empty_policy_quote(
        ComplianceStatus.COMPLIANT,
        normalized.rationale,
        contract_ok=True,
    )


def test_compliant_incorporation_keeps_status_when_policy_paraphrased() -> None:
    contract_text = (
        "The Supplier shall comply with Xecurify's Security Practices Policy "
        "as updated from time to time."
    )
    policy_text = "All vendors must follow the Security Practices Policy requirements."
    result = ComplianceLLMResult(
        status=ComplianceStatus.COMPLIANT,
        severity=Severity.INFO,
        contract_quote=(
            "The Supplier shall comply with Xecurify's Security Practices Policy "
            "as updated from time to time."
        ),
        policy_quote="vendors must follow Security Practices Policy",
        rationale="Contract explicitly incorporates Xecurify's Security Practices Policy.",
        confidence=0.9,
    )
    normalized = validate_and_normalize_quotes(
        result,
        contract_text=contract_text,
        policy_text=policy_text,
        anchor_enabled=False,
    )
    assert normalized.status == ComplianceStatus.COMPLIANT
    assert normalized.policy_quote == ""


def test_nc_still_downgraded_when_policy_quote_invalid() -> None:
    contract_text = "Liability is capped at three months fees."
    policy_text = "Liability cap must be at least twelve months of fees."
    result = ComplianceLLMResult(
        status=ComplianceStatus.NON_COMPLIANT,
        severity=Severity.CRITICAL,
        contract_quote="Liability is capped at three months fees.",
        policy_quote="twelve months minimum cap",
        rationale="Contract cap is below policy minimum.",
        confidence=0.9,
    )
    normalized = validate_and_normalize_quotes(
        result,
        contract_text=contract_text,
        policy_text=policy_text,
        preserve_non_compliant_on_quote_fail=False,
    )
    assert normalized.status == ComplianceStatus.INCONCLUSIVE


def test_g2c_populate_from_bound_section() -> None:
    from review_agent.services.quote_validate import populate_bound_policy_quote

    haystack = (
        "This Agreement sets forth general terms. "
        "Vendor shall notify Customer of any security incident within forty-eight (48) hours. "
        "Fees are due net thirty days."
    )
    result = populate_bound_policy_quote(
        status=ComplianceStatus.COMPLIANT,
        policy_quote="",
        policy_document_id="doc-1",
        policy_section_id="preamble",
        bound_policy_text=haystack,
        claim_text=(
            "Supplier must notify the Customer of a security incident promptly. "
            "Contract aligns with security incident notification timing."
        ),
        min_chars=12,
        prefer_chars=40,
    )
    assert result.populated is True
    assert len(result.quote) >= 12
    assert result.quote in haystack
    assert "security incident" in result.quote.lower()


def test_g2c_no_populate_without_section_id() -> None:
    from review_agent.services.quote_validate import populate_bound_policy_quote

    result = populate_bound_policy_quote(
        status=ComplianceStatus.COMPLIANT,
        policy_quote="",
        policy_document_id="doc-1",
        policy_section_id="",
        bound_policy_text="Vendor shall indemnify Customer against third-party claims.",
        claim_text="Indemnification obligation for third-party claims.",
    )
    assert result.populated is False
    assert result.quote == ""
    assert result.skip_reason == "missing_binding"


def test_g2c_bound_text_only_ignores_other_hits() -> None:
    """Caller must pass bound section only; helper never sees other hits."""
    from review_agent.services.quote_validate import populate_bound_policy_quote

    bound = (
        "Preamble: Vendor shall notify Customer of any security incident "
        "within forty-eight (48) hours of discovery."
    )
    other_hit = (
        "Liability: Vendor liability shall not exceed twelve months of fees paid."
    )
    result = populate_bound_policy_quote(
        status=ComplianceStatus.COMPLIANT,
        policy_quote="",
        policy_document_id="doc-1",
        policy_section_id="preamble",
        bound_policy_text=bound,
        claim_text="security incident notification within forty-eight hours",
    )
    assert result.populated is True
    assert result.quote in bound
    assert result.quote not in other_hit
    assert "liability" not in result.quote.lower()


def test_g2c_overlap_prefers_claim_relevant_sentence() -> None:
    from review_agent.services.quote_validate import populate_bound_policy_quote

    haystack = (
        "This document describes company background and history for vendors. "
        "Vendor must encrypt all Sensitive Data at rest using AES-256. "
        "Invoices are issued monthly in arrears."
    )
    result = populate_bound_policy_quote(
        status=ComplianceStatus.COMPLIANT,
        policy_quote="",
        policy_document_id="doc-1",
        policy_section_id="security",
        bound_policy_text=haystack,
        claim_text="Contract requires encryption of Sensitive Data at rest. Aligns with policy.",
    )
    assert result.populated is True
    assert "encrypt" in result.quote.lower() or "Sensitive Data" in result.quote
    assert "company background" not in result.quote.lower()


def test_g2c_short_haystack_no_populate() -> None:
    from review_agent.services.quote_validate import populate_bound_policy_quote

    result = populate_bound_policy_quote(
        status=ComplianceStatus.COMPLIANT,
        policy_quote="",
        policy_document_id="doc-1",
        policy_section_id="preamble",
        bound_policy_text="Short.",
        claim_text="security incident notification requirements apply here",
        min_chars=12,
    )
    assert result.populated is False
    assert result.skip_reason == "short_haystack"


def test_g2c_low_overlap_aborts() -> None:
    from review_agent.services.quote_validate import populate_bound_policy_quote

    haystack = (
        "This preamble introduces the parties and defined terms for the engagement. "
        "Nothing herein addresses unrelated shipping logistics schedules."
    )
    result = populate_bound_policy_quote(
        status=ComplianceStatus.COMPLIANT,
        policy_quote="",
        policy_document_id="doc-1",
        policy_section_id="preamble",
        bound_policy_text=haystack,
        claim_text="Indemnification for patent infringement claims by third parties.",
        min_token_overlap=2,
    )
    assert result.populated is False
    assert result.skip_reason == "low_overlap"


def test_g2c_merge_sets_populated_metadata() -> None:
    from review_agent.schemas.section_compare import SectionCompareItem
    from review_agent.services.section_merge import section_items_to_findings

    items = [
        SectionCompareItem(
            section_id="s1",
            policy_document_id="11111111-1111-1111-1111-111111111111",
            policy_section_id="preamble",
            status=ComplianceStatus.COMPLIANT,
            severity=Severity.INFO,
            contract_quote="Supplier shall notify of security incidents promptly.",
            policy_quote=(
                "Vendor shall notify Customer of any security incident "
                "within forty-eight (48) hours."
            ),
            rationale="Contract aligns with security incident notification timing.",
            policy_quote_populated=True,
        )
    ]
    findings = section_items_to_findings(items, dedupe=False)
    assert findings[0].metadata.get("policy_quote_populated") is True
    # Contract quote present → compare-validated flag allowed; grounding still verifies policy.
    assert findings[0].metadata.get("quote_validated_at_compare") is True
