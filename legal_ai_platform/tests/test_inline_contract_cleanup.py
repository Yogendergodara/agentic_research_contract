"""Tests for inline contract cleanup after review."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from document_core.schemas.compliance import ReviewReport
from document_core.schemas.registry import DeletePolicyResult
from legal_ai_platform.agents.review.review_agent import ReviewAgent
from legal_ai_platform.models.agent import AgentRequest
from legal_ai_platform.services.inline_contract_cleanup import (
    cleanup_inline_contract,
    inline_contract_ref,
    should_cleanup_inline_contract,
)


def test_inline_contract_ref_uses_thread_id():
    assert inline_contract_ref("thread-abc") == "query-review-thread-abc"
    assert inline_contract_ref(None) == "query-review-inline"


def test_should_cleanup_text_only():
    request = AgentRequest(
        contract_text="Section 1. Payment terms.",
        thread_id="t1",
    )
    assert should_cleanup_inline_contract(request) is True


def test_should_cleanup_false_with_document_id():
    request = AgentRequest(
        contract_text="Section 1.",
        contract_document_id=str(uuid4()),
        thread_id="t1",
    )
    assert should_cleanup_inline_contract(request) is False


def test_should_cleanup_false_with_persist_true_top_level():
    request = AgentRequest(
        contract_text="Section 1.",
        thread_id="t1",
        persist=True,
    )
    assert should_cleanup_inline_contract(request) is False


def test_should_cleanup_false_with_persist_true_in_context():
    request = AgentRequest(
        contract_text="Section 1.",
        thread_id="t1",
        context={"persist": True},
    )
    assert should_cleanup_inline_contract(request) is False


def test_should_cleanup_false_text_only_in_context():
    request = AgentRequest(
        context={"contract_text": "From matter."},
        thread_id="t1",
    )
    assert should_cleanup_inline_contract(request) is True


def test_should_cleanup_false_when_id_in_context():
    request = AgentRequest(
        context={
            "contract_text": "From matter.",
            "contract_document_id": str(uuid4()),
        },
        thread_id="t1",
    )
    assert should_cleanup_inline_contract(request) is False


@pytest.mark.asyncio
async def test_cleanup_inline_contract_success():
    doc_id = uuid4()
    client = MagicMock()
    client.delete_policy = AsyncMock(
        return_value=DeletePolicyResult(
            tenant_id="demo",
            policy_ref="query-review-t1",
            document_id=doc_id,
            index_status="deleted",
        )
    )
    result = await cleanup_inline_contract(
        tenant_id="demo",
        thread_id="t1",
        client=client,
    )
    client.delete_policy.assert_awaited_once_with("demo", "query-review-t1")
    assert result["contract_cleaned_up"] is True
    assert result["contract_ref"] == "query-review-t1"
    assert result["document_id"] == str(doc_id)


@pytest.mark.asyncio
async def test_cleanup_inline_contract_treats_not_found_as_cleaned():
    """Idempotent cleanup: missing refs are success (already absent)."""
    client = MagicMock()
    client.delete_policy = AsyncMock(side_effect=ValueError("policy not found: query-review-t1"))
    result = await cleanup_inline_contract(
        tenant_id="demo",
        thread_id="t1",
        client=client,
    )
    assert result["contract_cleaned_up"] is True
    assert result["already_absent"] is True


@pytest.mark.asyncio
async def test_cleanup_inline_contract_hard_failure():
    client = MagicMock()
    client.delete_policy = AsyncMock(side_effect=RuntimeError("connection reset"))
    result = await cleanup_inline_contract(
        tenant_id="demo",
        thread_id="t1",
        client=client,
    )
    assert result["contract_cleaned_up"] is False
    assert "connection reset" in result["error"]


@pytest.mark.asyncio
async def test_cleanup_inline_contract_already_absent_result():
    client = MagicMock()
    client.delete_policy = AsyncMock(
        return_value=DeletePolicyResult(
            tenant_id="demo",
            policy_ref="query-review-t1",
            document_id=None,
            index_status="deleted",
            already_absent=True,
        )
    )
    result = await cleanup_inline_contract(
        tenant_id="demo",
        thread_id="t1",
        client=client,
    )
    assert result["contract_cleaned_up"] is True
    assert result["already_absent"] is True
    assert result["document_id"] is None


@pytest.mark.asyncio
async def test_review_agent_cleans_up_after_success(monkeypatch: pytest.MonkeyPatch):
    report = ReviewReport(
        tenant_id="demo",
        contract_document_id=uuid4(),
        contract_title="Test",
        findings=[],
        summary_markdown="# Report",
        metadata={},
    )

    async def _fake_run_review(**_kwargs):
        return {
            "report": report,
            "contract_document_id": str(report.contract_document_id),
            "policy_document_ids": [],
            "memory_saved": False,
            "memory_context": "",
            "memory_hits": [],
            "thread_id": "thread-1",
        }

    monkeypatch.setattr(
        "legal_ai_platform.agents.review.review_agent.run_review",
        _fake_run_review,
    )

    client = MagicMock()
    doc_id = uuid4()
    client.delete_policy = AsyncMock(
        return_value=DeletePolicyResult(
            tenant_id="demo",
            policy_ref="query-review-thread-1",
            document_id=doc_id,
            index_status="deleted",
        )
    )

    agent = ReviewAgent(document_client=client)
    response = await agent.execute(
        AgentRequest(
            contract_text="1. Indemnity\nVendor shall indemnify.",
            tenant_id="demo",
            thread_id="thread-1",
        )
    )

    assert response.success is True
    client.delete_policy.assert_awaited_once_with("demo", "query-review-thread-1")
    cleanup = response.artifacts["contract_cleanup"]
    assert cleanup["contract_cleaned_up"] is True
    assert cleanup["contract_ref"] == "query-review-thread-1"


@pytest.mark.asyncio
async def test_review_agent_skips_cleanup_on_failure(monkeypatch: pytest.MonkeyPatch):
    async def _fail_run_review(**_kwargs):
        raise RuntimeError("review failed")

    monkeypatch.setattr(
        "legal_ai_platform.agents.review.review_agent.run_review",
        _fail_run_review,
    )

    client = MagicMock()
    client.delete_policy = AsyncMock()

    agent = ReviewAgent(document_client=client)
    response = await agent.execute(
        AgentRequest(
            contract_text="1. Indemnity",
            tenant_id="demo",
            thread_id="thread-1",
        )
    )

    assert response.success is False
    client.delete_policy.assert_not_awaited()
    assert "contract_cleanup" not in response.artifacts


@pytest.mark.asyncio
async def test_review_agent_skips_cleanup_with_document_id(monkeypatch: pytest.MonkeyPatch):
    report = ReviewReport(
        tenant_id="demo",
        contract_document_id=uuid4(),
        contract_title="Test",
        findings=[],
        summary_markdown="# Report",
        metadata={},
    )

    async def _fake_run_review(**_kwargs):
        return {"report": report, "policy_document_ids": []}

    monkeypatch.setattr(
        "legal_ai_platform.agents.review.review_agent.run_review",
        _fake_run_review,
    )

    client = MagicMock()
    client.delete_policy = AsyncMock()

    agent = ReviewAgent(document_client=client)
    response = await agent.execute(
        AgentRequest(
            contract_document_id=str(uuid4()),
            tenant_id="demo",
            thread_id="thread-1",
        )
    )

    assert response.success is True
    client.delete_policy.assert_not_awaited()
    assert "contract_cleanup" not in response.artifacts
