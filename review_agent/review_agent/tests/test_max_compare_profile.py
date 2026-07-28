"""Tests for REVIEW_COMPARE_PROFILE=max_compare (opt-in, default unchanged)."""

from __future__ import annotations

from review_agent.config import (
    ReviewSettings,
    _apply_max_compare_profile,
    build_runtime_settings_snapshot,
    get_settings,
    max_compare_knob_pack,
)


def test_default_profile_does_not_change_gates():
    base = ReviewSettings(review_compare_profile="default")
    applied = _apply_max_compare_profile(base)
    assert applied.obligation_compare_min_routing_confidence == 0.35
    assert applied.catalog_match_min_score == 0.25
    assert applied.evidence_min_score == 0.35
    assert applied.ipc3_catalog_marginal_compare_enabled is False
    assert applied.evidence_low_routing_min_conf_defer_enabled is False
    assert applied.compare_max_policy_hits == 3


def test_max_compare_profile_applies_knob_pack():
    base = ReviewSettings(review_compare_profile="max_compare")
    applied = _apply_max_compare_profile(base)
    pack = max_compare_knob_pack()
    for field, expected in pack.items():
        assert getattr(applied, field) == expected, field
    assert applied.compare_max_policy_hits == 5


def test_max_compare_explicit_env_wins(monkeypatch):
    monkeypatch.setenv("OBLIGATION_COMPARE_MIN_ROUTING_CONFIDENCE", "0.05")
    base = ReviewSettings(review_compare_profile="max_compare")
    applied = _apply_max_compare_profile(base)
    # Apply must skip this knob when env is set → leave base value untouched.
    assert applied.obligation_compare_min_routing_confidence == base.obligation_compare_min_routing_confidence
    assert applied.obligation_compare_min_routing_confidence != 0.15
    # Other knobs without env still apply.
    assert applied.catalog_match_min_score == 0.12
    assert applied.compare_max_policy_hits == 5


def test_max_compare_hits_env_wins(monkeypatch):
    monkeypatch.setenv("COMPARE_MAX_POLICY_HITS", "8")
    base = ReviewSettings(review_compare_profile="max_compare")
    applied = _apply_max_compare_profile(base)
    # Explicit env → profile must not force 5; leave ReviewSettings-resolved value.
    assert applied.compare_max_policy_hits == base.compare_max_policy_hits
    assert applied.compare_max_policy_hits != 5


def test_runtime_snapshot_includes_compare_profile():
    settings = _apply_max_compare_profile(
        ReviewSettings(review_compare_profile="max_compare")
    )
    snap = build_runtime_settings_snapshot(settings)
    assert snap["review_compare_profile"] == "max_compare"
    assert snap["obligation_compare_min_routing_confidence"] == 0.15
    assert snap["catalog_match_min_score"] == 0.12
    assert snap["compare_max_policy_hits"] == 5


def test_get_settings_default_unchanged(monkeypatch):
    monkeypatch.delenv("REVIEW_COMPARE_PROFILE", raising=False)
    monkeypatch.delenv("COMPARE_MAX_POLICY_HITS", raising=False)
    get_settings.cache_clear()
    settings = get_settings()
    assert settings.review_compare_profile == "default"
    assert settings.obligation_compare_min_routing_confidence == 0.35
    assert settings.compare_max_policy_hits == 3
