"""Tests for temporal law selection."""

from __future__ import annotations

from deep_research_from_scratch.temporal.law_selector import (
    extract_event_date,
    select_applicable_law,
)
from deep_research_from_scratch.validation.models import ResolvedEntity


def test_pune_porsche_applies_ipc_not_bns():
    resolved = ResolvedEntity(
        entity="Pune Porsche crash case",
        temporal_hint="2024-05",
        entity_type="case",
        domain="criminal",
    )
    event = extract_event_date("", "Pune Porsche May 2024", resolved)
    laws = select_applicable_law(event, "criminal")
    assert "IPC" in laws.applicable_statutes
    assert "BNS" in laws.excluded_statutes


def test_post_reform_applies_bns():
    laws = select_applicable_law("2024-08", "criminal")
    assert "BNS" in laws.applicable_statutes
    assert "IPC" in laws.excluded_statutes
