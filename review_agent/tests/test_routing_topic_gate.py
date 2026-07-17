"""W5b-2 Slice-0 routing topic gate units."""

from __future__ import annotations

from review_agent.services.routing_topic_gate import (
    evaluate_topic_gate,
    is_off_topic,
    is_positive_topic_match,
)


def test_privacy_x_privacy_title_match():
    result = evaluate_topic_gate(
        obligation_text="Process personal data under GDPR",
        candidate_titles=["Privacy Policy"],
    )
    assert result.reason == "domain_overlap"
    assert result.match is True
    assert is_positive_topic_match(result)
    assert not is_off_topic(result)


def test_payment_x_privacy_mismatch():
    result = evaluate_topic_gate(
        obligation_text="Customer shall pay all invoices within 30 days",
        candidate_titles=["Privacy Policy", "Data Privacy & Protection Policy"],
    )
    assert result.reason == "domain_mismatch"
    assert result.match is False
    assert is_off_topic(result)
    assert not is_positive_topic_match(result)


def test_confidentiality_x_privacy_mismatch():
    """DA P2 — confidentiality titles must not treat bare privacy as a match."""
    result = evaluate_topic_gate(
        obligation_text="Keep all confidential information secret under this NDA",
        candidate_titles=["Privacy Policy"],
    )
    assert result.reason == "domain_mismatch"
    assert is_off_topic(result)


def test_confidentiality_x_confidential_title_match():
    result = evaluate_topic_gate(
        obligation_text="Protect confidential information",
        candidate_titles=["ENTERPRISE VENDOR PLAYBOOK — Confidentiality"],
    )
    assert result.reason == "domain_overlap"
    assert is_positive_topic_match(result)


def test_payment_x_vendor_mgmt_only_mismatch():
    """Bare vendor/playbook title is not enough for payment domain."""
    result = evaluate_topic_gate(
        obligation_text="Payment of fees and invoices",
        candidate_titles=["Vendor Management Policy (Mini)"],
    )
    assert result.reason == "domain_mismatch"


def test_payment_x_procurement_title_match():
    result = evaluate_topic_gate(
        obligation_text="Payment of subscription fees",
        candidate_titles=["Procurement and Payment Guidelines"],
    )
    assert result.reason == "domain_overlap"


def test_empty_domains_no_domain_signal():
    result = evaluate_topic_gate(
        obligation_text="The parties agree to cooperate in good faith",
        candidate_titles=["Privacy Policy"],
    )
    assert result.reason == "no_domain_signal"
    assert result.match is False
    assert not is_off_topic(result)
    assert not is_positive_topic_match(result)


def test_no_candidates():
    result = evaluate_topic_gate(
        obligation_text="Payment of invoices",
        candidate_titles=[],
    )
    assert result.reason == "no_candidates"
    assert result.match is False


def test_liability_x_mdsa_match():
    result = evaluate_topic_gate(
        obligation_text="Limitation of liability and indemnification",
        candidate_titles=["LIMITATION OF LIABILITY — MICROSOFT MDSA"],
    )
    assert result.reason == "domain_overlap"
