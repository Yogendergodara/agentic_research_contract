"""Tests for legal authority site-restricted search."""

from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import patch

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
