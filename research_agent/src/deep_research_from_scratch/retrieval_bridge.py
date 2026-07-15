"""Bridge between async RetrievalMCPClient and sync LangGraph search tools."""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextvars
import threading
from collections.abc import Callable, Coroutine
from typing import Any

from deep_research_from_scratch.config import config
from deep_research_from_scratch.mcp_client import RetrievalMCPClient, get_retrieval_client
from deep_research_from_scratch.retrieval_cache import (
    fetch_key,
    get_cached,
    query_key,
    set_cached,
)
from deep_research_from_scratch.source_registry import (
    RetrievedSource,
    normalize_search_hit,
    source_from_fetch,
    sources_from_search_hits,
)

_tenant_id: contextvars.ContextVar[str | None] = contextvars.ContextVar("tenant_id", default=None)
_user_id: contextvars.ContextVar[str | None] = contextvars.ContextVar("user_id", default=None)
_role: contextvars.ContextVar[str | None] = contextvars.ContextVar("role", default=None)
_auth_token: contextvars.ContextVar[str | None] = contextvars.ContextVar("auth_token", default=None)


def set_request_context(
    *,
    tenant_id: str | None = None,
    user_id: str | None = None,
    role: str | None = None,
    auth_token: str | None = None,
) -> None:
    """Set per-request retrieval and auth context."""
    _tenant_id.set(tenant_id)
    if user_id is not None:
        _user_id.set(user_id)
    if role is not None:
        _role.set(role)
    if auth_token is not None:
        _auth_token.set(auth_token)


def get_tenant_id() -> str | None:
    """Return the tenant_id for the current request, if any."""
    return _tenant_id.get()


def get_user_id() -> str | None:
    return _user_id.get()


def get_role() -> str | None:
    return _role.get()


def get_auth_token() -> str | None:
    return _auth_token.get()


def format_retrieval_results(results: list[Any]) -> str:
    """Format retrieval MCP search hits for the research agent."""
    if not results:
        return (
            "No valid search results found. Please try different search queries "
            "or confirm the infra retrieval MCP server is running."
        )

    formatted = "Search results: \n\n"
    for index, raw in enumerate(results, 1):
        result = normalize_search_hit(raw)
        title = result.get("title", "Untitled")
        formatted += f"\n\n--- SOURCE {index}: {title} ---\n"
        url = result.get("url")
        if url:
            formatted += f"URL: {url}\n"
        metadata = result.get("metadata") or {}
        citation = metadata.get("citation")
        tier = metadata.get("authority_tier")
        if citation:
            formatted += f"CITATION: {citation}\n"
        if tier:
            formatted += f"AUTHORITY_TIER: {tier}\n"
        snippet = result.get("text_snippet", "")
        formatted += f"\nSUMMARY:\n{snippet}\n\n"
        formatted += "-" * 80 + "\n"
    return formatted


def format_semantic_results(results: list[dict[str, Any]], *, unavailable: bool = False) -> str:
    """Format semantic search hits for the research agent."""
    if unavailable:
        return (
            "Semantic search unavailable (Postgres/pgvector may be down or unindexed). "
            "Use web_search instead."
        )
    if not results:
        return (
            "No semantic search results found. Try web_search with a more specific query "
            "or fetch_url on a known statute/judgment URL."
        )

    formatted = "Semantic search results:\n\n"
    for index, result in enumerate(results, 1):
        title = result.get("title", "Untitled")
        formatted += f"\n\n--- SEMANTIC SOURCE {index}: {title} ---\n"
        url = result.get("url") or result.get("source_id")
        if url and str(url).startswith("http"):
            formatted += f"URL: {url}\n"
        score = result.get("similarity_score") or result.get("relevance_score")
        if score is not None:
            formatted += f"SIMILARITY: {score}\n"
        snippet = result.get("text_snippet", "")
        formatted += f"\nSUMMARY:\n{snippet}\n\n"
        formatted += "-" * 80 + "\n"
    return formatted


