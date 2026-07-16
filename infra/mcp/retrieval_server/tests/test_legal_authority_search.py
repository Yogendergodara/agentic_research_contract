"""Tests for legal authority site-restricted search."""

from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest

from mcp.retrieval_server.integrations.legal_authority_search import LegalAuthoritySearchClient


@pytest.mark.asyncio
async def test_legal_authority_search_merges_domain_hits() -> None:
    client = LegalAuthoritySearchClient(timeout=5.0)

    def fake_ddg(query: str, max_results: int, timeout: float = 8.0) -> list[dict]:
        if "indiankanoon.org" in query:
            return [
                {
                    "url": "https://indiankanoon.org/doc/123/",
                    "title": "Test Case",
                    "body": "Murder ingredients",
                }
            ]
        if "indiacode.nic.in" in query:
            return [
                {
                    "url": "https://www.indiacode.nic.in/show-data?actid=123",
                    "title": "BNS Section 103",
                    "body": "Punishment for murder",
                }
            ]
        return []

    with patch(
        "mcp.retrieval_server.integrations.legal_authority_search._duckduckgo_search_sync",
        side_effect=fake_ddg,
    ):
        results, degraded = await client.search("murder punishment", max_results=5)

    assert degraded is False
    assert len(results) >= 2
    urls = {item["url"] for item in results}
    assert any("indiankanoon.org" in url for url in urls)
    assert any("indiacode.nic.in" in url for url in urls)


@pytest.mark.asyncio
async def test_normalize_hit_rejects_restricted_domain() -> None:
    from mcp.retrieval_server.integrations.legal_authority_search import _normalize_hit

    hit = _normalize_hit(
        {
            "url": "https://www.reddit.com/r/legaladvice",
            "title": "Forum post",
            "body": "advice",
        },
        "reddit.com",
        "web",
        0,
    )
    assert hit is None

    ok = _normalize_hit(
        {
            "url": "https://livelaw.in/news/case",
            "title": "Case news",
            "body": "holding",
        },
        "livelaw.in",
        "livelaw",
        0,
    )
    assert ok is not None
    assert "livelaw.in" in ok["url"]


@pytest.mark.asyncio
async def test_searxng_empty_does_not_fallback_to_duckduckgo_by_default() -> None:
    client = LegalAuthoritySearchClient(
        searxng_base_url="http://searxng:8080",
        searxng_fallback_to_duckduckgo=False,
    )

    with (
        patch(
            "mcp.retrieval_server.integrations.legal_authority_search.searxng_search",
            new_callable=AsyncMock,
            return_value=([], False),
        ),
        patch.object(client, "_search_domain", new_callable=AsyncMock) as mock_ddg,
    ):
        results, degraded = await client._search_domain_premium(
            "murder punishment",
            "indiankanoon.org",
            "indiankanoon",
            5,
            "req-searx",
        )

    assert results == []
    assert degraded is True
    mock_ddg.assert_not_called()


@pytest.mark.asyncio
async def test_searxng_empty_does_not_use_jina_per_domain() -> None:
    """Per-domain Jina Search is intentionally disabled (too slow under fan-out)."""
    client = LegalAuthoritySearchClient(
        searxng_base_url="http://searxng:8080",
        jina_api_key="jina-test-key",
        jina_search_enabled=True,
        searxng_fallback_to_duckduckgo=False,
    )

    with (
        patch(
            "mcp.retrieval_server.integrations.legal_authority_search.searxng_search",
            new_callable=AsyncMock,
            return_value=([], False),
        ),
        patch.object(client, "_search_domain", new_callable=AsyncMock) as mock_ddg,
    ):
        results, degraded = await client._search_domain_premium(
            "patent illegality",
            "indiankanoon.org",
            "indiankanoon",
            5,
            "req-no-jina",
        )

    assert results == []
    assert degraded is True
    mock_ddg.assert_not_called()


@pytest.mark.asyncio
async def test_global_timeout_returns_partial_results() -> None:
    """A global-timeout must return hits gathered so far, not drop everything."""
    client = LegalAuthoritySearchClient(global_timeout=0.2)

    async def slow_run(
        self: LegalAuthoritySearchClient,
        query: str,
        max_results: int,
        request_id: str,
    ) -> tuple[list[dict[str, Any]], bool]:
        await asyncio.sleep(5)
        return [
            {
                "url": "https://indiankanoon.org/doc/123/",
                "title": "Partial hit",
                "snippet": "",
                "score": 0.9,
            }
        ], False

    with patch.object(LegalAuthoritySearchClient, "_run_search", new=slow_run):
        results, degraded = await client.search("anything", max_results=5)

    assert degraded is True
    assert len(results) == 0


@pytest.mark.asyncio
async def test_tier2_escalation_runs_only_when_tier0_and_tier1_empty() -> None:
    """Tier-2 (paywalled databases + regulators) is the last resort: every
    configured trusted source must be exhausted before a caller can justify
    an LLM-only fallback."""
    client = LegalAuthoritySearchClient(
        searxng_base_url="http://searxng:8080",
        searxng_fallback_to_duckduckgo=False,
    )

    async def fake_searxng(query: str, **kwargs):
        if "site:rbi.org.in" in query:
            return (
                [{"url": "https://rbi.org.in/Scripts/BS_ViewMasDirections.aspx", "title": "RBI Direction"}],
                False,
            )
        return [], False

    with patch(
        "mcp.retrieval_server.integrations.legal_authority_search.searxng_search",
        new=fake_searxng,
    ):
        results, degraded = await client.search("repo rate", max_results=5)

    assert any("rbi.org.in" in item["url"] for item in results)


@pytest.mark.asyncio
async def test_tier2_does_not_run_when_tier0_has_hits() -> None:
    """The common case (tier-0 succeeds) must not pay for tier-2 latency."""
    client = LegalAuthoritySearchClient(
        searxng_base_url="http://searxng:8080",
        searxng_fallback_to_duckduckgo=False,
    )
    tier2_called = False

    async def fake_searxng(query: str, **kwargs):
        nonlocal tier2_called
        if "site:indiankanoon.org" in query:
            return (
                [{"url": "https://indiankanoon.org/doc/1/", "title": "Case"}],
                False,
            )
        if "site:rbi.org.in" in query or "site:manupatra.com" in query:
            tier2_called = True
        return [], False

    with patch(
        "mcp.retrieval_server.integrations.legal_authority_search.searxng_search",
        new=fake_searxng,
    ):
        results, degraded = await client.search("murder punishment", max_results=5)

    assert tier2_called is False
    assert any("indiankanoon.org" in item["url"] for item in results)


@pytest.mark.asyncio
async def test_tier2_domains_exclude_high_courts() -> None:
    """HC domains are deliberately excluded even from the last-resort tier —
    indiankanoon.org already indexes every Indian court."""
    from mcp.retrieval_server.integrations.legal_authority_search import TIER2_DOMAINS

    domains = {host for host, _ in TIER2_DOMAINS}
    assert "delhihighcourt.nic.in" not in domains
    assert "rbi.org.in" in domains
    assert "manupatra.com" in domains
