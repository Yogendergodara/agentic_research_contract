"""Self-hosted web search client — SearXNG, DuckDuckGo, open-webSearch, or legal-index."""

from __future__ import annotations

import asyncio
import os
import time
from typing import Any

import httpx

from mcp.retrieval_server.config import Settings
from mcp.retrieval_server.logging_setup import get_logger, truncate

logger = get_logger(__name__)

# Which ddgs engines to query, in priority order. The "auto"/"all" default makes
# ddgs fan out to Google/Brave/Mojeek/Startpage/DuckDuckGo, all of which now
# aggressively rate-limit/CAPTCHA scraping (429/403) — they burn the whole
# timeout budget and return nothing. Yahoo and Yandex still answer reliably and
# fast (~1s), so we restrict to them by default. Override with DDGS_BACKENDS
# (comma-separated engine names, e.g. "yahoo, yandex, duckduckgo").
_DEFAULT_DDGS_BACKENDS = "yahoo, yandex"


def _ddgs_backends() -> str:
    value = (os.getenv("DDGS_BACKENDS") or "").strip()
    return value or _DEFAULT_DDGS_BACKENDS


async def tavily_search(
    query: str,
    api_key: str,
    max_results: int = 10,
    *,
    http_client: httpx.AsyncClient | None = None,
    include_domains: list[str] | None = None,
    timeout: float = 30.0,
) -> tuple[list[dict[str, Any]], bool]:
    """Search via Tavily API — reliable, returns full content, designed for AI agents.

    Returns (results, degraded). Never raises.
    """
    if not api_key:
        return [], True

    payload: dict[str, Any] = {
        "api_key": api_key,
        "query": query,
        "search_depth": "advanced",
        "max_results": max_results,
        "include_raw_content": True,
    }
    if include_domains:
        payload["include_domains"] = include_domains

    try:
        client = http_client or httpx.AsyncClient()
        own_client = http_client is None
        try:
            response = await asyncio.wait_for(
                client.post("https://api.tavily.com/search", json=payload, timeout=timeout),
                timeout=timeout + 5,
            )
            response.raise_for_status()
        finally:
            if own_client:
                await client.aclose()

        data = response.json()
        results: list[dict[str, Any]] = []
        for item in data.get("results", []):
            url = item.get("url", "")
            if not url:
                continue
            # Use raw_content if available (full text), otherwise fall back to content snippet
            snippet = item.get("raw_content") or item.get("content") or ""
            results.append({
                "url": url,
                "title": item.get("title", "Untitled"),
                "snippet": snippet[:8000],
                "score": float(item.get("score", 0.5)),
                "engine": "tavily",
            })
        logger.info("tavily search succeeded", query=truncate(query, 120), count=len(results))
        return results, False

    except Exception as exc:
        logger.warning("tavily search failed", error=type(exc).__name__, message=str(exc))
        return [], True


def _extract_search_results(payload: object) -> list[dict[str, Any]]:
    """Normalize open-webSearch response shapes into a result list."""
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]

    if not isinstance(payload, dict):
        return []

    for key in ("results", "items"):
        value = payload.get(key)
        if isinstance(value, list):
            return [item for item in value if isinstance(item, dict)]

    nested = payload.get("data")
    if isinstance(nested, list):
        return [item for item in nested if isinstance(item, dict)]
    if isinstance(nested, dict):
        for key in ("results", "items"):
            value = nested.get(key)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]

    return []


