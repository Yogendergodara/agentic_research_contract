"""Tests for cross-case contamination guard."""

from __future__ import annotations

from research_agent.source_registry import RetrievedSource
from research_agent.validation.contamination import filter_contaminated_sources
from research_agent.validation.models import ResolvedEntity


def test_contamination_drops_puttaswamy_for_ram_rahim():
    resolved = ResolvedEntity(
        entity="Gurmeet Ram Rahim Singh",
        aliases=["Ram Rahim"],
        entity_type="person",
        confidence=95,
    )
    sources = [
        RetrievedSource(
            url="https://example.com/p",
            title="Puttaswamy v Union of India",
            excerpt="Right to privacy judgment.",
            fetched=True,
        ),
        RetrievedSource(
            url="https://example.com/r",
            title="Ram Rahim conviction",
            excerpt="Gurmeet Ram Rahim sentenced.",
            fetched=True,
        ),
    ]
    clean, dropped = filter_contaminated_sources(sources, resolved, "Ram Rahim case")
    assert dropped == 1
    assert len(clean) == 1
    assert "Ram Rahim" in clean[0].title
