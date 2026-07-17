"""Tests for adhoc policy ingest service (resolve keys, ingest loop, rollback)."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from document_core.schemas.policy_sync import (
    PolicySyncResult,
    SyncPoliciesPreflight,
    SyncPoliciesResponse,
)
from legal_ai_platform.models.agent import AgentRequest, PolicyInput
from legal_ai_platform.services.adhoc_ingest import (
    AdhocIngestError,
    ingest_adhoc_policies,
    resolve_adhoc_run_context,
    resolve_adhoc_run_key,
    reuse_adhoc_ingest,
    slug_thread_base,
)


def test_slug_thread_base():
    assert slug_thread_base("Thread-ABC_123") == "thread-abc-123-b53cf9"
    assert len(slug_thread_base("---")) == 6


def test_resolve_adhoc_run_key():
    req = AgentRequest(thread_id="t1")
    key = resolve_adhoc_run_key(req, request_nonce="abcdefgh")
    assert key == "t1-628b49-abcdefgh"

    req_empty = AgentRequest()
    with pytest.raises(ValueError, match="thread_id or context.adhoc_run_id is required"):
        resolve_adhoc_run_key(req_empty, request_nonce="abcdefgh")


def test_resolve_adhoc_run_key_two_concurrent_different_nonces():
    req = AgentRequest(thread_id="t1")
    key1 = resolve_adhoc_run_key(req, request_nonce="nonce111")
    key2 = resolve_adhoc_run_key(req, request_nonce="nonce222")
    assert key1 != key2
    assert "nonce111" in key1
    assert "nonce222" in key2


def test_resolve_adhoc_run_context_explicit_key_auto_reuse_without_new_paste():
    req = AgentRequest(
        thread_id="t1",
        context={"adhoc_run_key": "prior-run-key"},
    )
    key, reuse = resolve_adhoc_run_context(req, request_nonce="ignored")
    assert key == "prior-run-key"
    assert reuse is True


def test_resolve_adhoc_run_context_explicit_key_with_new_policies_raises():
    req = AgentRequest(
        thread_id="t1",
        context={"adhoc_run_key": "prior-run-key"},
        policies=[PolicyInput(title="P", text="new policy")],
    )
    with pytest.raises(ValueError, match="Cannot combine context.adhoc_run_key"):
        resolve_adhoc_run_context(req, request_nonce="ignored")


def test_reuse_adhoc_ingest_from_context():
    doc_id = str(uuid4())
    req = AgentRequest(
        context={
            "adhoc_policy_document_ids": [doc_id],
            "adhoc_policy_refs": ["adhoc-policy-prior-1"],
        }
    )
    result = reuse_adhoc_ingest(req, adhoc_run_key="prior")
    assert result is not None
    assert result.policy_document_ids == [doc_id]
    assert result.policy_refs == ["adhoc-policy-prior-1"]


def test_reuse_adhoc_ingest_from_session_matter():
    doc_id = str(uuid4())
    req = AgentRequest(
        context={
            "session": {
                "matter": {
                    "adhoc": {
                        "adhoc_run_key": "prior-run",
                        "policy_document_ids": [doc_id],
                        "policy_refs": ["adhoc-policy-prior-run-1"],
                    }
                }
            }
        }
    )
    result = reuse_adhoc_ingest(req, adhoc_run_key="prior-run")
    assert result is not None
    assert result.policy_document_ids == [doc_id]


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
async def test_ingest_policies_calls_client_with_timeout():
    client = MagicMock()
    doc_id = uuid4()
    client.sync_policies = AsyncMock(
        return_value=_sync_response(
            tenant_id="demo",
            doc_id=doc_id,
            ref="adhoc-policy-runkey-1",
            title="P1",
        )
    )

    policies = [PolicyInput(title="P1", text="Policy text")]
    res = await ingest_adhoc_policies(
        tenant_id="demo",
        adhoc_run_key="runkey",
        policies=policies,
        client=client,
        timeout=300.0,
    )

    assert res.policy_document_ids == [str(doc_id)]
    assert res.policy_refs == ["adhoc-policy-runkey-1"]

    client.sync_policies.assert_awaited_once()
    called_timeout = client.sync_policies.call_args[1].get("timeout")
    assert called_timeout == 300.0
    request = client.sync_policies.call_args[0][0]
    assert request.replace_policies is False
    assert request.source == "adhoc_test"
    assert request.policies[0].policy_ref == "adhoc-policy-runkey-1"


@pytest.mark.asyncio
async def test_ingest_policies_empty_raises():
    client = MagicMock()
    with pytest.raises(ValueError, match="policies.*required for adhoc_test — list is empty"):
        await ingest_adhoc_policies("demo", "key", [], client)


@pytest.mark.asyncio
async def test_ingest_policies_empty_text_raises():
    client = MagicMock()
    policies = [PolicyInput(title="P1", text="  ")]
    with pytest.raises(AdhocIngestError, match="text is empty — all pasted policies must have non-empty text"):
        await ingest_adhoc_policies("demo", "key", policies, client)


@pytest.mark.asyncio
async def test_ingest_policies_rollback_delete_fails():
    client = MagicMock()
    doc_id = uuid4()
    client.sync_policies = AsyncMock()
    client.sync_policies.side_effect = [
        _sync_response(
            tenant_id="demo",
            doc_id=doc_id,
            ref="adhoc-policy-key-1",
            title="P1",
        ),
        RuntimeError("Server crashed on policy 2"),
    ]
    client.delete_policy = AsyncMock()
    client.delete_policy.side_effect = RuntimeError("Delete failed")

    policies = [
        PolicyInput(title="P1", text="text1"),
        PolicyInput(title="P2", text="text2"),
    ]

    with pytest.raises(AdhocIngestError) as exc_info:
        await ingest_adhoc_policies("demo", "key", policies, client)

    assert "Server crashed on policy 2" in str(exc_info.value)
    assert exc_info.value.rollback_result is not None
    assert len(exc_info.value.rollback_result["failed"]) == 1
    assert exc_info.value.rollback_result["failed"][0]["ref"] == "adhoc-policy-key-1"
    assert "Delete failed" in exc_info.value.rollback_result["failed"][0]["error"]