def _duckduckgo_search_sync(
    query: str, max_results: int, timeout: float = 8.0
) -> list[dict[str, Any]]:
    """Run DuckDuckGo text search (sync — called from a thread pool).

    ``timeout`` is forwarded to the DDGS HTTP client so individual engine
    requests do not stall indefinitely.  The asyncio-level ``wait_for`` in
    callers provides the outer hard cap.
    """
    from ddgs import DDGS

    backends = _ddgs_backends()
    try:
        raw = DDGS(timeout=timeout).text(
            query, max_results=max_results, region="in-en", backend=backends
        )
    except Exception:
        # A restricted backend can raise "No results found"; fall back to the
        # library default so a single empty engine never zeroes out the call.
        raw = DDGS(timeout=timeout).text(query, max_results=max_results, region="in-en")
    results: list[dict[str, Any]] = []
    for idx, item in enumerate(raw):
        if not isinstance(item, dict):
            continue
        results.append(
            {
                "url": item.get("href") or item.get("url") or "",
                "title": item.get("title") or "Untitled",
                "snippet": item.get("body") or item.get("snippet") or "",
                "score": max(0.1, 1.0 - idx * 0.05),
                "engine": "duckduckgo",
            }
        )
    return results


async def brave_search(
    query: str,
    api_key: str,
    max_results: int = 10,
    *,
    http_client: httpx.AsyncClient | None = None,
    timeout: float = 30.0,
) -> tuple[list[dict[str, Any]], bool]:
    """Search via Brave Search API — free 2 000 req/month, no DuckDuckGo dependency.

    Returns (results, degraded). Never raises.
    """
    if not api_key:
        return [], True

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Accept": "application/json",
    }
    params = {
        "q": query,
        "count": max_results,
        "safesearch": "off",
    }

    try:
        client = http_client or httpx.AsyncClient()
        own_client = http_client is None
        try:
            response = await asyncio.wait_for(
                client.get(
                    "https://api.search.brave.com/res/v1/web/search",
                    headers=headers,
                    params=params,
                    timeout=timeout,
                ),
                timeout=timeout + 5,
            )
            response.raise_for_status()
        finally:
            if own_client:
                await client.aclose()

        data = response.json()
        raw_results = data.get("web", {}).get("results", [])
        results: list[dict[str, Any]] = []
        for idx, item in enumerate(raw_results[:max_results]):
            url = item.get("url", "")
            if not url:
                continue
            description = item.get("description") or ""
            extra = " ".join(item.get("extra_snippets") or [])
            snippet = f"{description} {extra}".strip()
            results.append({
                "url": url,
                "title": item.get("title", "Untitled"),
                "snippet": snippet[:8000],
                "score": max(0.1, 1.0 - idx * 0.05),
                "engine": "brave",
            })
        logger.info("brave search succeeded", query=truncate(query, 120), count=len(results))
        return results, False

    except Exception as exc:
        logger.warning("brave search failed", error=type(exc).__name__, message=str(exc))
        return [], True


# Global throttle for ALL searxng traffic (web source + the legal-authority
# site: fan-out). Bursts of 50+ simultaneous queries make the upstream engines
# (Google/Bing/DDG) CAPTCHA-suspend this IP for minutes, after which every
# search in the run returns 0 — throttling here is what keeps them usable.
_SEARXNG_MAX_CONCURRENCY = int(os.environ.get("SEARXNG_MAX_CONCURRENCY", "4"))
_searxng_semaphore = asyncio.Semaphore(max(1, _SEARXNG_MAX_CONCURRENCY))


async def searxng_search(
    query: str,
    base_url: str,
    max_results: int = 10,
    *,
    http_client: httpx.AsyncClient | None = None,
    timeout: float = 30.0,
) -> tuple[list[dict[str, Any]], bool]:
    """Search via self-hosted SearXNG — free, unlimited, aggregates Google/Bing/Brave.

    Returns (results, degraded). Never raises.
    """
    if not base_url:
        return [], True

    url = f"{base_url.rstrip('/')}/search"
    params = {
        "q": query,
        "format": "json",
        "categories": "general",
        "pageno": 1,
    }

    try:
        client = http_client or httpx.AsyncClient()
        own_client = http_client is None
        try:
            async with _searxng_semaphore:
                response = await asyncio.wait_for(
                    client.get(url, params=params, timeout=timeout),
                    timeout=timeout + 5,
                )
            response.raise_for_status()
        finally:
            if own_client:
                await client.aclose()

        data = response.json()
        raw_items = _extract_search_results(data)
        results: list[dict[str, Any]] = []
        for idx, item in enumerate(raw_items[:max_results]):
            item_url = item.get("url", "")
            if not item_url:
                continue
            snippet = item.get("content") or item.get("snippet") or ""
            results.append({
                "url": item_url,
                "title": item.get("title", "Untitled"),
                "snippet": snippet[:8000],
                "score": float(item.get("score", max(0.1, 1.0 - idx * 0.05))),
                "engine": item.get("engine", "searxng"),
            })
        logger.info("searxng search succeeded", query=truncate(query, 120), count=len(results))
        return results, False

    except Exception as exc:
        logger.warning("searxng search failed", error=type(exc).__name__, message=str(exc))
        return [], True


