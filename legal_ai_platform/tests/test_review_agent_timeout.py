"""Phase 2 — platform ReviewAgent timeout path."""

from __future__ import annotations

from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from legal_ai_platform.agents.review.review_agent import ReviewAgent
from legal_ai_platform.models.agent import AgentRequest


class _StubDocumentClient:
    pass


@pytest.mark.asyncio
async def test_review_agent_timeout_artifacts(monkeypatch):
    async def _fake_run_review(**_kwargs):
        return {
            "thread_id": "t-timeout",
            "compliance_stats": {
                "review_timeout": True,
                "review_timeout_seconds": 5.0,
            },
        }

    monkeypatch.setattr(
        "legal_ai_platform.agents.review.review_agent.run_review",
        _fake_run_review,
    )

    agent = ReviewAgent(
        document_client=_StubDocumentClient(),  # type: ignore[arg-type]
        strict_success_on_incomplete=True,
    )
    response = await agent.execute(
        AgentRequest(
            query="review",
            tenant_id="demo",
            contract_text="Vendor shall indemnify.",
            thread_id="t-timeout",
            context={"review_timeout_seconds": 5},
        )
    )

    assert response.success is False
    assert response.artifacts["incomplete"] is True
    assert response.artifacts["response_usable"] is False
    assert response.artifacts["error_code"] == "REVIEW_TIMEOUT"
    assert "review_timeout after 5.0s" in (response.artifacts.get("incomplete_reasons") or [""])[0]


@pytest.mark.asyncio
async def test_review_agent_timeout_legacy_success_when_strict_off(monkeypatch):
    async def _fake_run_review(**_kwargs):
        return {
            "thread_id": "t-timeout",
            "compliance_stats": {
                "review_timeout": True,
                "review_timeout_seconds": 10.0,
            },
        }

    monkeypatch.setattr(
        "legal_ai_platform.agents.review.review_agent.run_review",
        _fake_run_review,
    )

    agent = ReviewAgent(
        document_client=_StubDocumentClient(),  # type: ignore[arg-type]
        strict_success_on_incomplete=False,
    )
    response = await agent.execute(
        AgentRequest(
            query="review",
            tenant_id="demo",
            contract_text="text",
            thread_id="t-timeout",
        )
    )
    assert response.success is True
    assert response.artifacts["response_usable"] is False


@pytest.mark.asyncio
async def test_review_agent_passes_context_timeout_to_run_review(monkeypatch):
    seen: dict = {}

    async def _fake_run_review(**kwargs):
        seen.update(kwargs)
        return {
            "report": None,
            "compliance_stats": {},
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
            contract_text="text",
            thread_id=str(uuid4()),
            context={"review_timeout_seconds": 1200},
        )
    )
    assert seen.get("timeout_seconds") == 1200.0
