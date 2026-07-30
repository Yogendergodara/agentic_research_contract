"""Tests for adhoc policy cleanup (idempotent + concurrent deletes)."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from document_core.schemas.registry import DeletePolicyResult
from legal_ai_platform.mcp.base_client import MCPClientError
from legal_ai_platform.services.adhoc_policy_cleanup import cleanup_adhoc_policies


@pytest.mark.asyncio
async def test_cleanup_skips_non_adhoc_refs():
    client = MagicMock()
    client.delete_policy = AsyncMock()
    result = await cleanup_adhoc_policies(
        "demo",
        ["prod-policy-1", "query-review-thread-1", "adhoc-policy-ok"],
        client,
    )
    assert result["skipped"] == ["prod-policy-1", "query-review-thread-1"]
    assert result["cleaned"] == ["adhoc-policy-ok"]
    assert result["failed"] == []
    client.delete_policy.assert_awaited_once_with("demo", "adhoc-policy-ok")


@pytest.mark.asyncio
async def test_cleanup_treats_404_as_cleaned():
    client = MagicMock()
    client.delete_policy = AsyncMock(
        side_effect=MCPClientError(
            "document-mcp tool 'delete_policy' failed after 1 attempt(s): "
            "Client error '404 Not Found'"
        )
    )
    result = await cleanup_adhoc_policies(
        "demo",
        ["adhoc-policy-gone"],
        client,
    )
    assert result["cleaned"] == ["adhoc-policy-gone"]
    assert result["failed"] == []


@pytest.mark.asyncio
async def test_cleanup_parallel_success():
    client = MagicMock()
    client.delete_policy = AsyncMock(
        side_effect=lambda _tenant, ref: DeletePolicyResult(
            tenant_id="demo",
            policy_ref=ref,
            document_id=uuid4(),
            index_status="deleted",
        )
    )
    refs = [f"adhoc-policy-{i}" for i in range(5)]
    result = await cleanup_adhoc_policies("demo", refs, client)
    assert sorted(result["cleaned"]) == sorted(refs)
    assert result["failed"] == []
    assert client.delete_policy.await_count == 5


@pytest.mark.asyncio
async def test_cleanup_hard_failure_recorded():
    client = MagicMock()
    client.delete_policy = AsyncMock(side_effect=RuntimeError("db down"))
    result = await cleanup_adhoc_policies(
        "demo",
        ["adhoc-policy-x"],
        client,
    )
    assert result["cleaned"] == []
    assert len(result["failed"]) == 1
    assert result["failed"][0]["ref"] == "adhoc-policy-x"
