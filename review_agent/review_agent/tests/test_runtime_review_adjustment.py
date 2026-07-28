"""Tests for runtime review posture adjustments (PCOV-1)."""

from __future__ import annotations

from review_agent.config import ReviewSettings
from review_agent.services.runtime_review_adjustment import (
    apply_runtime_review_adjustments,
    estimate_reviewable_section_count,
)


def test_estimate_reviewable_section_count_from_numbered_contract():
    text = (
        "1. Payment Terms\n"
        "Vendor shall invoice monthly and Client shall pay within thirty days.\n\n"
        "2. Confidentiality\n"
        "Each party must protect confidential information using reasonable measures.\n"
    )
    count = estimate_reviewable_section_count(text, min_section_chars=20)
    assert count == 2


def test_apply_runtime_auto_serial_on_large_contract():
    settings = ReviewSettings(
        review_pipeline_mode="parallel_hybrid",
        section_compare_concurrency=2,
        max_obligations_per_review=200,
        runtime_auto_serial_section_threshold=12,
        runtime_large_contract_obligation_cap_sections=15,
        runtime_large_contract_obligation_cap=80,
    )
    adjusted, warnings = apply_runtime_review_adjustments(settings, reviewable_sections=21)
    assert adjusted.review_pipeline_mode == "serial"
    assert adjusted.section_compare_concurrency == 1
    assert adjusted.max_obligations_per_review == 80
    assert any("runtime:auto_serial" in w for w in warnings)
    assert any("runtime:obligation_cap" in w for w in warnings)


def test_apply_runtime_no_change_below_threshold():
    settings = ReviewSettings(review_pipeline_mode="parallel_hybrid")
    adjusted, warnings = apply_runtime_review_adjustments(settings, reviewable_sections=8)
    assert adjusted is settings
    assert warnings == []


def test_staging_threshold_24_keeps_parallel_at_20_sections():
    """W2 staging: threshold 24 must not auto-serial a 20-section Atlassian-sized contract."""
    settings = ReviewSettings(
        review_pipeline_mode="parallel_hybrid",
        section_compare_concurrency=2,
        runtime_auto_serial_section_threshold=24,
        runtime_large_contract_obligation_cap_sections=15,
        runtime_large_contract_obligation_cap=80,
        max_obligations_per_review=200,
    )
    adjusted, warnings = apply_runtime_review_adjustments(settings, reviewable_sections=20)
    # Early return below auto-serial threshold — no serial downshift and no cap side-effects.
    assert adjusted is settings
    assert adjusted.review_pipeline_mode == "parallel_hybrid"
    assert adjusted.section_compare_concurrency == 2
    assert warnings == []