# ── Shared background event loop ─────────────────────────────────────────────
# All retrieval coroutines run on a single long-lived loop in a daemon thread.
# This lets the MCP client keep a persistent, connection-pooled httpx client
# (no fresh TCP/TLS handshake per call) and lets us fan out searches/fetches
# concurrently instead of spinning a new loop + thread for every call.
_loop: asyncio.AbstractEventLoop | None = None
_loop_lock = threading.Lock()


def _run_loop(loop: asyncio.AbstractEventLoop) -> None:
    asyncio.set_event_loop(loop)
    loop.run_forever()


def _get_background_loop() -> asyncio.AbstractEventLoop:
    """Return the process-wide retrieval event loop, starting it if needed."""
    global _loop  # noqa: PLW0603
    loop = _loop
    if loop is not None and loop.is_running():
        return loop
    with _loop_lock:
        loop = _loop
        if loop is not None and loop.is_running():
            return loop
        loop = asyncio.new_event_loop()
        thread = threading.Thread(
            target=_run_loop,
            args=(loop,),
            name="retrieval-mcp-loop",
            daemon=True,
        )
        thread.start()
        _loop = loop
        return loop


def _run_coro_sync(coro: Coroutine[Any, Any, Any]) -> Any:
    """Run a coroutine on the shared background loop, preserving contextvars.

    ``run_coroutine_threadsafe`` would run the task under the loop thread's
    (empty) context, dropping the per-request tenant/auth contextvars. We instead
    schedule the task ourselves with an explicit copy of the caller's context.
    """
    loop = _get_background_loop()
    ctx = contextvars.copy_context()
    result_future: concurrent.futures.Future = concurrent.futures.Future()

    def _schedule() -> None:
        try:
            task = loop.create_task(coro, context=ctx)
        except Exception as exc:  # noqa: BLE001
            result_future.set_exception(exc)
            return

        def _on_done(completed: asyncio.Task) -> None:
            if completed.cancelled():
                result_future.cancel()
                return
            error = completed.exception()
            if error is not None:
                result_future.set_exception(error)
            else:
                result_future.set_result(completed.result())

        task.add_done_callback(_on_done)

    loop.call_soon_threadsafe(_schedule)
    return result_future.result()


async def _gather_bounded(coros: list[Coroutine[Any, Any, Any]]) -> list[Any]:
    """Await coroutines with bounded concurrency, returning results/exceptions."""
    semaphore = asyncio.Semaphore(max(1, config.RETRIEVAL_MAX_CONCURRENCY))

    async def _guard(coro: Coroutine[Any, Any, Any]) -> Any:
        async with semaphore:
            return await coro

    return await asyncio.gather(
        *(_guard(coro) for coro in coros), return_exceptions=True
    )


async def _search_async(
    client: RetrievalMCPClient,
    query: str,
    max_results: int,
) -> tuple[list[dict[str, Any]], list[RetrievedSource]]:
    cache_k = query_key(query)
    cached = get_cached(cache_k, category="query")
    if cached is not None:
        return (
            [normalize_search_hit(h) for h in cached.get("hits", [])],
            [
                RetrievedSource(**s) if isinstance(s, dict) else s
                for s in cached.get("sources", [])
            ],
        )

    hits = await client.search(
        query=query,
        search_type="all",
        max_results=max_results,
        tenant_id=get_tenant_id(),
    )
    hits = [normalize_search_hit(h) for h in hits]
    sources = sources_from_search_hits(hits)
    set_cached(
        cache_k,
        {"hits": hits, "sources": [s.model_dump() for s in sources]},
        category="query",
    )
    return hits, sources


async def _semantic_search_async(
    client: RetrievalMCPClient,
    query: str,
    max_results: int,
) -> tuple[list[dict[str, Any]], list[RetrievedSource], bool]:
    try:
        hits = await client.semantic_search(
            query=query,
            top_k=max_results,
            tenant_id=get_tenant_id(),
        )
    except Exception:  # noqa: BLE001 - graceful degradation
        return [], [], True
    sources = sources_from_search_hits(hits)
    for src in sources:
        src.source_type = "semantic"
    return hits, sources, False


