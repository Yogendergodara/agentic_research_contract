"""Unit tests for WebSearchClient and search_web mapping."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from mcp.retrieval_server.config import Settings
from mcp.retrieval_server.integrations.web_search import WebSearchClient
from mcp.retrieval_server.models import SearchRequest, SearchResult
from mcp.retrieval_server.search_service import SearchService


@pytest.fixture
def settings() -> Settings:
    return Settings(
        WEBSEARCH_BASE_URL="http://open-websearch:3000",
        WEBSEARCH_BACKEND="open-websearch",
    )


@pytest.fixture
def http_client() -> httpx.AsyncClient:
    return httpx.AsyncClient()


class TestWebSearchClient:
    @pytest.mark.asyncio
    async def test_maps_duckduckgo_results(
        self, http_client: httpx.AsyncClient
    ) -> None:
        settings = Settings(WEBSEARCH_BACKEND="duckduckgo")
        client = WebSearchClient(http_client, settings)
        mock_results = [
            {
                "url": "https://livelaw.in/article",
                "title": "Supreme Court Ruling",
                "snippet": "The court held that...",
                "score": 0.85,
                "engine": "duckduckgo",
            }
        ]
        with patch(
            "mcp.retrieval_server.integrations.web_search._duckduckgo_search_sync",
            return_value=mock_results,
        ):
            results, degraded = await client.search("contract law", 10, "req-ddg")

        assert degraded is False
        assert len(results) == 1
        assert results[0]["url"] == "https://livelaw.in/article"

    @pytest.mark.asyncio
    async def test_searxng_empty_does_not_fallback_to_duckduckgo_by_default(
        self, http_client: httpx.AsyncClient
    ) -> None:
        settings = Settings(
            WEBSEARCH_BACKEND="searxng",
            WEBSEARCH_BASE_URL="http://searxng:8080",
            SEARXNG_FALLBACK_TO_DUCKDUCKGO=False,
            # Pin explicitly — load_dotenv() pulls infra/.env into the test
            # environment, which would otherwise re-enable the Jina fallback
            # and make this test hit the real s.jina.ai API.
            JINA_SEARCH_ENABLED=False,
        )
        client = WebSearchClient(http_client, settings)
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"results": []}

        with (
            patch.object(http_client, "get", new_callable=AsyncMock) as mock_get,
            patch.object(client, "_search_duckduckgo", new_callable=AsyncMock) as mock_ddg,
        ):
            mock_get.return_value = mock_response
            results, degraded = await client.search("contract law", 10, "req-searx")

        assert results == []
        assert degraded is False
        mock_ddg.assert_not_called()

    @pytest.mark.asyncio
    async def test_searxng_empty_falls_back_to_jina_when_key_configured(
        self, http_client: httpx.AsyncClient
    ) -> None:
        settings = Settings(
            WEBSEARCH_BACKEND="searxng",
            WEBSEARCH_BASE_URL="http://searxng:8080",
            JINA_API_KEY="jina-test-key",
            JINA_SEARCH_ENABLED=True,
        )
        client = WebSearchClient(http_client, settings)
        searx_response = MagicMock()
        searx_response.status_code = 200
        searx_response.json.return_value = {"results": []}
        jina_response = MagicMock()
        jina_response.status_code = 200
        jina_response.json.return_value = {
            "data": [
                {
                    "url": "https://indiankanoon.org/doc/123/",
                    "title": "Arbitration Case",
                    "content": "Patent illegality and arbitral award.",
                }
            ]
        }

        with (
            patch.object(http_client, "get", new_callable=AsyncMock) as mock_get,
            patch.object(http_client, "post", new_callable=AsyncMock) as mock_post,
        ):
            mock_get.return_value = searx_response
            mock_post.return_value = jina_response
            results, degraded = await client.search("patent illegality", 10, "req-jina")

        assert degraded is False
        assert len(results) == 1
        assert results[0]["engine"] == "jina"
        assert results[0]["url"] == "https://indiankanoon.org/doc/123/"

    @pytest.mark.asyncio
    async def test_maps_open_websearch_results(
        self, http_client: httpx.AsyncClient, settings: Settings
    ) -> None:
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "results": [
                {
                    "url": "https://livelaw.in/article",
                    "title": "Supreme Court Ruling",
                    "snippet": "The court held that...",
                    "score": 0.85,
                    "engine": "duckduckgo",
                }
            ]
        }

        client = WebSearchClient(http_client, settings)
        with patch.object(http_client, "post", new_callable=AsyncMock) as mock_post:
            mock_post.return_value = mock_response
            results, degraded = await client.search("contract law", 10, "req-1")

        assert degraded is False
        assert len(results) == 1
        assert results[0]["url"] == "https://livelaw.in/article"

    @pytest.mark.asyncio
    async def test_maps_open_websearch_envelope_response(
        self, http_client: httpx.AsyncClient, settings: Settings
    ) -> None:
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "status": "ok",
            "data": [
                {
                    "url": "https://livelaw.in/article",
                    "title": "Supreme Court Ruling",
                    "description": "The court held that...",
                    "engine": "duckduckgo",
                }
            ],
            "error": None,
            "hint": None,
        }

        client = WebSearchClient(http_client, settings)
        with patch.object(http_client, "post", new_callable=AsyncMock) as mock_post:
            mock_post.return_value = mock_response
            results, degraded = await client.search("contract law", 10, "req-1b")

        assert degraded is False
        assert len(results) == 1
        assert results[0]["url"] == "https://livelaw.in/article"

    @pytest.mark.asyncio
    async def test_timeout_returns_empty_and_degraded(
        self, http_client: httpx.AsyncClient, settings: Settings
    ) -> None:
        client = WebSearchClient(http_client, settings)
        with patch.object(http_client, "post", new_callable=AsyncMock) as mock_post:
            mock_post.side_effect = httpx.TimeoutException("timeout")
            results, degraded = await client.search("query", 10, "req-2")

        assert results == []
        assert degraded is True


class TestSearchWebMapping:
    @pytest.mark.asyncio
    async def test_search_web_maps_to_search_result_with_backend_metadata(
        self, http_client: httpx.AsyncClient
    ) -> None:
        # Own settings rather than the fixture: this test checks field mapping,
        # not domain policy, and the mocked example.com hit must survive the
        # trust filter regardless of what infra/.env sets for
        # SEARCH_SKIP_REDUNDANT_WEB (load_dotenv() leaks it into tests).
        settings = Settings(
            WEBSEARCH_BASE_URL="http://open-websearch:3000",
            WEBSEARCH_BACKEND="open-websearch",
            SEARCH_SKIP_REDUNDANT_WEB=True,
        )
        service = SearchService(http_client, settings)

        with patch.object(
            service._web,
            "search",
            new_callable=AsyncMock,
            return_value=(
                [
                    {
                        "url": "https://example.com/a",
                        "title": "Article A",
                        "snippet": "Text here",
                        "score": 0.9,
                        "engine": "bing",
                    }
                ],
                False,
            ),
        ):
            results, degraded = await service.search_web(
                "test query", 10, "India", "req-3"
            )

        assert degraded is False
        assert len(results) == 1
        assert results[0].source_type == "web"
        assert results[0].metadata["backend"] == settings.websearch_backend
        assert results[0].metadata["engine"] == "bing"
        assert results[0].url == "https://example.com/a"

    @pytest.mark.asyncio
    async def test_search_all_returns_web_when_legal_authority_times_out(
        self, http_client: httpx.AsyncClient
    ) -> None:
        settings = Settings(
            SEARCH_SKIP_REDUNDANT_WEB=True,
            LEGAL_AUTHORITY_GLOBAL_TIMEOUT=0.05,
            EXTERNAL_TIMEOUT_SECONDS=2,
            RERANKER_ENABLED=True,
            RERANKER_PROVIDER="local",
        )
        service = SearchService(http_client, settings)
        # Keep reranker out of this latency-path unit test.
        service._reranker = None

        async def slow_legal(*args, **kwargs):
            import asyncio

            await asyncio.sleep(3)
            return [], True

        with (
            patch.object(service, "search_legal_authority", side_effect=slow_legal),
            patch.object(
                service,
                "search_web",
                new_callable=AsyncMock,
                return_value=(
                    [
                        SearchResult(
                            source_id="https://indiacode.nic.in/test.pdf",
                            source_type="web",
                            title="Arbitration Act",
                            text_snippet="Patent illegality",
                            url="https://indiacode.nic.in/test.pdf",
                            jurisdiction="India",
                            relevance_score=0.9,
                            metadata={"backend": "searxng"},
                        )
                    ],
                    False,
                ),
            ),
        ):
            results, degraded, failures = await service.search_all(
                SearchRequest(query="patent illegality", search_type="all", max_results=5),
                "req-all-timeout",
            )

        assert degraded is True
        assert failures >= 1
        assert len(results) == 1
        assert results[0].url == "https://indiacode.nic.in/test.pdf"


class TestNoSecretsLogged:
    @pytest.mark.asyncio
    async def test_web_search_logs_no_api_keys(
        self, http_client: httpx.AsyncClient, settings: Settings, caplog: pytest.LogCaptureFixture
    ) -> None:
        import logging

        caplog.set_level(logging.INFO)

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"results": []}

        client = WebSearchClient(http_client, settings)
        with patch.object(http_client, "post", new_callable=AsyncMock) as mock_post:
            mock_post.return_value = mock_response
            await client.search("safe query", 5, "req-4")

        log_text = caplog.text + str(mock_post.call_args)
        assert "api_key" not in log_text.lower()
        assert "TAVILY" not in log_text
