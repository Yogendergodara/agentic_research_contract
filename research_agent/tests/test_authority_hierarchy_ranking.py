"""Tests for 9-tier authority hierarchy ranking."""

from deep_research_from_scratch.authority_hierarchy import (
    AuthorityTier,
    classify_authority_tier,
    rank_sources_by_authority,
)
from deep_research_from_scratch.source_registry import RetrievedSource


def test_constitution_bench_ranks_above_ordinary_sc():
    constitution = RetrievedSource(
        url="https://indiankanoon.org/doc/1/",
        title="Kesavananda Bharati v State of Kerala",
        excerpt="Supreme Court Constitution Bench of 13 judges held basic structure doctrine",
        fetched=True,
    )
    ordinary_sc = RetrievedSource(
        url="https://indiankanoon.org/doc/2/",
        title="Random SC Case",
        excerpt="Supreme Court of India held",
        fetched=True,
    )
    hc = RetrievedSource(
        url="https://delhihighcourt.nic.in/judgment/1",
        title="Delhi HC judgment",
        excerpt="High Court held",
        fetched=True,
    )
    ranked = rank_sources_by_authority([hc, ordinary_sc, constitution])
    assert classify_authority_tier(
        constitution.url, constitution.title, constitution.excerpt, True
    ) == AuthorityTier.CONSTITUTION_BENCH
    assert ranked[0].title.startswith("Kesavananda")
    assert ranked[-1].url.startswith("https://delhihighcourt")
