"""Tests for AdhocTestAgent (Case 4) and associated adhoc ingest services."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from document_core.schemas.policy_sync import (
    PolicySyncResult,
    SyncPoliciesPreflight,
    SyncPoliciesResponse,
)
from document_core.schemas.registry import DeletePolicyResult
from legal_ai_platform.agents.review.adhoc_test_agent import AdhocTestAgent
from legal_ai_platform.models.agent import AgentRequest, AgentResponse, PolicyInput
from legal_ai_platform.services.adhoc_ingest import AdhocIngestError


@pytest.fixture(autouse=True)
def _bypass_mcp_health_gate_for_legacy_tests(monkeypatch):
    """Existing Case 4 tests target ingest/cleanup; health gate tested separately."""
    monkeypatch.setattr(
        "legal_ai_platform.agents.review.adhoc_test_agent.assert_document_mcp_ready",
        AsyncMock(),
    )


def _sync_response(*, tenant_id: str, doc_id, ref: str, title: str) -> SyncPoliciesResponse:
    return SyncPoliciesResponse(
        tenant_id=tenant_id,
        policies=[
            PolicySyncResult(
                policy_ref=ref,
                document_id=str(doc_id),
                title=title,
                parent_count=1,
                structure_confidence="high",
            )
        ],
        preflight=SyncPoliciesPreflight(policies_synced=1, tombstoned_count=0),
    )


@pytest.mark.asyncio
async def test_adhoc_test_agent_success_flow():
    # Mock DocumentMCPClient
    doc_client = MagicMock()
    doc_id1 = uuid4()
    doc_id2 = uuid4()

    doc_client.sync_policies = AsyncMock()
    doc_client.sync_policies.side_effect = [
        _sync_response(tenant_id="demo", doc_id=doc_id1, ref="adhoc-policy-temp-1", title="P1"),
        _sync_response(tenant_id="demo", doc_id=doc_id2, ref="adhoc-policy-temp-2", title="P2"),
    ]

    doc_client.delete_policy = AsyncMock(
        return_value=DeletePolicyResult(
            tenant_id="demo",
            policy_ref="temp",
            document_id=uuid4(),
            index_status="deleted",
        )
    )

    # Mock ReviewAgent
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
    )

    request = AgentRequest(
        query="Run test",
        tenant_id="demo",
        thread_id="thread-123",
        contract_text="My contract text",
        policies=[
            PolicyInput(title="P1", text="Policy text 1"),
            PolicyInput(title="P2", text="Policy text 2"),
        ],
    )

    response = await agent.execute(request)

    assert response.success is True
    assert response.output == "mock-report"
    assert response.artifacts["adhoc_ingest"]["storage_thread_id"] == response.artifacts["adhoc_ingest"]["adhoc_run_key"]

    # Verify ingest calls
    assert doc_client.sync_policies.call_count == 2

    # Verify review agent execution
    review_agent.execute.assert_awaited_once()
    called_req = review_agent.execute.call_args[0][0]
    assert called_req.policy_document_ids == [str(doc_id1), str(doc_id2)]
    assert called_req.policy_source == "session"
    assert called_req.thread_id.startswith("thread-123-")

    # Verify cleanup was triggered since persist is False by default
    assert doc_client.delete_policy.call_count == 2
    ac = response.artifacts["adhoc_cleanup"]
    assert ac["attempted"] is True
    assert ac["skipped_reason"] is None
    assert ac["policies_cleaned"] is True
    # Success path: AdhocTestAgent does not delete contract temp (ReviewAgent does)
    assert ac["contract_temp_cleaned"] is False


@pytest.mark.asyncio
async def test_adhoc_test_agent_preserves_review_trust_artifacts():
    """Case 4 merges ReviewAgent artifacts; Phase 0 trust fields must pass through."""
    doc_client = MagicMock()
    doc_client.sync_policies = AsyncMock(
        return_value=_sync_response(
            tenant_id="demo",
            doc_id=uuid4(),
            ref="adhoc-policy-temp-1",
            title="P1",
        )
    )
    doc_client.delete_policy = AsyncMock(
        return_value=DeletePolicyResult(
            tenant_id="demo",
            policy_ref="temp",
            document_id=uuid4(),
            index_status="deleted",
        )
    )

    review_agent = MagicMock()
    review_agent.execute = AsyncMock(
        return_value=AgentResponse(
            agent="review",
            task_type="review",
            output="incomplete report",
            success=True,
            artifacts={
                "report": {"findings": []},
                "incomplete": True,
                "incomplete_reasons": ["grounding branch failed (fail-open)"],
                "degraded": False,
                "degraded_reasons": [],
                "response_usable": False,
            },
        )
    )

    agent = AdhocTestAgent(review_agent=review_agent, document_client=doc_client)
    request = AgentRequest(
        query="Run test",
        tenant_id="demo",
        thread_id="thread-trust",
        contract_text="Contract body",
        policies=[PolicyInput(title="P1", text="Policy body")],
    )

    response = await agent.execute(request)

    assert response.artifacts["incomplete"] is True
    assert response.artifacts["incomplete_reasons"] == [
        "grounding branch failed (fail-open)"
    ]
    assert response.artifacts["degraded"] is False
    assert response.artifacts["response_usable"] is False
    assert "adhoc_ingest" in response.artifacts


@pytest.mark.asyncio
async def test_adhoc_test_agent_persist_skips_cleanup():
    doc_client = MagicMock()
    doc_client.sync_policies = AsyncMock(
        return_value=_sync_response(
            tenant_id="demo",
            doc_id=uuid4(),
            ref="adhoc-policy-temp-1",
            title="P1",
        )
    )
    doc_client.delete_policy = AsyncMock()

    review_agent = MagicMock()
    review_agent.execute = AsyncMock(
        return_value=AgentResponse(
            agent="review",
            task_type="review",
            output="ok",
            success=True,
        )
    )

    agent = AdhocTestAgent(
        review_agent=review_agent,
        document_client=doc_client,
    )

    request = AgentRequest(
        query="Run test",
        tenant_id="demo",
        thread_id="thread-123",
        contract_text="My contract text",
        policies=[PolicyInput(title="P1", text="Policy text 1")],
        persist=True,  # Set persist=True to skip cleanup
    )

    response = await agent.execute(request)
    assert response.success is True
    assert doc_client.delete_policy.call_count == 0
    assert response.artifacts["adhoc_cleanup"]["skipped_reason"] == "persist_true"
    assert response.artifacts["adhoc_cleanup"]["attempted"] is False
    assert response.artifacts["adhoc_ingest"]["storage_thread_id"]


@pytest.mark.asyncio
async def test_adhoc_test_agent_review_failure_cleans_up_when_not_persisting():
    doc_client = MagicMock()
    doc_id = uuid4()
    doc_client.sync_policies = AsyncMock(
        return_value=_sync_response(
            tenant_id="demo",
            doc_id=doc_id,
            ref="adhoc-policy-temp-1",
            title="P1",
        )
    )
    doc_client.delete_policy = AsyncMock(
        return_value=DeletePolicyResult(
            tenant_id="demo",
            policy_ref="temp",
            document_id=uuid4(),
            index_status="deleted",
        )
    )

    review_agent = MagicMock()
    review_agent.execute = AsyncMock(
        return_value=AgentResponse(
            agent="review",
            task_type="review",
            success=False,
            error="review graph failed",
        )
    )

    agent = AdhocTestAgent(review_agent=review_agent, document_client=doc_client)
    response = await agent.execute(
        AgentRequest(
            query="Run test",
            tenant_id="demo",
            thread_id="thread-123",
            contract_text="My contract text",
            policies=[PolicyInput(title="P1", text="Policy text 1")],
        )
    )

    assert response.success is False
    assert doc_client.delete_policy.call_count == 2
    assert response.artifacts.get("policy_cleanup", {}).get("cleaned")
    assert response.artifacts.get("contract_cleanup", {}).get("contract_ref", "").startswith("query-review-")
    ac = response.artifacts["adhoc_cleanup"]
    assert ac["attempted"] is True
    assert ac["policies_cleaned"] is True
    assert ac["contract_temp_cleaned"] is True
    assert ac["skipped_reason"] is None


@pytest.mark.asyncio
async def test_adhoc_test_agent_reuse_ingest_skips_sync_policies():
    doc_id = str(uuid4())
    doc_client = MagicMock()
    doc_client.sync_policies = AsyncMock()
    doc_client.delete_policy = AsyncMock(
        return_value=DeletePolicyResult(
            tenant_id="demo",
            policy_ref="temp",
            document_id=uuid4(),
            index_status="deleted",
        )
    )

    review_agent = MagicMock()
    review_agent.execute = AsyncMock(
        return_value=AgentResponse(
            agent="review",
            task_type="review",
            output="ok",
            success=True,
        )
    )

    agent = AdhocTestAgent(review_agent=review_agent, document_client=doc_client)
    prior_key = "thread-123-abc-prior01"
    response = await agent.execute(
        AgentRequest(
            query="Re-run review",
            tenant_id="demo",
            thread_id="thread-123",
            contract_text="My contract text",
            context={
                "adhoc_run_key": prior_key,
                "adhoc_reuse_ingest": True,
                "adhoc_policy_document_ids": [doc_id],
                "adhoc_policy_refs": [f"adhoc-policy-{prior_key}-1"],
            },
        )
    )

    assert response.success is True
    doc_client.sync_policies.assert_not_called()
    assert response.artifacts["adhoc_ingest"]["reused_ingest"] is True
    assert response.artifacts["adhoc_ingest"]["adhoc_run_key"] == prior_key
    called_req = review_agent.execute.call_args[0][0]
    assert called_req.policy_document_ids == [doc_id]
    assert called_req.thread_id == prior_key
    # Default persist=false must NOT wipe shared reused indexes
    doc_client.delete_policy.assert_not_called()
    assert response.artifacts["adhoc_cleanup"]["skipped_reason"] == "reused_ingest"
    assert response.artifacts["adhoc_cleanup"]["attempted"] is False


@pytest.mark.asyncio
async def test_reuse_persist_false_does_not_delete_policies():
    """C4-2: reuse + persist=false → zero deletes."""
    doc_id = str(uuid4())
    doc_client = MagicMock()
    doc_client.sync_policies = AsyncMock()
    doc_client.delete_policy = AsyncMock()
    review_agent = MagicMock()
    review_agent.execute = AsyncMock(
        return_value=AgentResponse(
            agent="review",
            task_type="review",
            output="ok",
            success=True,
        )
    )
    agent = AdhocTestAgent(review_agent=review_agent, document_client=doc_client)
    prior_key = "thread-reuse-key-01"
    response = await agent.execute(
        AgentRequest(
            query="Re-run",
            tenant_id="demo",
            thread_id="thread-123",
            contract_text="My contract text",
            persist=False,
            context={
                "adhoc_run_key": prior_key,
                "adhoc_reuse_ingest": True,
                "adhoc_policy_document_ids": [doc_id],
                "adhoc_policy_refs": [f"adhoc-policy-{prior_key}-1"],
            },
        )
    )
    assert response.success is True
    doc_client.delete_policy.assert_not_called()
    assert response.artifacts["adhoc_cleanup"]["skipped_reason"] == "reused_ingest"
    assert response.artifacts["adhoc_cleanup"]["policies_cleaned"] is False
    assert response.artifacts["adhoc_cleanup"]["contract_temp_cleaned"] is False


@pytest.mark.asyncio
async def test_fresh_persist_false_failure_cleans_policies_and_text_contract():
    """Fresh ingest + failure + text-only → policies + query-review temp cleaned."""
    doc_client = MagicMock()
    doc_id = uuid4()
    doc_client.sync_policies = AsyncMock(
        return_value=_sync_response(
            tenant_id="demo",
            doc_id=doc_id,
            ref="adhoc-policy-temp-1",
            title="P1",
        )
    )
    doc_client.delete_policy = AsyncMock(
        return_value=DeletePolicyResult(
            tenant_id="demo",
            policy_ref="temp",
            document_id=uuid4(),
            index_status="deleted",
        )
    )
    review_agent = MagicMock()
    review_agent.execute = AsyncMock(
        return_value=AgentResponse(
            agent="review",
            task_type="review",
            success=False,
            error="boom",
        )
    )
    agent = AdhocTestAgent(review_agent=review_agent, document_client=doc_client)
    response = await agent.execute(
        AgentRequest(
            query="Run",
            tenant_id="demo",
            thread_id="thread-fail",
            contract_text="pasted contract only",
            policies=[PolicyInput(title="P1", text="policy")],
            persist=False,
        )
    )
    assert response.success is False
    assert doc_client.delete_policy.call_count == 2
    refs = [c.args[1] for c in doc_client.delete_policy.await_args_list]
    assert any(r.startswith("adhoc-policy-") for r in refs)
    assert any(r.startswith("query-review-") for r in refs)
    ac = response.artifacts["adhoc_cleanup"]
    assert ac["attempted"] is True
    assert ac["policies_cleaned"] is True
    assert ac["contract_temp_cleaned"] is True


@pytest.mark.asyncio
async def test_fresh_persist_false_never_deletes_contract_document_id():
    """Id-only contract path: never call cleanup_inline_contract / query-review delete."""
    policy_doc = uuid4()
    contract_doc = str(uuid4())
    doc_client = MagicMock()
    doc_client.sync_policies = AsyncMock(
        return_value=_sync_response(
            tenant_id="demo",
            doc_id=policy_doc,
            ref="adhoc-policy-temp-1",
            title="P1",
        )
    )
    doc_client.delete_policy = AsyncMock(
        return_value=DeletePolicyResult(
            tenant_id="demo",
            policy_ref="temp",
            document_id=uuid4(),
            index_status="deleted",
        )
    )
    review_agent = MagicMock()
    review_agent.execute = AsyncMock(
        return_value=AgentResponse(
            agent="review",
            task_type="review",
            success=False,
            error="review failed",
        )
    )
    agent = AdhocTestAgent(review_agent=review_agent, document_client=doc_client)
    response = await agent.execute(
        AgentRequest(
            query="Run",
            tenant_id="demo",
            thread_id="thread-id-only",
            contract_document_id=contract_doc,
            # no contract_text
            policies=[PolicyInput(title="P1", text="policy")],
            persist=False,
        )
    )
    assert response.success is False
    # Only policy cleanup — never query-review / never the real contract id
    assert doc_client.delete_policy.call_count == 1
    deleted_ref = doc_client.delete_policy.call_args[0][1]
    assert deleted_ref.startswith("adhoc-policy-")
    assert not deleted_ref.startswith("query-review-")
    assert contract_doc not in deleted_ref
    assert "contract_cleanup" not in (response.artifacts or {})
    ac = response.artifacts["adhoc_cleanup"]
    assert ac["attempted"] is True
    assert ac["policies_cleaned"] is True
    assert ac["contract_temp_cleaned"] is False


@pytest.mark.asyncio
async def test_persist_true_skips_cleanup():
    doc_client = MagicMock()
    doc_client.sync_policies = AsyncMock(
        return_value=_sync_response(
            tenant_id="demo",
            doc_id=uuid4(),
            ref="adhoc-policy-temp-1",
            title="P1",
        )
    )
    doc_client.delete_policy = AsyncMock()
    review_agent = MagicMock()
    review_agent.execute = AsyncMock(
        return_value=AgentResponse(
            agent="review",
            task_type="review",
            output="ok",
            success=True,
        )
    )
    agent = AdhocTestAgent(review_agent=review_agent, document_client=doc_client)
    response = await agent.execute(
        AgentRequest(
            query="Run",
            tenant_id="demo",
            thread_id="thread-persist",
            contract_text="contract",
            policies=[PolicyInput(title="P1", text="policy")],
            persist=True,
        )
    )
    assert response.success is True
    doc_client.delete_policy.assert_not_called()
    assert response.artifacts["adhoc_cleanup"]["skipped_reason"] == "persist_true"


@pytest.mark.asyncio
async def test_artifact_has_storage_thread_id():
    doc_client = MagicMock()
    doc_client.sync_policies = AsyncMock(
        return_value=_sync_response(
            tenant_id="demo",
            doc_id=uuid4(),
            ref="adhoc-policy-temp-1",
            title="P1",
        )
    )
    doc_client.delete_policy = AsyncMock(
        return_value=DeletePolicyResult(
            tenant_id="demo",
            policy_ref="temp",
            document_id=uuid4(),
            index_status="deleted",
        )
    )
    review_agent = MagicMock()
    review_agent.execute = AsyncMock(
        return_value=AgentResponse(
            agent="review",
            task_type="review",
            output="ok",
            success=True,
        )
    )
    agent = AdhocTestAgent(review_agent=review_agent, document_client=doc_client)
    response = await agent.execute(
        AgentRequest(
            query="Run",
            tenant_id="demo",
            thread_id="thread-storage",
            contract_text="contract",
            policies=[PolicyInput(title="P1", text="policy")],
        )
    )
    ingest = response.artifacts["adhoc_ingest"]
    assert ingest["storage_thread_id"]
    assert ingest["storage_thread_id"] == ingest["adhoc_run_key"]
    assert "adhoc_cleanup" in response.artifacts


@pytest.mark.asyncio
async def test_adhoc_test_agent_partial_failure_rollback():
    doc_client = MagicMock()
    doc_id = uuid4()
    doc_client.sync_policies = AsyncMock()
    doc_client.sync_policies.side_effect = [
        _sync_response(
            tenant_id="demo",
            doc_id=doc_id,
            ref="adhoc-policy-thread-123-temp-1",
            title="P1",
        ),
        RuntimeError("MCP server is down"),
    ]
    doc_client.delete_policy = AsyncMock(
        return_value=DeletePolicyResult(
            tenant_id="demo",
            policy_ref="temp",
            document_id=uuid4(),
            index_status="deleted",
        )
    )

    review_agent = MagicMock()
    agent = AdhocTestAgent(
        review_agent=review_agent,
        document_client=doc_client,
        health_gate_enabled=False,
    )

    request = AgentRequest(
        query="Run test",
        tenant_id="demo",
        thread_id="thread-123",
        contract_text="My contract text",
        policies=[
            PolicyInput(title="P1", text="Policy text 1"),
            PolicyInput(title="P2", text="Policy text 2"),
        ],
    )

    response = await agent.execute(request)
    assert response.success is False
    assert "MCP server is down" in response.error

    # Should call sync_policies twice; first policy ingested before second fails
    assert doc_client.sync_policies.call_count == 2

    # Rollback should clean up the first policy ref
    doc_client.delete_policy.assert_awaited_once()
    called_ref = doc_client.delete_policy.call_args[0][1]
    assert called_ref.startswith("adhoc-policy-thread-123-")


@pytest.mark.asyncio
async def test_adhoc_reuse_contract_document_id_without_text():
    doc_id = str(uuid4())
    policy_id = str(uuid4())
    doc_client = MagicMock()
    doc_client.delete_policy = AsyncMock(
        return_value=DeletePolicyResult(
            tenant_id="demo",
            policy_ref="temp",
            document_id=uuid4(),
            index_status="deleted",
        )
    )
    review_agent = MagicMock()
    review_agent.execute = AsyncMock(
        return_value=AgentResponse(
            agent="review",
            task_type="review",
            output="ok",
            success=True,
            artifacts={"contract_document_id": doc_id},
        )
    )
    agent = AdhocTestAgent(review_agent=review_agent, document_client=doc_client)
    prior_key = "prior-run-key"
    response = await agent.execute(
        AgentRequest(
            query="Re-run",
            tenant_id="demo",
            thread_id="thread-123",
            context={
                "adhoc_run_key": prior_key,
                "adhoc_reuse_ingest": True,
                "adhoc_policy_document_ids": [policy_id],
                "adhoc_policy_refs": [f"adhoc-policy-{prior_key}-1"],
                "session": {
                    "matter": {
                        "adhoc": {
                            "adhoc_run_key": prior_key,
                            "policy_document_ids": [policy_id],
                            "policy_refs": [f"adhoc-policy-{prior_key}-1"],
                            "contract_document_id": doc_id,
                        }
                    }
                },
            },
        )
    )
    assert response.success is True
    called_req = review_agent.execute.call_args[0][0]
    assert called_req.contract_document_id == doc_id
    assert not called_req.contract_text


@pytest.mark.asyncio
async def test_adhoc_cleanup_warnings_on_partial_delete_failure():
    doc_client = MagicMock()
    doc_id = uuid4()
    doc_client.sync_policies = AsyncMock(
        return_value=_sync_response(
            tenant_id="demo",
            doc_id=doc_id,
            ref="adhoc-policy-temp-1",
            title="P1",
        )
    )
    doc_client.delete_policy = AsyncMock(side_effect=RuntimeError("delete failed"))
    review_agent = MagicMock()
    review_agent.execute = AsyncMock(
        return_value=AgentResponse(
            agent="review",
            task_type="review",
            output="report",
            success=True,
        )
    )
    agent = AdhocTestAgent(review_agent=review_agent, document_client=doc_client)
    response = await agent.execute(
        AgentRequest(
            query="Run",
            tenant_id="demo",
            thread_id="thread-123",
            contract_text="contract",
            policies=[PolicyInput(title="P1", text="policy")],
        )
    )
    assert response.success is True
    assert response.artifacts.get("adhoc_cleanup_incomplete") is True
    assert response.artifacts.get("cleanup_warnings")
