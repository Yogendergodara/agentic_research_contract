"""Semantic rerankers for live web search results.

Two providers, selected via ``RERANKER_PROVIDER``:

- ``local`` (default): cosine similarity using the retrieval server's own
  sentence-transformers model (``embedding_service``). Runs in-process, no
  network hop — ~300 ms for a 25-document pool on CPU.
- ``ollama``: scores via an Ollama-served model (e.g. ``bge-m3`` or a
  rank-pooled reranker GGUF). Higher quality embeddings but 10-50x slower on
  CPU; only worth it with a GPU-backed Ollama.

Both are failure-transparent: any error returns ``None`` and the caller keeps
its heuristic ranking.
"""

from __future__ import annotations

import asyncio
import math
from typing import Any, Protocol

import httpx

from mcp.retrieval_server.logging_setup import get_logger, truncate

logger = get_logger(__name__)

# Max characters of document text scored per pair. Snippets rarely need more
# for a relevance judgment, and embed time scales linearly with length.
_DOC_CHAR_LIMIT = 800


def _sigmoid(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, x))))


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(x * x for x in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


class Reranker(Protocol):
    async def score(self, query: str, documents: list[str]) -> list[float] | None: ...


class LocalEmbeddingReranker:
    """Cosine rerank using the in-process sentence-transformers model.

    Reuses the model already loaded by ``embedding_service`` for semantic
    search — no extra memory, no network, ~300 ms per pool on CPU.
    """

    async def score(self, query: str, documents: list[str]) -> list[float] | None:
        if not documents:
            return []
        try:
            from mcp.retrieval_server.embedding_service import embed_batch

            vectors = await embed_batch(
                [query] + [doc[:_DOC_CHAR_LIMIT] for doc in documents]
            )
            query_vec, doc_vecs = vectors[0], vectors[1:]
            scores = [(1.0 + _cosine(query_vec, v)) / 2.0 for v in doc_vecs]
            logger.info(
                "rerank scored (local)",
                query=truncate(query, 120),
                count=len(scores),
            )
            return scores
        except Exception as exc:
            logger.warning(
                "local rerank failed",
                error=type(exc).__name__,
                message=str(exc),
            )
            return None


class OllamaReranker:
    """Scores query-document relevance via an Ollama model.

    The model type is probed ONCE (cached): rank-pooled reranker GGUFs return
    single-logit vectors (cross-encoder mode); normal embedding models return
    multi-dim vectors (cosine mode, single batched call).
    """

    def __init__(
        self,
        base_url: str,
        model: str,
        timeout: float = 8.0,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._timeout = timeout
        self._client = http_client
        self._mode: str | None = None  # "cross-encoder" | "embedding", probed once

    async def _embed(self, inputs: list[str]) -> list[list[float]] | None:
        """Call Ollama /api/embed. Returns list of vectors or None on failure."""
        url = f"{self._base_url}/api/embed"
        payload: dict[str, Any] = {"model": self._model, "input": inputs}

        client = self._client or httpx.AsyncClient()
        own_client = self._client is None
        try:
            response = await asyncio.wait_for(
                client.post(url, json=payload, timeout=self._timeout),
                timeout=self._timeout + 2,
            )
            response.raise_for_status()
            data = response.json()
            embeddings = data.get("embeddings")
            if not isinstance(embeddings, list) or len(embeddings) != len(inputs):
                logger.warning(
                    "reranker embed response malformed",
                    model=self._model,
                    got=len(embeddings) if isinstance(embeddings, list) else None,
                    expected=len(inputs),
                )
                return None
            return embeddings
        except Exception as exc:
            logger.warning(
                "reranker call failed",
                model=self._model,
                error=type(exc).__name__,
                message=str(exc),
            )
            return None
        finally:
            if own_client:
                await client.aclose()

    async def _resolve_mode(self) -> str | None:
        """Probe output dimensionality once with a tiny input; cache result."""
        if self._mode is not None:
            return self._mode
        vectors = await self._embed(["probe"])
        if vectors is None or not vectors or not vectors[0]:
            return None
        self._mode = "cross-encoder" if len(vectors[0]) == 1 else "embedding"
        logger.info("reranker mode resolved", model=self._model, mode=self._mode)
        return self._mode

    async def score(self, query: str, documents: list[str]) -> list[float] | None:
        """Score each document's relevance to the query in [0, 1].

        Returns None on any failure so the caller keeps its existing ranking.
        """
        if not documents:
            return []

        mode = await self._resolve_mode()
        if mode is None:
            return None

        docs = [doc[:_DOC_CHAR_LIMIT] for doc in documents]

        if mode == "cross-encoder":
            vectors = await self._embed([f"{query}\n{doc}" for doc in docs])
            if vectors is None:
                return None
            scores = [_sigmoid(float(v[0])) if v else 0.0 for v in vectors]
            logger.info(
                "rerank scored (cross-encoder)",
                model=self._model,
                query=truncate(query, 120),
                count=len(scores),
            )
            return scores

        # Embedding mode: ONE batched call for query + all documents.
        vectors = await self._embed([query] + docs)
        if vectors is None:
            return None
        query_vec, doc_vecs = vectors[0], vectors[1:]
        scores = [(1.0 + _cosine(query_vec, v)) / 2.0 for v in doc_vecs]
        logger.info(
            "rerank scored (cosine)",
            model=self._model,
            query=truncate(query, 120),
            count=len(scores),
        )
        return scores


def build_reranker(settings: Any, http_client: httpx.AsyncClient | None = None) -> Reranker | None:
    """Construct the configured reranker, or None when disabled."""
    if not getattr(settings, "reranker_enabled", False):
        return None
    provider = (getattr(settings, "reranker_provider", "local") or "local").strip().lower()
    if provider == "ollama":
        return OllamaReranker(
            base_url=settings.ollama_base_url,
            model=settings.reranker_model,
            timeout=settings.reranker_timeout,
            http_client=http_client,
        )
    return LocalEmbeddingReranker()
