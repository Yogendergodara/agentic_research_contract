"""Tests for IPC catalog-gap policy recommendations (PCOV-4)."""

from __future__ import annotations

from review_agent.services.catalog_gap_recommendations import (
    format_policy_recommendation_suffix,
    policy_recommendations_for_categories,
)


def test_payment_category_recommends_finance_policy():
    recs = policy_recommendations_for_categories(["payment"])
    assert "Finance / Payment Terms Policy" in recs


def test_force_majeure_title_recommends_bcp():
    recs = policy_recommendations_for_categories(["general"], section_title="12. Force Majeure")
    assert "Business Continuity / Force Majeure Policy" in recs


def test_format_recommendation_suffix():
    suffix = format_policy_recommendation_suffix(["Finance / Payment Terms Policy"])
    assert "Recommended policy additions" in suffix
    assert "Finance" in suffix
