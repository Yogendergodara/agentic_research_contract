"""Unit tests for rerankers and SearchService rerank blending."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from mcp.retrieval_server.config import Settings
from mcp.retrieval_server.integrations.reranker import (
    LocalEmbeddingReranker,
    OllamaReranker,
    _sigmoid,
    build_reranker,
)
from mcp.retrieval_server.models import SearchResult
from mcp.retrieval_server.search_service import SearchService


def _mock_embed_response(embeddings: list[list[float]]) -> MagicMock:
    response = MagicMock()
    response.status_code = 200
    response.raise_for_status = MagicMock()
    response.json.return_value = {"embeddings": embeddings}
    return response


class TestOllamaReranker:
    @pytest.mark.asyncio
    async def test_cross_encoder_mode_probed_then_scored(self) -> None:
        """Dim-1 probe → cross-encoder mode; pair logits are sigmoided."""
        client = MagicMock(spec=httpx.AsyncClient)
        client.post = AsyncMock(
            side_effect=[
                _mock_embed_response([[0.3]]),          # probe → dim 1
                _mock_embed_response([[2.0], [-2.0]]),  # pair scores
            ]
        )

        reranker = OllamaReranker("http://ollama:11434", "reranker-gguf", http_client=client)
        scores = await reranker.score("bail under bns", ["doc a", "doc b"])

        assert scores is not None
        assert scores[0] == pytest.approx(_sigmoid(2.0))
        assert scores[1] == pytest.approx(_sigmoid(-2.0))
        assert reranker._mode == "cross-encoder"

    @pytest.mark.asyncio
    async def test_embedding_mode_single_batched_call(self) -> None:
        """Multi-dim probe → embedding mode; ONE batched call for query+docs."""
        client = MagicMock(spec=httpx.AsyncClient)
        client.post = AsyncMock(
            side_effect=[
                _mock_embed_response([[1.0, 0.0]]),  # probe → dim 2
                _mock_embed_response([[1.0, 0.0], [1.0, 0.0], [-1.0, 0.0]]),  # query + 2 docs
            ]
        )

        reranker = OllamaReranker("http://ollama:11434", "bge-m3", http_client=client)
        scores = await reranker.score("q", ["identical doc", "opposite doc"])

        assert scores is not None
        assert scores[0] == pytest.approx(1.0)
        assert scores[1] == pytest.approx(0.0)
        assert client.post.call_count == 2  # probe + one batched call, never more

        # Mode is cached — next score() makes exactly ONE more call.
        client.post.side_effect = [
            _mock_embed_response([[1.0, 0.0], [0.0, 1.0]]),
        ]
        scores2 = await reranker.score("q2", ["doc"])
        assert scores2 is not None
        assert client.post.call_count == 3

    @pytest.mark.asyncio
    async def test_failure_returns_none(self) -> None:
        client = MagicMock(spec=httpx.AsyncClient)
        client.post = AsyncMock(side_effect=httpx.ConnectError("refused"))

        reranker = OllamaReranker("http://ollama:11434", "bge-m3", http_client=client)
        assert await reranker.score("q", ["doc"]) is None

    @pytest.mark.asyncio
    async def test_empty_documents(self) -> None:
        reranker = OllamaReranker("http://ollama:11434", "bge-m3")
        assert await reranker.score("q", []) == []


class TestLocalEmbeddingReranker:
    @pytest.mark.asyncio
    async def test_scores_via_in_process_embeddings(self) -> None:
        fake_vectors = [[1.0, 0.0], [1.0, 0.0], [-1.0, 0.0]]  # query, doc1, doc2
        with patch(
            "mcp.retrieval_server.embedding_service.embed_batch",
            new=AsyncMock(return_value=fake_vectors),
        ):
            scores = await LocalEmbeddingReranker().score("q", ["same", "opposite"])

        assert scores is not None
        assert scores[0] == pytest.approx(1.0)
        assert scores[1] == pytest.approx(0.0)

    @pytest.mark.asyncio
    async def test_failure_returns_none(self) -> None:
        with patch(
            "mcp.retrieval_server.embedding_service.embed_batch",
            new=AsyncMock(side_effect=RuntimeError("model unavailable")),
        ):
            assert await LocalEmbeddingReranker().score("q", ["doc"]) is None

    @pytest.mark.asyncio
    async def test_empty_documents(self) -> None:
        assert await LocalEmbeddingReranker().score("q", []) == []


class TestBuildReranker:
    def test_disabled_returns_none(self) -> None:
        settings = Settings(WEBSEARCH_BACKEND="duckduckgo")
        assert build_reranker(settings) is None

    def test_local_provider_default(self) -> None:
        settings = Settings(WEBSEARCH_BACKEND="duckduckgo", RERANKER_ENABLED=True)
        assert isinstance(build_reranker(settings), LocalEmbeddingReranker)

    def test_ollama_provider(self) -> None:
        settings = Settings(
            WEBSEARCH_BACKEND="duckduckgo",
            RERANKER_ENABLED=True,
            RERANKER_PROVIDER="ollama",
        )
        assert isinstance(build_reranker(settings), OllamaReranker)


def _result(source_id: str, score: float, url: str = "") -> SearchResult:
    return SearchResult(
        source_id=source_id,
        source_type="web",
        title=f"Title {source_id}",
        text_snippet="snippet",
        url=url or f"https://example.com/{source_id}",
        jurisdiction="India",
        relevance_score=score,
        metadata={},
    )


class TestSearchServiceRerank:
    @pytest.mark.asyncio
    async def test_rerank_blends_and_reorders(self) -> None:
        settings = Settings(WEBSEARCH_BACKEND="duckduckgo", RERANKER_ENABLED=True, RERANKER_WEIGHT=0.55)
        service = SearchService(httpx.AsyncClient(), settings)
        assert service._reranker is not None

        # Heuristic order: a (0.9) > b (0.5); reranker strongly prefers b.
        service._reranker.score = AsyncMock(return_value=[0.1, 0.99])
        pooled = [_result("a", 0.9), _result("b", 0.5)]

        final = await service._maybe_rerank("query", pooled, 2, "req-1")

        assert [r.source_id for r in final] == ["b", "a"]
        assert final[0].metadata["rerank_score"] == 0.99

    @pytest.mark.asyncio
    async def test_rerank_failure_keeps_heuristic_order(self) -> None:
        settings = Settings(WEBSEARCH_BACKEND="duckduckgo", RERANKER_ENABLED=True)
        service = SearchService(httpx.AsyncClient(), settings)
        service._reranker.score = AsyncMock(return_value=None)
        pooled = [_result("a", 0.9), _result("b", 0.5)]

        final = await service._maybe_rerank("query", pooled, 2, "req-2")

        assert [r.source_id for r in final] == ["a", "b"]

    @pytest.mark.asyncio
    async def test_rerank_timeout_keeps_heuristic_order(self) -> None:
        # A hung reranker (e.g. first-use model download) must not hang the
        # search — the request degrades to heuristic ranking at the deadline.
        import asyncio

        settings = Settings(
            WEBSEARCH_BACKEND="duckduckgo", RERANKER_ENABLED=True, RERANKER_TIMEOUT=0.05
        )
        service = SearchService(httpx.AsyncClient(), settings)

        async def _never_returns(query, documents):
            await asyncio.sleep(30)

        service._reranker.score = _never_returns
        pooled = [_result("a", 0.9), _result("b", 0.5)]

        final = await asyncio.wait_for(
            service._maybe_rerank("query", pooled, 2, "req-timeout"), timeout=5
        )

        assert [r.source_id for r in final] == ["a", "b"]

    @pytest.mark.asyncio
    async def test_reranker_disabled_by_default(self) -> None:
        settings = Settings(WEBSEARCH_BACKEND="duckduckgo")
        service = SearchService(httpx.AsyncClient(), settings)

        assert service._reranker is None
        pooled = [_result("a", 0.9), _result("b", 0.5), _result("c", 0.3)]
        final = await service._maybe_rerank("query", pooled, 2, "req-3")

        assert [r.source_id for r in final] == ["a", "b"]