async def _fetch_async(
    client: RetrievalMCPClient,
    url: str,
) -> tuple[dict[str, Any], RetrievedSource | None]:
    cache_k = fetch_key(url)
    cached = get_cached(cache_k, category="fetch")
    if cached is not None:
        data = cached.get("data") or {}
        src_data = cached.get("source")
        src = RetrievedSource(**src_data) if src_data else None
        return data, src

    data = await client.fetch(url=url)
    src = source_from_fetch(url, data, config.DEEP_FETCH_MAX_CHARS)
    # Cache only successful fetches: degraded/blocked results are often
    # transient (429s, flaky bot walls) and caching them would poison the URL
    # for the full fetch TTL across all sessions.
    if src is not None and src.fetched:
        set_cached(
            cache_k,
            {
                "data": data,
                "source": src.model_dump() if src else None,
            },
            category="fetch",
        )
    return data, src


def run_search(query: str, max_results: int) -> tuple[str, list[RetrievedSource]]:
    """Execute keyword search and return formatted text + source registry updates."""
    client = get_retrieval_client()
    hits, sources = _run_coro_sync(_search_async(client, query, max_results))
    return format_retrieval_results(hits), sources


def run_semantic_search(query: str, max_results: int) -> tuple[str, list[RetrievedSource]]:
    """Execute semantic search and return formatted text + source registry updates."""
    client = get_retrieval_client()
    hits, sources, unavailable = _run_coro_sync(
        _semantic_search_async(client, query, max_results)
    )
    return format_semantic_results(hits, unavailable=unavailable), sources


def run_fetch(url: str) -> tuple[str, RetrievedSource | None]:
    """Fetch a URL and return formatted text + source registry update."""
    client = get_retrieval_client()
    data, src = _run_coro_sync(_fetch_async(client, url))
    return format_fetch_result(data, url), src


def run_searches_batch(
    queries: list[tuple[str, int]],
) -> list[tuple[str, list[RetrievedSource]] | Exception]:
    """Run keyword searches concurrently.

    ``queries`` is a list of ``(query, max_results)``. Returns a list aligned to
    the input where each entry is ``(formatted_text, sources)`` or an
    ``Exception`` if that search failed.
    """
    if not queries:
        return []
    client = get_retrieval_client()

    async def _one(query: str, max_results: int) -> tuple[str, list[RetrievedSource]]:
        hits, sources = await _search_async(client, query, max_results)
        return format_retrieval_results(hits), sources

    coros = [_one(query, max_results) for query, max_results in queries]
    return _run_coro_sync(_gather_bounded(coros))


async def search_sources_batch_async(
    queries: list[tuple[str, int]],
) -> list[list[RetrievedSource] | Exception]:
    """Async variant of ``run_searches_batch`` returning only source lists."""
    if not queries:
        return []
    client = get_retrieval_client()

    async def _one(query: str, max_results: int) -> list[RetrievedSource]:
        _hits, sources = await _search_async(client, query, max_results)
        return sources

    return await _gather_bounded(
        [_one(query, max_results) for query, max_results in queries]
    )


def run_fetches_batch(
    urls: list[str],
) -> list[tuple[str, RetrievedSource | None] | Exception]:
    """Fetch multiple URLs concurrently.

    Returns a list aligned to ``urls`` of ``(formatted_text, source)`` or an
    ``Exception`` for fetches that failed.
    """
    if not urls:
        return []
    client = get_retrieval_client()

    async def _one(url: str) -> tuple[str, RetrievedSource | None]:
        data, src = await _fetch_async(client, url)
        return format_fetch_result(data, url), src

    coros = [_one(url) for url in urls]
    return _run_coro_sync(_gather_bounded(coros))


