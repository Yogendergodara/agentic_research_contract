"""Phase 2 review timeout resolution."""

import json

import pytest

from review_agent.config import ReviewSettings
from review_agent.services.review_timeout import resolve_review_timeout_seconds


def test_resolve_default_timeout():
    settings = ReviewSettings(review_agent_timeout_seconds=600.0)
    assert resolve_review_timeout_seconds(settings=settings, tenant_id="demo", context_seconds=None) == 600.0


def test_resolve_disabled_when_zero():
    settings = ReviewSettings(review_agent_timeout_seconds=0.0)
    assert resolve_review_timeout_seconds(settings=settings, tenant_id="demo", context_seconds=None) is None


def test_context_override_wins():
    settings = ReviewSettings(review_agent_timeout_seconds=600.0)
    assert (
        resolve_review_timeout_seconds(
            settings=settings,
            tenant_id="demo",
            context_seconds=1200.0,
        )
        == 1200.0
    )


def test_tenant_map_override():
    settings = ReviewSettings(
        review_agent_timeout_seconds=600.0,
        review_timeout_by_tenant_json=json.dumps({"acme": 1800}),
    )
    assert (
        resolve_review_timeout_seconds(
            settings=settings,
            tenant_id="acme",
            context_seconds=None,
        )
        == 1800.0
    )


def test_context_wins_over_tenant_map():
    settings = ReviewSettings(
        review_agent_timeout_seconds=600.0,
        review_timeout_by_tenant_json=json.dumps({"acme": 1800}),
    )
    assert (
        resolve_review_timeout_seconds(
            settings=settings,
            tenant_id="acme",
            context_seconds=900.0,
        )
        == 900.0
    )


def test_clamp_to_max_cap():
    settings = ReviewSettings(
        review_agent_timeout_seconds=600.0,
        review_agent_timeout_max_seconds=3600.0,
    )
    assert (
        resolve_review_timeout_seconds(
            settings=settings,
            tenant_id="demo",
            context_seconds=99999.0,
        )
        == 3600.0
    )
