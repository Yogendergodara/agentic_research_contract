"""Platform policy_source → engine policy_scope mapping (Phase 0 A1)."""

from __future__ import annotations

from uuid import uuid4

import pytest

from legal_ai_platform.agents.review.review_agent import ReviewAgent
from legal_ai_platform.models.agent import AgentRequest


class _StubDocumentClient:
    pass


@pytest.mark.asyncio
async def test_review_agent_passes_indexed_policy_scope_by_default(monkeypatch):
    from document_core.schemas.compliance import ReviewReport

    captured: dict = {}

    async def _fake_run_review(**kwargs):
        captured.update(kwargs)
        report = ReviewReport(
            tenant_id="demo",
            contract_document_id=uuid4(),
            contract_title="MSA",
            findings=[],
            summary_markdown="# Review",
            metadata={"artifact": {}},
        )
        return {
            "report": report,
            "memory_saved": False,
            "memory_context": "",
            "contract_document_id": str(report.contract_document_id),
            "policy_document_ids": [],
            "thread_id": "t-1",
        }

    monkeypatch.setattr(
        "legal_ai_platform.agents.review.review_agent.run_review",
        _fake_run_review,
    )

    agent = ReviewAgent(document_client=_StubDocumentClient())  # type: ignore[arg-type]
    await agent.execute(
        AgentRequest(
            query="review",
            tenant_id="demo",
            contract_text="Vendor shall indemnify Client.",
            thread_id="t-1",
        )
    )
    assert captured.get("policy_scope") == "indexed"


@pytest.mark.asyncio
async def test_review_agent_passes_request_policy_scope_for_session(monkeypatch):
    from document_core.schemas.compliance import ReviewReport

    captured: dict = {}

    async def _fake_run_review(**kwargs):
        captured.update(kwargs)
        report = ReviewReport(
            tenant_id="demo",
            contract_document_id=uuid4(),
            contract_title="MSA",
            findings=[],
            summary_markdown="# Review",
            metadata={"artifact": {}},
        )
        return {
            "report": report,
            "memory_saved": False,
            "memory_context": "",
            "contract_document_id": str(report.contract_document_id),
            "policy_document_ids": ["p1"],
            "thread_id": "t-1",
        }

    monkeypatch.setattr(
        "legal_ai_platform.agents.review.review_agent.run_review",
        _fake_run_review,
    )

    agent = ReviewAgent(document_client=_StubDocumentClient())  # type: ignore[arg-type]
    await agent.execute(
        AgentRequest(
            query="review",
            tenant_id="demo",
            contract_text="Vendor shall indemnify Client.",
            policy_document_ids=["p1"],
            policy_source="session",
            thread_id="t-1",
        )
    )
    assert captured.get("policy_scope") == "request"


@pytest.mark.asyncio
async def test_review_agent_session_without_policy_ids_returns_clear_error():
    agent = ReviewAgent(document_client=_StubDocumentClient())  # type: ignore[arg-type]
    resp = await agent.execute(
        AgentRequest(
            query="review",
            tenant_id="demo",
            contract_text="Vendor shall indemnify Client.",
            policy_source="session",
            thread_id="t-1",
        )
    )
    assert resp.success is False
    assert resp.artifacts.get("error_code") == "MISSING_POLICY_IDS"
    assert "policy_document_ids is required" in (resp.error or "")
    assert "policy_source='session'" in (resp.error or "")
