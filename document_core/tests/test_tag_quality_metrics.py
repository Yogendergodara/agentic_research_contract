"""Tests for per-section tag quality metrics (IDX-ACCURACY)."""

from __future__ import annotations

from document_core.services.document_tag_priors import assess_policy_tag_quality
from document_core.services.tag_quality_metrics import (
    compute_tag_quality_metrics,
    tag_quality_warnings,
)


def test_union_specific_hides_broad_only_sections() -> None:
    """Document union can pass while most sections are broad-only — metrics must catch."""
    sections = [
        ["access_control", "ip"],
        ["compliance"],
        ["compliance"],
        ["security"],
        ["compliance", "security"],
    ]
    metrics = compute_tag_quality_metrics(sections)
    assert metrics.section_count == 5
    assert metrics.broad_only_section_count == 4
    assert metrics.broad_only_section_pct == 0.8

    warnings = assess_policy_tag_quality(
        document_title="Atlassian Acceptable Use Policy",
        section_categories=sections,
        tagger="llm",
        document_union=["access_control", "ip", "compliance", "security"],
    )
    assert not any("weak_tags" in w for w in warnings)
    assert any(w.startswith("broad_only_sections:") for w in warnings)


def test_uniform_stamp_detected() -> None:
    sections = [["compliance", "security"]] * 5 + [["access_control"]]
    metrics = compute_tag_quality_metrics(sections, uniform_stamp_threshold=0.8)
    assert metrics.uniform_stamp is True
    warnings = tag_quality_warnings(metrics, document_title="Test Policy")
    assert any(w.startswith("over_stamp:") for w in warnings)


def test_healthy_distribution_no_warnings() -> None:
    sections = [
        ["access_control"],
        ["ip", "trademark"],
        ["incident_reporting"],
        ["compliance"],
    ]
    metrics = compute_tag_quality_metrics(sections)
    assert metrics.broad_only_section_count == 1
    assert metrics.broad_only_section_pct == 0.25
    warnings = tag_quality_warnings(
        metrics,
        document_title="Atlassian Acceptable Use Policy",
        max_broad_only_section_pct=0.35,
    )
    assert not warnings
