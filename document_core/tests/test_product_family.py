"""Tests for product_family resolve + allow-set (deterministic, all tenants)."""

from __future__ import annotations

from document_core.services.product_family import (
    allowed_families_for_text,
    is_product_family_incompatible,
    normalize_product_family,
    resolve_product_family,
    resolve_product_family_fallback,
)


def test_fallback_multi_tenant_titles():
    assert resolve_product_family_fallback("Acme AI Terms") == "ai"
    assert resolve_product_family_fallback("Contoso Government Amendment") == "government"
    assert resolve_product_family_fallback("Atlassian Advisory Services Policy") == "advisory"
    assert resolve_product_family_fallback("Vendor Third-Party Code Policy") == "third_party"
    assert resolve_product_family_fallback("Acme Data Processing Addendum") == "platform"
    assert resolve_product_family_fallback("Customer Agreement") == "core"
    assert resolve_product_family_fallback("Random Internal Memo") == "unknown"


def test_normalize_clamps_llm_junk():
    assert normalize_product_family("not-a-family") == "unknown"
    assert normalize_product_family("ai") == "ai"
    assert normalize_product_family("GOVERNMENT") == "government"
    assert normalize_product_family("") == "unknown"


def test_resolve_prefers_stamped_metadata():
    assert (
        resolve_product_family(
            document_title="Something Odd",
            metadata={"product_family": "advisory"},
        )
        == "advisory"
    )


def test_resolve_uses_llm_then_fallback():
    assert (
        resolve_product_family(document_title="Weird Title", llm_value="ai") == "ai"
    )
    assert (
        resolve_product_family(document_title="Acme AI Terms", llm_value="bogus") == "ai"
    )


def test_allow_set_section_local():
    allow = allowed_families_for_text(
        title="8. Support and Advisory Services",
        body="Atlassian will provide Advisory Services as described.",
    )
    assert "advisory" in allow
    assert "ai" not in allow


def test_incompatible_only_restricted_outside_allow():
    allow = allowed_families_for_text(title="Limitation of Liability", body="")
    assert is_product_family_incompatible("ai", allow)
    assert not is_product_family_incompatible("platform", allow)
    assert not is_product_family_incompatible("unknown", allow)
    allow_ai = allowed_families_for_text(title="AI Offerings", body="subject to AI Terms")
    assert not is_product_family_incompatible("ai", allow_ai)