async def jina_search(
    query: str,
    api_key: str,
    max_results: int = 10,
    *,
    http_client: httpx.AsyncClient | None = None,
    timeout: float = 30.0,
    site: str | None = None,
) -> tuple[list[dict[str, Any]], bool]:
    """Search via Jina Search API (s.jina.ai), using the same JINA_API_KEY as Reader."""
    if not api_key:
        return [], True

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    if site:
        headers["X-Site"] = site

    payload = {
        "q": query,
        "gl": "IN",
        "hl": "en",
        "num": max_results,
    }

    try:
        client = http_client or httpx.AsyncClient()
        own_client = http_client is None
        try:
            response = await asyncio.wait_for(
                client.post(
                    "https://s.jina.ai/",
                    headers=headers,
                    json=payload,
                    timeout=timeout,
                ),
                timeout=timeout + 5,
            )
            response.raise_for_status()
        finally:
            if own_client:
                await client.aclose()

        data = response.json()
        raw_items = _extract_search_results(data)
        results: list[dict[str, Any]] = []
        for idx, item in enumerate(raw_items[:max_results]):
            item_url = str(item.get("url") or item.get("link") or "").strip()
            if not item_url:
                continue
            snippet = (
                item.get("content")
                or item.get("description")
                or item.get("snippet")
                or item.get("text")
                or ""
            )
            results.append({
                "url": item_url,
                "title": item.get("title", "Untitled"),
                "snippet": str(snippet)[:8000],
                "score": float(item.get("score", max(0.1, 1.0 - idx * 0.05))),
                "engine": "jina",
            })
        logger.info(
            "jina search succeeded",
            query=truncate(query, 120),
            count=len(results),
            site=site,
        )
        return results, False
    except Exception as exc:
        logger.warning(
            "jina search failed",
            error=type(exc).__name__,
            message=str(exc),
            site=site,
        )
        return [], True


