"""Phase 5 P1-9 — startup warning when obligation routing on without allowlist."""

from __future__ import annotations

import review_agent.config as config_mod
from review_agent.config import ReviewSettings, get_settings


def test_routing_allowlist_warning_logged_when_enabled_without_allowlist(caplog):
    config_mod._routing_allowlist_warned = False
    get_settings.cache_clear()
    caplog.set_level("WARNING")

    config_mod._maybe_warn_obligation_routing_allowlist(
        ReviewSettings(
            obligation_routing_enabled=True,
            obligation_routing_tenant_allowlist="",
        )
    )

    assert any("OBLIGATION_ROUTING_ENABLED=true" in record.message for record in caplog.records)
    assert any("advisory E2" in record.message for record in caplog.records)


def test_routing_allowlist_warning_not_logged_when_disabled(caplog):
    config_mod._routing_allowlist_warned = False
    caplog.set_level("WARNING")

    config_mod._maybe_warn_obligation_routing_allowlist(
        ReviewSettings(
            obligation_routing_enabled=False,
            obligation_routing_tenant_allowlist="",
        )
    )

    assert not any("OBLIGATION_ROUTING_ENABLED=true" in record.message for record in caplog.records)


def test_routing_allowlist_warning_not_logged_when_allowlist_set(caplog):
    config_mod._routing_allowlist_warned = False
    caplog.set_level("WARNING")

    config_mod._maybe_warn_obligation_routing_allowlist(
        ReviewSettings(
            obligation_routing_enabled=True,
            obligation_routing_tenant_allowlist="e2e-demo",
        )
    )

    assert not any("OBLIGATION_ROUTING_ENABLED=true" in record.message for record in caplog.records)
