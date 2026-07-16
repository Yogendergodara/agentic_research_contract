"""Orchestrates unified search across all data sources."""

from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx

from mcp.retrieval_server.authority import apply_authority_metadata
from mcp.retrieval_server.config import Settings
from mcp.retrieval_server.domain_policy import (
    is_official_fallback_domain,
    is_restricted_domain,
    is_trusted_domain,
    policy_rank_priority,
)
from mcp.retrieval_server.integrations.legal_authority_search import LegalAuthoritySearchClient
from mcp.retrieval_server.integrations.internal_docs import InternalDocsClient
from mcp.retrieval_server.integrations.reranker import Reranker, build_reranker
from mcp.retrieval_server.integrations.web_search import WebSearchClient
from mcp.retrieval_server.logging_setup import get_logger, truncate
from mcp.retrieval_server.models import SearchRequest, SearchResponse, SearchResult

logger = get_logger(__name__)


class AllSourcesFailedError(Exception):
    """Raised when every configured source fails for a search request."""


class SearchService:
    """Unified search orchestrator with fan-out, dedupe, and ranking."""

    def __init__(self, http_client: httpx.AsyncClient, settings: Settings) -> None:
        self._settings = settings
        self._web = WebSearchClient(http_client, settings)
        self._internal = InternalDocsClient(settings)
        self._legal_authority = LegalAuthoritySearchClient(
            call_timeout=settings.legal_authority_call_timeout,
            global_timeout=settings.legal_authority_global_timeout,
            searxng_base_url=(
                settings.websearch_base_url
                if settings.websearch_backend == "searxng"
                else ""
            ),
            indiankanoon_api_key=getattr(settings, "indiankanoon_api_key", "") or "",
            http_client=http_client,
            searxng_fallback_to_duckduckgo=settings.searxng_fallback_to_duckduckgo,
        )
        self._reranker: Reranker | None = build_reranker(settings, http_client)
        if self._reranker is not None:
            logger.info(
                "reranker enabled",
                provider=settings.reranker_provider,
                model=settings.reranker_model if settings.reranker_provider == "ollama" else settings.embedding_model,
                pool=settings.reranker_pool_size,
                weight=settings.reranker_weight,
            )

    async def search(self, request: SearchRequest, request_id: str) -> SearchResponse:
        """Execute a unified search based on search_type."""
        start = time.perf_counter()

        if request.search_type == "all":
            results, degraded, source_failures = await self.search_all(request, request_id)
        else:
            results, degraded, source_failures = await self._search_single(request, request_id)

        if source_failures > 0 and len(results) == 0 and self._expected_source_count(request) == source_failures:
            logger.error(
                "all sources failed",
                request_id=request_id,
                search_type=request.search_type,
            )
            raise AllSourcesFailedError("All configured search sources failed")

        elapsed_ms = int((time.perf_counter() - start) * 1000)

        return SearchResponse(
            request_id=request_id,
            query=request.query,
            search_type=request.search_type,
            results=results,
            total_results=len(results),
            degraded=degraded,
            search_time_ms=elapsed_ms,
        )

    async def search_web(
        self,
        query: str,
        max_results: int,
        jurisdiction: str = "India",
        request_id: str = "-",
    ) -> tuple[list[SearchResult], bool]:
        """Search the web via the configured backend and map to SearchResult."""
        logger.info(
            "searching web",
            request_id=request_id,
            query=truncate(query, 200),
            max_results=max_results,
        )

        raw, degraded = await self._web.search(query, max_results, request_id)
        backend = self._settings.websearch_backend

        results: list[SearchResult] = []
        skip_redundant = self._settings.search_skip_redundant_web
        for idx, item in enumerate(raw):
            if not isinstance(item, dict):
                continue

            url = str(item.get("url", ""))
            if is_restricted_domain(url):
                continue
            if not skip_redundant and not (
                is_trusted_domain(url) or is_official_fallback_domain(url)
            ):
                continue
            title = str(item.get("title", "Untitled"))
            snippet = str(
                item.get("snippet") or item.get("description") or item.get("content") or ""
            )
            score = float(item.get("score", item.get("relevance_score", max(0.1, 1.0 - idx * 0.05))))
            engine = item.get("engine", backend)

            source_id = url if url else f"web:{hash(title) & 0xFFFFFFFF:08x}"
            results.append(
                SearchResult(
                    source_id=source_id,
                    source_type="web",
                    title=title,
                    text_snippet=truncate(snippet, 2000),
                    url=url,
                    jurisdiction=jurisdiction,
                    relevance_score=round(min(score, 1.0), 2),
                    metadata={"backend": backend, "engine": engine},
                )
            )

        logger.info(
            "web search mapped",
            request_id=request_id,
            count=len(results),
            degraded=degraded,
        )
        return results, degraded

    async def search_legal_authority(
        self,
        query: str,
        max_results: int,
        request_id: str = "-",
    ) -> tuple[list[SearchResult], bool]:
        """Search primary Indian legal sites via site-restricted web search."""
        raw, degraded = await self._legal_authority.search(query, max_results, request_id)
        results: list[SearchResult] = []
        for idx, item in enumerate(raw):
            if not isinstance(item, dict):
                continue
            url = str(item.get("url", ""))
            title = str(item.get("title", "Untitled"))
            snippet = str(item.get("snippet") or "")
            score = float(item.get("score", max(0.1, 1.0 - idx * 0.05)))
            metadata = item.get("metadata") or {}
            backend = str(metadata.get("backend") or "legal_authority")
            source_id = url if url else f"legal:{hash(title) & 0xFFFFFFFF:08x}"
            results.append(
                SearchResult(
                    source_id=source_id,
                    source_type="web",
                    title=title,
                    text_snippet=truncate(snippet, 2000),
                    url=url,
                    jurisdiction="India",
                    relevance_score=round(min(score, 1.0), 2),
                    metadata={"backend": backend, "engine": backend, **metadata},
                )
            )
        return results, degraded

    async def search_all(
        self, request: SearchRequest, request_id: str = "-"
    ) -> tuple[list[SearchResult], bool, int]:
        """Fan out to legal authority + general web (web-first for latency).

        Web search is the fast path. Legal-authority runs in parallel with a
        short budget and is merged when it finishes in time; it must never
        stall the response when web already has results.
        """
        sources = ["web", "legal_authority"]
        include_internal = request.tenant_id is not None
        if include_internal:
            sources.append("internal")

        logger.info("fan-out started", sources=sources, mode="web_first")

        if request.filters:
            logger.debug("filters applied", filters=request.filters)

        tasks: list[tuple[str, Any]] = []
        for source in sources:
            if source == "legal_authority":
                tasks.append(
                    (
                        "legal_authority",
                        self.search_legal_authority(
                            request.query, request.max_results, request_id
                        ),
                    )
                )
            elif source == "web":
                tasks.append(
                    (
                        "web",
                        self.search_web(
                            request.query,
                            request.max_results,
                            request.jurisdiction,
                            request_id,
                        ),
                    )
                )
            elif source == "internal" and request.tenant_id:
                tasks.append(
                    (
                        "internal",
                        self._internal.search(
                            request.query,
                            request.tenant_id,
                            request.max_results,
                            request.jurisdiction,
                        ),
                    )
                )

        source_names = [name for name, _ in tasks]
        coroutines = [
            asyncio.wait_for(coro, timeout=self._source_timeout_seconds(name))
            for name, coro in tasks
        ]

        source_starts = {name: time.perf_counter() for name in source_names}
        gathered = await asyncio.gather(*coroutines, return_exceptions=True)

        source_results_by_name: dict[str, list[SearchResult]] = {}
        degraded = False
        source_failures = 0

        for source_name, outcome in zip(source_names, gathered):
            source_duration_ms = int(
                (time.perf_counter() - source_starts[source_name]) * 1000
            )

            if isinstance(outcome, Exception):
                degraded = True
                source_failures += 1
                logger.warning(
                    "external api failed",
                    source=source_name,
                    error=type(outcome).__name__,
                    message=str(outcome),
                    duration_ms=source_duration_ms,
                    action="skipped_source",
                )
                logger.info(
                    "source returned results",
                    source=source_name,
                    count=0,
                    duration_ms=source_duration_ms,
                )
                continue

            if isinstance(outcome, tuple):
                source_results, source_degraded = outcome
                if source_degraded:
                    degraded = True
                count = len(source_results)
                logger.info(
                    "source returned results",
                    source=source_name,
                    count=count,
                    duration_ms=source_duration_ms,
                )
                source_results_by_name[source_name] = list(source_results)
                continue

            count = len(outcome)
            logger.info(
                "source returned results",
                source=source_name,
                count=count,
                duration_ms=source_duration_ms,
            )
            source_results_by_name[source_name] = list(outcome)

        # Prefer web results; merge legal/internal when available.
        all_results: list[SearchResult] = []
        web_results = source_results_by_name.get("web") or []
        legal_results = source_results_by_name.get("legal_authority") or []
        internal_results = source_results_by_name.get("internal") or []

        if web_results:
            all_results.extend(web_results)
        if legal_results:
            all_results.extend(legal_results)
        if internal_results:
            all_results.extend(internal_results)

        if not all_results and (web_results or legal_results or internal_results):
            # Defensive: should not happen, but keep any non-empty branch.
            all_results = web_results or legal_results or internal_results

        pool_size = max(request.max_results, self._settings.reranker_pool_size)
        pooled = self._dedupe_and_rank(all_results, pool_size)
        final = await self._maybe_rerank(
            request.query, pooled, request.max_results, request_id
        )
        return final, degraded, source_failures

    def _source_timeout_seconds(self, source: str) -> float:
        """Bound each fan-out branch so one source cannot stall /tools/search."""
        if source == "legal_authority":
            # Keep legal authority short — web is the latency-critical path.
            return max(2.0, float(self._settings.legal_authority_global_timeout))
        if source == "web":
            return max(3.0, float(self._settings.external_timeout_seconds) + 2.0)
        return max(3.0, float(self._settings.external_timeout_seconds))

    async def _search_single(
        self, request: SearchRequest, request_id: str = "-"
    ) -> tuple[list[SearchResult], bool, int]:
        """Search a single source type."""
        source = request.search_type
        degraded = False
        source_failures = 0

        if source == "internal" and not request.tenant_id:
            logger.warning(
                "internal search called without tenant_id",
                action="returning_empty",
            )
            return [], False, 0

        if request.filters:
            logger.debug("filters applied", filters=request.filters)

        start = time.perf_counter()
        try:
            if source == "web":
                results, web_degraded = await self.search_web(
                    request.query,
                    request.max_results,
                    request.jurisdiction,
                    request_id,
                )
                if web_degraded:
                    degraded = True
            elif source == "internal":
                results = await self._internal.search(
                    request.query,
                    request.tenant_id,  # type: ignore[arg-type]
                    request.max_results,
                    request.jurisdiction,
                )
            else:
                results = []
        except Exception as exc:
            degraded = True
            source_failures = 1
            duration_ms = int((time.perf_counter() - start) * 1000)
            logger.warning(
                "external api failed",
                source=source,
                error=type(exc).__name__,
                message=str(exc),
                duration_ms=duration_ms,
                action="skipped_source",
            )
            results = []

        duration_ms = int((time.perf_counter() - start) * 1000)
        logger.info(
            "source returned results",
            source=source,
            count=len(results),
            duration_ms=duration_ms,
        )

        pool_size = max(request.max_results, self._settings.reranker_pool_size)
        pooled = self._dedupe_and_rank(results, pool_size)
        final = await self._maybe_rerank(request.query, pooled, request.max_results, request_id)
        return final, degraded, source_failures

    def _dedupe_and_rank(
        self, results: list[SearchResult], max_results: int
    ) -> list[SearchResult]:
        """Deduplicate by source_id, sort by relevance_score desc, truncate."""
        raw_count = len(results)

        seen: dict[str, SearchResult] = {}
        for result in results:
            existing = seen.get(result.source_id)
            if existing is None or result.relevance_score > existing.relevance_score:
                seen[result.source_id] = result

        unique = list(seen.values())
        unique_count = len(unique)

        logger.info("dedupe complete", raw=raw_count, unique=unique_count)

        boosted = [apply_authority_metadata(result) for result in unique]
        ranked = sorted(
            boosted,
            key=lambda r: (policy_rank_priority(r.url or ""), r.relevance_score),
            reverse=True,
        )
        final = ranked[:max_results]

        logger.info("ranking complete", returned=len(final))

        for rank, result in enumerate(final, start=1):
            logger.debug(
                "result",
                rank=rank,
                title=result.title,
                score=result.relevance_score,
                type=result.source_type,
            )

        return final

    async def _maybe_rerank(
        self,
        query: str,
        pooled: list[SearchResult],
        max_results: int,
        request_id: str,
    ) -> list[SearchResult]:
        """Semantically rerank the candidate pool via Ollama, then truncate.

        Blends the reranker score with the existing heuristic score
        (engine position + authority boost). Domain policy priority stays the
        primary sort key so legal-authority tiering is never overridden.
        Falls back to the heuristic order on any reranker failure.
        """
        if self._reranker is None or len(pooled) <= 1:
            return pooled[:max_results]

        start = time.perf_counter()
        documents = [f"{r.title}\n{r.text_snippet or ''}" for r in pooled]
        try:
            # Hard deadline: the local reranker's first call can trigger a
            # multi-minute model download/load, and an unbounded await here
            # hangs every search that actually found results.
            scores = await asyncio.wait_for(
                self._reranker.score(query, documents),
                timeout=self._settings.reranker_timeout,
            )
        except asyncio.TimeoutError:
            logger.warning(
                "rerank timed out — falling back to heuristic ranking",
                request_id=request_id,
                timeout=self._settings.reranker_timeout,
            )
            return pooled[:max_results]

        if scores is None or len(scores) != len(pooled):
            logger.warning(
                "rerank skipped — falling back to heuristic ranking",
                request_id=request_id,
            )
            return pooled[:max_results]

        weight = self._settings.reranker_weight
        blended: list[SearchResult] = []
        for result, semantic_score in zip(pooled, scores):
            combined = round(
                min(weight * semantic_score + (1.0 - weight) * result.relevance_score, 1.0),
                4,
            )
            metadata = dict(result.metadata or {})
            metadata["rerank_score"] = round(semantic_score, 4)
            blended.append(
                result.model_copy(
                    update={"relevance_score": combined, "metadata": metadata}
                )
            )

        reranked = sorted(
            blended,
            key=lambda r: (policy_rank_priority(r.url or ""), r.relevance_score),
            reverse=True,
        )
        duration_ms = int((time.perf_counter() - start) * 1000)
        logger.info(
            "rerank complete",
            request_id=request_id,
            pool=len(pooled),
            returned=min(max_results, len(reranked)),
            duration_ms=duration_ms,
        )
        return reranked[:max_results]

    def _expected_source_count(self, request: SearchRequest) -> int:
        """Return how many sources are expected for this request."""
        if request.search_type == "all":
            count = 1  # legal authority (always)
            if not self._settings.search_skip_redundant_web:
                count += 1  # general web
            if request.tenant_id:
                count += 1
            return count
        return 1