def run_retrieval_tools_batch(
    calls: list[tuple[str, dict[str, Any]]],
) -> list[tuple[str, list[RetrievedSource], dict[str, int]]]:
    """Execute retrieval tool calls (web/semantic search, fetch) concurrently.

    ``calls`` is a list of ``(tool_name, args)``. Returns a list aligned to the
    input of ``(observation_text, sources, counter_updates)``. Failures are
    converted to an explanatory observation string so the agent loop continues.
    """
    if not calls:
        return []
    client = get_retrieval_client()

    async def _one(
        name: str, args: dict[str, Any]
    ) -> tuple[str, list[RetrievedSource], dict[str, int]]:
        try:
            if name == "web_search":
                hits, sources = await _search_async(
                    client, args["query"], int(args.get("max_results", 5))
                )
                return format_retrieval_results(hits), sources, {"search_count": 1}
            if name == "semantic_search":
                hits, sources, unavailable = await _semantic_search_async(
                    client, args["query"], int(args.get("max_results", 5))
                )
                return (
                    format_semantic_results(hits, unavailable=unavailable),
                    sources,
                    {"search_count": 1},
                )
            if name == "fetch_url":
                url = str(args["url"])
                data, src = await _fetch_async(client, url)
                sources = [src] if src else []
                # Only genuinely fetched documents count toward the fetch
                # discipline — degraded/bot-blocked stubs return fetched=False.
                counters = (
                    {"fetch_count": 1} if src is not None and src.fetched else {}
                )
                return format_fetch_result(data, url), sources, counters
        except Exception as exc:  # noqa: BLE001
            return f"Tool '{name}' failed: {exc}", [], {}
        return f"Unsupported retrieval tool: {name}", [], {}

    coros = [_one(name, args) for name, args in calls]
    results = _run_coro_sync(_gather_bounded(coros))

    normalized: list[tuple[str, list[RetrievedSource], dict[str, int]]] = []
    for (name, _args), result in zip(calls, results):
        if isinstance(result, Exception):
            normalized.append((f"Tool '{name}' failed: {result}", [], {}))
        else:
            normalized.append(result)
    return normalized


def make_mcp_search_provider(
    client: RetrievalMCPClient | None = None,
) -> Callable[[str, int, str], str]:
    """Create a sync search callable backed by the infra retrieval MCP server."""

    def provider(query: str, max_results: int, topic: str) -> str:  # noqa: ARG001
        text, _sources = run_search(query, max_results)
        return text

    return provider


def format_fetch_result(data: dict[str, Any], url: str) -> str:
    """Format a fetched page's full text for the research agent."""
    full_text = data.get("full_text", "")
    title = data.get("title") or url
    meta = data.get("metadata") or {}
    if not full_text or "Placeholder" in full_text or meta.get("degraded"):
        return f"Could not retrieve content from {url}. The page may be inaccessible or require authentication."
    limit = config.DEEP_FETCH_MAX_CHARS
    text = full_text[:limit]
    if len(full_text) > limit:
        text += (
            "\n\n[... content truncated — use a more specific fetch or search "
            "for remaining sections ...]"
        )
    return f"--- FULL CONTENT: {title} ---\nURL: {url}\n\n{text}\n" + "-" * 80


def make_mcp_fetch_provider(
    client: RetrievalMCPClient | None = None,
) -> Callable[[str], str]:
    """Create a sync URL fetch callable backed by the infra retrieval MCP server."""

    def provider(url: str) -> str:
        text, _src = run_fetch(url)
        return text

    return provider


def format_memory_results(results: list[dict[str, Any]]) -> str:
    """Format long-term memory matches from the MCP server for the agent."""
    if not results:
        return "No relevant memories found."

    parts = []
    for result in results:
        name = result.get("name", "memory")
        content = result.get("content", "")
        parts.append(f"--- {name} ---\n{content}")
    return "Relevant memories:\n\n" + "\n\n".join(parts)


def make_mcp_memory_search_provider(
    client: RetrievalMCPClient | None = None,
) -> Callable[[str], str]:
    """Create a sync memory-search callable backed by the MCP server."""

    retrieval_client = client or get_retrieval_client()

    def provider(query: str) -> str:
        results = _run_coro_sync(retrieval_client.search_memory(query=query))
        return format_memory_results(results)

    return provider


def make_mcp_memory_save_provider(
    client: RetrievalMCPClient | None = None,
) -> Callable[[str, str, str], str]:
    """Create a sync memory-save callable backed by the MCP server."""

    retrieval_client = client or get_retrieval_client()

    def provider(title: str, content: str, hook: str) -> str:
        data = _run_coro_sync(
            retrieval_client.save_memory(title=title, content=content, hook=hook)
        )
        return data.get("message", f"Memory '{title}' saved.")

    return provider
