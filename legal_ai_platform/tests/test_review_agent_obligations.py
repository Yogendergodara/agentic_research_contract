"""Platform pass-through for Feature 6 obligations_summary."""

from __future__ import annotations

from uuid import uuid4

import pytest

from legal_ai_platform.agents.review.review_agent import ReviewAgent
from legal_ai_platform.models.agent import AgentRequest


class _StubDocumentClient:
    pass


@pytest.mark.asyncio
async def test_review_agent_artifacts_pass_through_obligations(monkeypatch):
    from document_core.schemas.compliance import ReviewReport

    report = ReviewReport(
        tenant_id="demo",
        contract_document_id=uuid4(),
        contract_title="MSA",
        findings=[],
        summary_markdown="# Compliance Review — MSA\n\n## Key contract obligations",
        metadata={
            "artifact": {
                "obligations_summary": [
                    {
                        "obligation_id": "ob-1",
                        "section_id": "8.2",
                        "section_title": "Indemnity",
                        "obligation_type": "indemnity",
                        "text": "Vendor shall indemnify Client.",
                        "char_start": 0,
                        "char_end": 30,
                        "extract_source": "llm",
                        "linked_finding_ids": [],
                    }
                ],
                "obligations_status": "ok",
                "obligations_truncated": False,
            }
        },
    )

    async def _fake_run_review(**_kwargs):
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
    response = await agent.execute(
        AgentRequest(
            query="review",
            tenant_id="demo",
            contract_text="Vendor shall indemnify Client.",
            thread_id="t-1",
        )
    )

    assert response.success is True
    artifacts = response.artifacts or {}
    assert len(artifacts.get("obligations_summary") or []) == 1
    assert artifacts.get("obligations_status") == "ok"
    assert artifacts.get("obligations_truncated") is False


@pytest.mark.asyncio
async def test_review_agent_pass_through_counsel_highlights(monkeypatch):
    from document_core.schemas.compliance import ReviewReport

    report = ReviewReport(
        tenant_id="demo",
        contract_document_id=uuid4(),
        contract_title="MSA",
        findings=[],
        summary_markdown="# Compliance Review — MSA",
        metadata={
            "artifact": {
                "counsel_highlights": [
                    {
                        "highlight_id": "ch-1",
                        "section_id": "8.2",
                        "obligation_id": "8.2-o0",
                        "topic": "Indemnity",
                        "contract_quote": "Vendor shall indemnify Client.",
                        "why_it_matters": "Broad.",
                        "suggestion": "Review.",
                        "severity": "important",
                        "grounded": True,
                        "related_finding_ids": [],
                        "duplicate_of_finding": False,
                    }
                ],
                "counsel_highlights_status": "ok",
                "counsel_highlights_stats": {"input_obligation_count": 1},
            }
        },
    )

    async def _fake_run_review(**_kwargs):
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
    response = await agent.execute(
        AgentRequest(
            query="review",
            tenant_id="demo",
            contract_text="Vendor shall indemnify Client.",
            thread_id="t-1",
        )
    )

    assert response.success is True
    artifacts = response.artifacts or {}
    assert len(artifacts.get("counsel_highlights") or []) == 1
    assert artifacts.get("counsel_highlights_status") == "ok"


@pytest.mark.asyncio
async def test_review_agent_pass_through_trust_flags(monkeypatch):
    from document_core.schemas.compliance import ReviewReport

    report = ReviewReport(
        tenant_id="demo",
        contract_document_id=uuid4(),
        contract_title="MSA",
        findings=[],
        summary_markdown="# Compliance Review — MSA",
        metadata={
            "artifact": {
                "incomplete": True,
                "incomplete_reasons": ["grounding branch failed (fail-open)"],
                "degraded": False,
                "degraded_reasons": [],
                "response_usable": False,
            }
        },
    )

    async def _fake_run_review(**_kwargs):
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
    response = await agent.execute(
        AgentRequest(
            query="review",
            tenant_id="demo",
            contract_text="Vendor shall indemnify Client.",
            thread_id="t-1",
        )
    )

    assert response.success is True
    artifacts = response.artifacts or {}
    assert artifacts.get("incomplete") is True
    assert artifacts.get("response_usable") is False
    assert "grounding branch failed (fail-open)" in (artifacts.get("incomplete_reasons") or [])


@pytest.mark.asyncio
async def test_review_agent_strict_success_on_incomplete(monkeypatch):
    from document_core.schemas.compliance import ReviewReport

    report = ReviewReport(
        tenant_id="demo",
        contract_document_id=uuid4(),
        contract_title="MSA",
        findings=[],
        summary_markdown="# Review",
        metadata={
            "artifact": {
                "incomplete": True,
                "incomplete_reasons": ["section compare branch failed (fail-open)"],
                "response_usable": False,
            }
        },
    )

    async def _fake_run_review(**_kwargs):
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

    agent = ReviewAgent(
        document_client=_StubDocumentClient(),  # type: ignore[arg-type]
        strict_success_on_incomplete=True,
    )
    response = await agent.execute(
        AgentRequest(
            query="review",
            tenant_id="demo",
            contract_text="text",
            thread_id="t-1",
        )
    )
    assert response.success is False
