"""Fast MCP dependency checks before expensive platform operations."""

from __future__ import annotations

import httpx

from legal_ai_platform.mcp.base_client import MCPClientError
from legal_ai_platform.mcp.document_client import DocumentMCPClient


async def assert_document_mcp_ready(
    client: DocumentMCPClient,
    *,
    timeout_seconds: float = 5.0,
) -> None:
    """Fail fast before Case 4 sync_policies. Mirrors review_preflight.check_document_mcp."""
    url = f"{client.base_url}/health"
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(timeout_seconds)) as http:
            response = await http.get(url)
            response.raise_for_status()
            data = response.json()
    except Exception as exc:  # noqa: BLE001
        raise MCPClientError(f"document-mcp health check failed: {exc}") from exc
    if data.get("status") != "ok":
        raise MCPClientError(f"document-mcp unhealthy: {data}")
    if data.get("db") != "ok":
        raise MCPClientError("document-mcp Postgres ping failed")
