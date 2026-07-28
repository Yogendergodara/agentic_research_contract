"""M1 — MCP client releases concurrency slot between retry attempts."""

from __future__ import annotations

import asyncio
import time

import httpx
import pytest

from review_agent.clients.document_client import DocumentMCPClient
from review_agent.errors import MCPUnreachableError
from review_agent.resilience.mcp_limiter import reset_mcp_limiter


@pytest.fixture(autouse=True)
def _reset_limiter(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("MCP_GLOBAL_CONCURRENCY", "1")
    monkeypatch.setenv("MCP_SEMAPHORE_ACQUIRE_TIMEOUT_SECONDS", "2")
    monkeypatch.setenv("MCP_SEMAPHORE_ACQUIRE_WARN_SECONDS", "0.05")
    from review_agent.config import get_settings

    get_settings.cache_clear()
    reset_mcp_limiter()
    yield
    reset_mcp_limiter()
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_slot_released_during_wait_healthy_after_read_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Timed-out call must not hold the slot while _wait_healthy runs."""
    call_n = {"n": 0}
    wait_entered = asyncio.Event()
    second_done = asyncio.Event()
    wait_finished_at: dict[str, float] = {}
    second_done_at: dict[str, float] = {}

    async def transport_handler(request: httpx.Request) -> httpx.Response:
        call_n["n"] += 1
        # First in-flight request attempt times out; later attempts / second client OK.
        if call_n["n"] == 1:
            raise httpx.ReadTimeout("catalog slow", request=request)
        return httpx.Response(200, json={"ok": True})

    async def slow_wait_healthy(self: DocumentMCPClient, max_wait: float = 15.0) -> None:
        wait_entered.set()
        # Stay in wait until the concurrent second request finishes (proves slot free).
        await asyncio.wait_for(second_done.wait(), timeout=2.0)
        wait_finished_at["t"] = time.monotonic()

    monkeypatch.setattr(DocumentMCPClient, "_wait_healthy", slow_wait_healthy)

    transport = httpx.MockTransport(transport_handler)
    http_a = httpx.AsyncClient(transport=transport, base_url="http://mcp.test")
    http_b = httpx.AsyncClient(transport=transport, base_url="http://mcp.test")
    client_a = DocumentMCPClient(
        "http://mcp.test", http_client=http_a, max_retries=2
    )
    client_b = DocumentMCPClient(
        "http://mcp.test", http_client=http_b, max_retries=1
    )

    async def first() -> httpx.Response:
        return await client_a._request("POST", "/tools/search_policy_catalog")

    async def second() -> None:
        await wait_entered.wait()
        await client_b._request("GET", "/health")
        second_done_at["t"] = time.monotonic()
        second_done.set()

    t_first, _ = await asyncio.gather(first(), second())
    assert t_first.status_code == 200
    assert second_done_at["t"] <= wait_finished_at["t"] + 1e-6

    await client_a.aclose()
    await client_b.aclose()


@pytest.mark.asyncio
async def test_read_timeout_exhausts_retries_raises_unreachable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def always_timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("still slow", request=request)

    async def noop_wait(self: DocumentMCPClient, max_wait: float = 15.0) -> None:
        return None

    monkeypatch.setattr(DocumentMCPClient, "_wait_healthy", noop_wait)
    transport = httpx.MockTransport(always_timeout)
    http_client = httpx.AsyncClient(transport=transport, base_url="http://mcp.test")
    client = DocumentMCPClient(
        "http://mcp.test", http_client=http_client, max_retries=2
    )
    with pytest.raises(MCPUnreachableError, match="unreachable after 2"):
        await client._request("POST", "/tools/search_policy_catalog")
    await client.aclose()
