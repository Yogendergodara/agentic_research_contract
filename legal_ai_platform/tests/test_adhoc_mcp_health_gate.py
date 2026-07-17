"""Tests for Document MCP health gate before Case 4 ingest (Phase 5 P1-6)."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from legal_ai_platform.agents.review.adhoc_test_agent import AdhocTestAgent
from legal_ai_platform.mcp.base_client import MCPClientError
from legal_ai_platform.models.agent import AgentRequest, AgentResponse, PolicyInput
from legal_ai_platform.review_orch.response_envelope import apply_response_envelope


@pytest.mark.asyncio
async def test_adhoc_health_gate_blocks_ingest_when_mcp_unavailable():
    doc_client = MagicMock()
    doc_client.sync_policies = AsyncMock()

    review_agent = MagicMock()
    review_agent.execute = AsyncMock()

    agent = AdhocTestAgent(
        review_agent=review_agent,
        document_client=doc_client,
        health_gate_enabled=True,
    )

    with patch(
        "legal_ai_platform.agents.review.adhoc_test_agent.assert_document_mcp_ready",
        AsyncMock(side_effect=MCPClientError("document-mcp health check failed: connection refused")),
    ) as health_mock:
        response = await agent.execute(
            AgentRequest(
                query="Run test",
                tenant_id="demo",
                thread_id="thread-123",
                contract_text="My contract text",
                policies=[PolicyInput(title="P1", text="Policy text 1")],
            )
        )

    health_mock.assert_awaited_once()
    assert response.success is False
    assert "Adhoc policy ingest failed" in (response.error or "")
    assert "document-mcp unavailable" in (response.error or "")
    doc_client.sync_policies.assert_not_called()
    review_agent.execute.assert_not_called()

    envelope = apply_response_envelope(response, review_mode="adhoc_test")
    assert envelope.error_code == "ADHOC_INGEST_FAILED"
    assert envelope.response_usable is False


@pytest.mark.asyncio
async def test_adhoc_health_gate_proceeds_when_mcp_ok():
    doc_id = uuid4()
    doc_client = MagicMock()
    doc_client.sync_policies = AsyncMock()
    from document_core.schemas.policy_sync import PolicySyncResult, SyncPoliciesPreflight, SyncPoliciesResponse

    doc_client.sync_policies.return_value = SyncPoliciesResponse(
        tenant_id="demo",
        policies=[
            PolicySyncResult(
                policy_ref="adhoc-policy-temp-1",
                document_id=str(doc_id),
                title="P1",
                parent_count=1,
                structure_confidence="high",
            )
        ],
        preflight=SyncPoliciesPreflight(policies_synced=1, tombstoned_count=0),
    )
    doc_client.delete_policy = AsyncMock()

    review_agent = MagicMock()
    review_agent.execute = AsyncMock(
        return_value=AgentResponse(
            agent="review",
            task_type="review",
            output="mock-report",
            success=True,
            artifacts={"report": {"findings": []}},
        )
    )

    agent = AdhocTestAgent(
        review_agent=review_agent,
        document_client=doc_client,
        health_gate_enabled=True,
    )

    with patch(
        "legal_ai_platform.agents.review.adhoc_test_agent.assert_document_mcp_ready",
        AsyncMock(),
    ) as health_mock:
        response = await agent.execute(
            AgentRequest(
                query="Run test",
                tenant_id="demo",
                thread_id="thread-123",
                contract_text="My contract text",
                policies=[PolicyInput(title="P1", text="Policy text 1")],
            )
        )

    health_mock.assert_awaited_once()
    assert response.success is True
    doc_client.sync_policies.assert_awaited_once()
    review_agent.execute.assert_awaited_once()


@pytest.mark.asyncio
async def test_adhoc_health_gate_skipped_on_reuse_ingest():
    doc_client = MagicMock()
    doc_client.sync_policies = AsyncMock()

    review_agent = MagicMock()
    review_agent.execute = AsyncMock(
        return_value=AgentResponse(
            agent="review",
            task_type="review",
            output="mock-report",
            success=True,
            artifacts={"report": {"findings": []}},
        )
    )

    agent = AdhocTestAgent(
        review_agent=review_agent,
        document_client=doc_client,
        health_gate_enabled=True,
    )

    policy_id = str(uuid4())
    with patch(
        "legal_ai_platform.agents.review.adhoc_test_agent.assert_document_mcp_ready",
        AsyncMock(),
    ) as health_mock:
        response = await agent.execute(
            AgentRequest(
                query="Run test",
                tenant_id="demo",
                thread_id="thread-123",
                contract_document_id=str(uuid4()),
                policy_document_ids=[policy_id],
                context={
                    "adhoc_run_key": "adhoc-run-1",
                    "adhoc_policy_document_ids": [policy_id],
                },
            )
        )

    health_mock.assert_not_called()
    doc_client.sync_policies.assert_not_called()
    assert response.success is True


@pytest.mark.asyncio
async def test_adhoc_health_gate_disabled_skips_probe():
    doc_id = uuid4()
    doc_client = MagicMock()
    doc_client.sync_policies = AsyncMock()
    from document_core.schemas.policy_sync import PolicySyncResult, SyncPoliciesPreflight, SyncPoliciesResponse

    doc_client.sync_policies.return_value = SyncPoliciesResponse(
        tenant_id="demo",
        policies=[
            PolicySyncResult(
                policy_ref="adhoc-policy-temp-1",
                document_id=str(doc_id),
                title="P1",
                parent_count=1,
                structure_confidence="high",
            )
        ],
        preflight=SyncPoliciesPreflight(policies_synced=1, tombstoned_count=0),
    )
    doc_client.delete_policy = AsyncMock()

    review_agent = MagicMock()
    review_agent.execute = AsyncMock(
        return_value=AgentResponse(
            agent="review",
            task_type="review",
            output="mock-report",
            success=True,
            artifacts={"report": {"findings": []}},
        )
    )

    agent = AdhocTestAgent(
        review_agent=review_agent,
        document_client=doc_client,
        health_gate_enabled=False,
    )

    with patch(
        "legal_ai_platform.agents.review.adhoc_test_agent.assert_document_mcp_ready",
        AsyncMock(),
    ) as health_mock:
        response = await agent.execute(
            AgentRequest(
                query="Run test",
                tenant_id="demo",
                thread_id="thread-123",
                contract_text="My contract text",
                policies=[PolicyInput(title="P1", text="Policy text 1")],
            )
        )

    health_mock.assert_not_called()
    assert response.success is True
    doc_client.sync_policies.assert_awaited_once()
