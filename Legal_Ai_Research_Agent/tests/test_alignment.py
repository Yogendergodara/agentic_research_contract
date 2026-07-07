"""Tests for query-source alignment validation."""

from __future__ import annotations

from deep_research_from_scratch.source_registry import RetrievedSource
from deep_research_from_scratch.validation.alignment import filter_aligned_sources, score_alignment
from deep_research_from_scratch.validation.models import ResolvedEntity


def test_alignment_rejects_unrelated_source():
    resolved = ResolvedEntity(
        entity="Gurmeet Ram Rahim Singh",
        aliases=["Ram Rahim", "Dera Sacha Sauda"],
        entity_type="person",
        confidence=95,
    )
    puttaswamy = RetrievedSource(
        url="https://indiankanoon.org/doc/puttaswamy/",
        title="Justice K.S. Puttaswamy v Union of India",
        excerpt="Right to privacy under Article 21 constitutional bench judgment.",
        fetched=True,
    )
    result = score_alignment(resolved, puttaswamy)
    assert result.alignment_score < 40
    assert not result.aligned


def test_alignment_accepts_matching_source():
    resolved = ResolvedEntity(
        entity="Gurmeet Ram Rahim Singh",
        aliases=["Ram Rahim"],
        entity_type="person",
        confidence=95,
    )
    match = RetrievedSource(
        url="https://indiankanoon.org/doc/ramrahim/",
        title="Gurmeet Ram Rahim Singh conviction",
        excerpt="Dera Sacha Sauda chief Ram Rahim convicted in rape case.",
        fetched=True,
    )
    result = score_alignment(resolved, match)
    assert result.aligned


def test_filter_aligned_sources():
    resolved = ResolvedEntity(
        entity="Gurmeet Ram Rahim Singh",
        aliases=["Ram Rahim"],
        entity_type="person",
        confidence=95,
    )
    sources = [
        RetrievedSource(
            url="https://example.com/a",
            title="Gurmeet Ram Rahim conviction",
            excerpt="Ram Rahim sentenced.",
            fetched=True,
        ),
        RetrievedSource(
            url="https://example.com/b",
            title="Puttaswamy privacy",
            excerpt="Privacy judgment unrelated.",
            fetched=True,
        ),
    ]
    kept, results, rejected = filter_aligned_sources(sources, resolved, "Ram Rahim case")
    assert len(kept) == 1
    assert rejected == 1
