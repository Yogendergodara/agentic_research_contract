"""Unit tests for assert_document_mcp_ready (Phase 5 P1-6)."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from legal_ai_platform.mcp.base_client import MCPClientError
from legal_ai_platform.services.mcp_health import assert_document_mcp_ready


@pytest.mark.asyncio
async def test_assert_document_mcp_ready_accepts_ok_health():
    client = MagicMock()
    client.base_url = "http://localhost:8003"

    with patch("legal_ai_platform.services.mcp_health.httpx.AsyncClient") as client_cls:
        http = AsyncMock()
        response = MagicMock()
        response.json.return_value = {"status": "ok", "db": "ok"}
        response.raise_for_status = MagicMock()
        http.get = AsyncMock(return_value=response)
        client_cls.return_value.__aenter__.return_value = http

        await assert_document_mcp_ready(client, timeout_seconds=5.0)

    http.get.assert_awaited_once_with("http://localhost:8003/health")


@pytest.mark.asyncio
async def test_assert_document_mcp_ready_rejects_unhealthy_status():
    client = MagicMock()
    client.base_url = "http://localhost:8003"

    with patch("legal_ai_platform.services.mcp_health.httpx.AsyncClient") as client_cls:
        http = AsyncMock()
        response = MagicMock()
        response.json.return_value = {"status": "degraded", "db": "ok"}
        response.raise_for_status = MagicMock()
        http.get = AsyncMock(return_value=response)
        client_cls.return_value.__aenter__.return_value = http

        with pytest.raises(MCPClientError, match="document-mcp unhealthy"):
            await assert_document_mcp_ready(client, timeout_seconds=5.0)