class WebSearchClient:
    """
    Calls a configured search backend.
    - searxng: self-hosted metasearch, no API key (default)
    - duckduckgo: direct web search, no API key (optional fallback)
    - jina: Jina Search API using JINA_API_KEY
    - open-websearch: self-hosted daemon (Docker / VPC)
    - legal-index: Postgres FTS over crawled legal documents
    """

    def __init__(self, http_client: httpx.AsyncClient, settings: Settings) -> None:
        self._client = http_client
        self._settings = settings
        self._base_url = settings.websearch_base_url.rstrip("/")
        self._timeout = settings.external_timeout_seconds
        self._backend = settings.websearch_backend
        self._brave_api_key = getattr(settings, "brave_api_key", "") or ""
        self._jina_api_key = getattr(settings, "jina_api_key", "") or ""
        self._jina_search_enabled = bool(
            getattr(settings, "jina_search_enabled", True) and self._jina_api_key
        )
        self._searxng_fallback_to_duckduckgo = bool(
            getattr(settings, "searxng_fallback_to_duckduckgo", False)
        )

        logger.info(
            "web_search client configured",
            backend=self._backend,
            base_url=self._base_url if self._backend in ("open-websearch", "searxng") else None,
        )

    async def search(
        self,
        query: str,
        max_results: int,
        request_id: str = "-",
    ) -> tuple[list[dict[str, Any]], bool]:
        """
        Search the web via the configured backend.
        Returns (raw_results, degraded). Never raises — failures return ([], True).
        """
        if self._backend == "legal-index":
            return await self._search_legal_index(query, max_results, request_id)
        if self._backend == "tavily":
            return await tavily_search(
                query,
                api_key=getattr(self._settings, "tavily_api_key", "") or "",
                max_results=max_results,
                http_client=self._client,
                timeout=self._timeout,
            )
        if self._backend == "brave":
            return await self._search_brave(query, max_results, request_id)
        if self._backend == "jina":
            return await self._search_jina(query, max_results, request_id)
        if self._backend == "searxng":
            return await self._search_searxng(query, max_results, request_id)
        if self._backend == "duckduckgo":
            return await self._search_duckduckgo(query, max_results, request_id)
        return await self._search_open_websearch(query, max_results, request_id)

    async def _search_duckduckgo(
        self,
        query: str,
        max_results: int,
        request_id: str,
    ) -> tuple[list[dict[str, Any]], bool]:
        """Search via DuckDuckGo (no API key, works without Docker)."""
        logger.info(
            "calling search backend",
            request_id=request_id,
            source="duckduckgo",
            query=truncate(query, 200),
            limit=max_results,
        )

        start = time.perf_counter()
        try:
            results = await asyncio.wait_for(
                asyncio.to_thread(_duckduckgo_search_sync, query, max_results, self._timeout),
                timeout=self._timeout,
            )
            duration_ms = int((time.perf_counter() - start) * 1000)
            logger.info(
                "search backend responded",
                request_id=request_id,
                source="duckduckgo",
                count=len(results),
                duration_ms=duration_ms,
            )
            return results, False

        except asyncio.TimeoutError:
            duration_ms = int((time.perf_counter() - start) * 1000)
            logger.warning(
                "search backend timeout",
                request_id=request_id,
                source="duckduckgo",
                duration_ms=duration_ms,
                action="skipped_source",
            )
            return [], True

        except Exception as exc:
            duration_ms = int((time.perf_counter() - start) * 1000)
            logger.error(
                "search backend failed",
                request_id=request_id,
                source="duckduckgo",
                error=type(exc).__name__,
                message=str(exc),
                duration_ms=duration_ms,
                exc_info=True,
            )
            return [], True

    async def _search_brave(
        self,
        query: str,
        max_results: int,
        request_id: str,
    ) -> tuple[list[dict[str, Any]], bool]:
        """Search via Brave Search API."""
        logger.info(
            "calling search backend",
            request_id=request_id,
            source="brave",
            query=truncate(query, 200),
            limit=max_results,
        )
        start = time.perf_counter()
        results, degraded = await brave_search(
            query,
            api_key=self._brave_api_key,
            max_results=max_results,
            http_client=self._client,
            timeout=self._timeout,
        )
        duration_ms = int((time.perf_counter() - start) * 1000)
        logger.info(
            "search backend responded",
            request_id=request_id,
            source="brave",
            count=len(results),
            duration_ms=duration_ms,
        )
        return results, degraded

    async def _search_searxng(
        self,
        query: str,
        max_results: int,
        request_id: str,
    ) -> tuple[list[dict[str, Any]], bool]:
        """Search via self-hosted SearXNG."""
        logger.info(
            "calling search backend",
            request_id=request_id,
            source="searxng",
            query=truncate(query, 200),
            limit=max_results,
        )
        start = time.perf_counter()
        results, degraded = await searxng_search(
            query,
            base_url=self._base_url,
            max_results=max_results,
            http_client=self._client,
            timeout=self._timeout,
        )
        duration_ms = int((time.perf_counter() - start) * 1000)
        logger.info(
            "search backend responded",
            request_id=request_id,
            source="searxng",
            count=len(results),
            duration_ms=duration_ms,
        )
        if not results and self._jina_search_enabled:
            logger.info(
                "searxng empty — falling back to Jina Search",
                request_id=request_id,
            )
            return await self._search_jina(query, max_results, request_id)
        if not results and self._searxng_fallback_to_duckduckgo:
            logger.info(
                "searxng empty — falling back to direct DDG",
                request_id=request_id,
            )
            return await self._search_duckduckgo(query, max_results, request_id)
        return results, degraded

    async def _search_jina(
        self,
        query: str,
        max_results: int,
        request_id: str,
    ) -> tuple[list[dict[str, Any]], bool]:
        """Search via Jina Search API."""
        logger.info(
            "calling search backend",
            request_id=request_id,
            source="jina",
            query=truncate(query, 200),
            limit=max_results,
        )
        start = time.perf_counter()
        results, degraded = await jina_search(
            query,
            api_key=self._jina_api_key,
            max_results=max_results,
            http_client=self._client,
            timeout=self._timeout,
        )
        duration_ms = int((time.perf_counter() - start) * 1000)
        logger.info(
            "search backend responded",
            request_id=request_id,
            source="jina",
            count=len(results),
            duration_ms=duration_ms,
        )
        return results, degraded

    async def _search_open_websearch(
        self,
        query: str,
        max_results: int,
        request_id: str,
    ) -> tuple[list[dict[str, Any]], bool]:
        """POST to self-hosted open-webSearch daemon."""
        url = f"{self._base_url}/search"
        payload = {"query": query, "limit": max_results}

        logger.info(
            "calling internal search backend",
            request_id=request_id,
            source="open-websearch",
            url=url,
            query=truncate(query, 200),
            limit=max_results,
        )

        start = time.perf_counter()
        try:
            response = await self._client.post(
                url,
                json=payload,
                timeout=self._timeout,
            )
            duration_ms = int((time.perf_counter() - start) * 1000)

            if response.status_code != 200:
                logger.warning(
                    "internal search backend non-200",
                    request_id=request_id,
                    source="open-websearch",
                    status=response.status_code,
                    duration_ms=duration_ms,
                    action="returning_empty",
                )
                return [], True

            data = response.json()
            results = _extract_search_results(data)

            logger.info(
                "internal search backend responded",
                request_id=request_id,
                source="open-websearch",
                status=200,
                count=len(results),
                duration_ms=duration_ms,
            )
            return results, False

        except httpx.TimeoutException:
            duration_ms = int((time.perf_counter() - start) * 1000)
            logger.warning(
                "internal search backend timeout",
                request_id=request_id,
                source="open-websearch",
                duration_ms=duration_ms,
                action="skipped_source",
            )
            return [], True

        except Exception as exc:
            duration_ms = int((time.perf_counter() - start) * 1000)
            logger.error(
                "internal search backend failed",
                request_id=request_id,
                source="open-websearch",
                error=type(exc).__name__,
                message=str(exc),
                duration_ms=duration_ms,
                exc_info=True,
            )
            return [], True

    async def _search_legal_index(
        self,
        query: str,
        max_results: int,
        request_id: str,
    ) -> tuple[list[dict[str, Any]], bool]:
        """Query Postgres full-text search over crawled legal web documents."""
        from crawler.fts import search_documents

        logger.info(
            "calling internal search backend",
            request_id=request_id,
            source="legal-index",
            query=truncate(query, 200),
            limit=max_results,
        )

        start = time.perf_counter()
        try:
            results = await search_documents(
                query=query,
                limit=max_results,
                database_url=self._settings.database_url,
            )
            duration_ms = int((time.perf_counter() - start) * 1000)

            logger.info(
                "internal search backend responded",
                request_id=request_id,
                source="legal-index",
                status=200,
                count=len(results),
                duration_ms=duration_ms,
            )
            return results, False

        except Exception as exc:
            duration_ms = int((time.perf_counter() - start) * 1000)
            logger.error(
                "internal search backend failed",
                request_id=request_id,
                source="legal-index",
                error=type(exc).__name__,
                message=str(exc),
                duration_ms=duration_ms,
                exc_info=True,
            )
            return [], True
