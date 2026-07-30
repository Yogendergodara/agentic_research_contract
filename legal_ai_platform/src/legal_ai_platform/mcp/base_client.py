"""Generic MCP client abstraction for HTTP-backed tool servers."""

from __future__ import annotations

import asyncio
import time
from abc import ABC
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

import httpx

from legal_ai_platform.mcp.auth_context import get_outbound_auth_token
from legal_ai_platform.observability.events import Failure, ToolCalled
from legal_ai_platform.observability.hooks import HookRegistry


class MCPClientError(Exception):
    """Raised when an MCP tool call fails after retries."""


# 4xx (other than 408/429) means the request itself is malformed/rejected —
# retrying it just wastes latency and, for non-idempotent writes (save,
# ingest, register), risks duplicate side effects if a retry ever succeeded
# after an ambiguous failure. Only genuinely transient conditions retry.
_RETRYABLE_STATUS_CODES = frozenset({408, 429, 500, 502, 503, 504})


class BaseMCPClient(ABC):
    """Base class for HTTP-backed MCP tool clients.

    Subclasses declare ``server_name`` and tool-specific methods that call
    ``_post``. Retries, timeouts, and observability hooks are handled here.

    By default a fresh ``httpx.AsyncClient`` is created per request. This keeps
    the client safe to use from the sync->async bridge, where each call runs in
    its own short-lived event loop (a single long-lived AsyncClient binds its
    connection pool to one loop and breaks across loops). Inject ``http_client``
    to reuse a pooled client when calling from a single, stable event loop.
    """

    server_name: str = "mcp"

    def __init__(
        self,
        base_url: str,
        *,
        timeout_seconds: float = 30.0,
        max_retries: int = 3,
        hooks: HookRegistry | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self.hooks = hooks or HookRegistry()
        self._injected_client = http_client

    @asynccontextmanager
    async def _acquire_client(self, timeout: float | None = None) -> AsyncIterator[httpx.AsyncClient]:
        """Yield an HTTP client, reusing an injected one or creating a fresh one."""
        if self._injected_client is not None:
            yield self._injected_client
            return
        t = timeout if timeout is not None else self.timeout_seconds
        limits = httpx.Limits(max_connections=20, max_keepalive_connections=10)
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(t), limits=limits
        ) as client:
            yield client

    async def close(self) -> None:
        """Close the injected HTTP client if one was provided and is owned elsewhere.

        Per-call clients close themselves; an injected client is owned by the
        caller, so this is a no-op unless a subclass overrides ownership.
        """
        return None

    def _request_headers(self) -> dict[str, str]:
        """Reuse the current request's already-validated inbound Bearer token.

        retrieval-mcp/document-mcp/reasoning-mcp all require AUTH_REQUIRED=true
        and trust the same shared JWT_SECRET, so the token the Java gateway
        minted for THIS request is equally valid here — no separate service
        token needs to be minted. See mcp/auth_context.py.
        """
        token = get_outbound_auth_token()
        return {"Authorization": f"Bearer {token}"} if token else {}

    async def _post(self, tool_path: str, payload: dict[str, Any], *, timeout: float | None = None) -> dict[str, Any]:
        """POST to a tool endpoint with retries and observability."""
        url = f"{self.base_url}{tool_path}"
        tool_name = tool_path.rsplit("/", 1)[-1]
        last_error: Exception | None = None
        headers = self._request_headers()
        attempts_used = 0

        for attempt in range(1, self.max_retries + 1):
            attempts_used = attempt
            started = time.perf_counter()
            try:
                async with self._acquire_client(timeout=timeout) as client:
                    response = await client.post(url, json=payload, headers=headers)
                    response.raise_for_status()
                    data = response.json()
                latency_ms = (time.perf_counter() - started) * 1000
                self.hooks.emit(
                    ToolCalled(
                        tool_name=tool_name,
                        server=self.server_name,
                        latency_ms=latency_ms,
                        success=True,
                        metadata={"attempt": attempt, "url": url},
                    )
                )
                return data
            except httpx.HTTPStatusError as exc:
                latency_ms = (time.perf_counter() - started) * 1000
                last_error = exc
                status_code = exc.response.status_code
                self.hooks.emit(
                    ToolCalled(
                        tool_name=tool_name,
                        server=self.server_name,
                        latency_ms=latency_ms,
                        success=False,
                        metadata={"attempt": attempt, "error": str(exc), "status_code": status_code},
                    )
                )
                # Non-retryable 4xx: the server rejected this exact request —
                # retrying wastes latency and can duplicate non-idempotent writes.
                if status_code not in _RETRYABLE_STATUS_CODES:
                    break
                if attempt < self.max_retries:
                    await asyncio.sleep(min(0.5 * attempt, 2.0))
            except httpx.TransportError as exc:
                latency_ms = (time.perf_counter() - started) * 1000
                last_error = exc
                self.hooks.emit(
                    ToolCalled(
                        tool_name=tool_name,
                        server=self.server_name,
                        latency_ms=latency_ms,
                        success=False,
                        metadata={"attempt": attempt, "error": str(exc)},
                    )
                )
                if attempt < self.max_retries:
                    await asyncio.sleep(min(0.5 * attempt, 2.0))

        self.hooks.emit(
            Failure(
                operation=f"{self.server_name}.{tool_name}",
                error=str(last_error),
                recoverable=False,
            )
        )
        raise MCPClientError(
            f"{self.server_name} tool '{tool_name}' failed after {attempts_used} attempt(s): {last_error}"
        ) from last_error

    async def health(self) -> dict[str, Any]:
        """Check server health."""
        async with self._acquire_client() as client:
            response = await client.get(f"{self.base_url}/health")
            response.raise_for_status()
            return response.json()
