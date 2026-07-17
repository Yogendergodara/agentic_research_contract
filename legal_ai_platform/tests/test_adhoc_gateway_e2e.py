"""Gateway E2E: POST /query → orchestrator → session → Case 4 adhoc_test."""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from legal_ai_platform.agents.review.adhoc_test_agent import AdhocTestAgent
from legal_ai_platform.agents.review.review_agent import ReviewAgent
from legal_ai_platform.gateway.app import app as gateway_app
from legal_ai_platform.mcp.document_client import DocumentMCPClient
from legal_ai_platform.observability.hooks import HookRegistry
from legal_ai_platform.orchestration.orchestrator import QueryOrchestrator
from legal_ai_platform.orchestration.registry import AgentRegistry
from legal_ai_platform.review_orch import ReviewRouter
from legal_ai_platform.session import SessionFileStore, SessionService
from mcp.document_server.main import app as document_app
from document_core.schemas.compliance import ComplianceStatus, Severity
from review_agent.schemas.section_classify import BatchSectionCategoryLLMResult, SectionCategoryResult
from review_agent.schemas.section_compare import BatchSectionCompareLLMResult, SectionCompareItem
from review_agent.services import section_classifier, section_compare_llm

SAMPLE_CONTRACT = """
12.2 Limitation of Liability
The total liability shall not exceed the fees paid in the twelve (12) months preceding the claim.
"""

SAMPLE_POLICY = """
4. Limitation of Liability
Vendor liability shall not exceed fees paid in the twelve (12) months preceding the claim.
"""


class _MinimalContainer:
    def __init__(self, orchestrator: QueryOrchestrator, registry: AgentRegistry) -> None:
        self.orchestrator = orchestrator
        self.registry = registry
        self.retrieval_client = None
        self.document_client = None
        self.session_service = orchestrator.session_service

    async def shutdown(self) -> None:
        return None


def _apply_llm_mocks(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _fake_classify(_model, schema, *, system, user):
        return BatchSectionCategoryLLMResult(
            items=[
                SectionCategoryResult(
                    section_id="12.2",
                    categories=["liability"],
                    query_terms=["limitation of liability"],
                )
            ]
        )

    async def _fake_compare(_model, schema, *, system, user):
        return BatchSectionCompareLLMResult(
            items=[
                SectionCompareItem(
                    section_id="12.2",
                    dimension_label="Limitation of Liability",
                    status=ComplianceStatus.COMPLIANT,
                    severity=Severity.INFO,
                    rationale="Aligned with pasted vendor policy.",
                    confidence=0.9,
                )
            ]
        )

    monkeypatch.setattr(section_classifier, "get_review_model", lambda **_: object())
    monkeypatch.setattr(section_classifier, "invoke_structured", _fake_classify)
    monkeypatch.setattr(section_compare_llm, "get_review_model", lambda **_: object())
    monkeypatch.setattr(section_compare_llm, "invoke_structured", _fake_compare)


@pytest.mark.asyncio
async def test_query_endpoint_adhoc_paste_with_session(monkeypatch):
    monkeypatch.setenv("CONTRACT_ROUTING_MODE", "lexical")
    monkeypatch.setenv("FINAL_GAP_VERIFY_ENABLED", "false")
    from review_agent.config import get_settings as get_review_settings

    get_review_settings.cache_clear()
    _apply_llm_mocks(monkeypatch)

    doc_transport = ASGITransport(app=document_app)
    async with AsyncClient(transport=doc_transport, base_url="http://doc") as doc_http:
        document_client = DocumentMCPClient("http://doc", http_client=doc_http)
        review_agent = ReviewAgent(document_client=document_client, hooks=HookRegistry())
        adhoc_agent = AdhocTestAgent(
            review_agent=review_agent,
            document_client=document_client,
            sync_timeout=120.0,
        )
        router = ReviewRouter(case2_agent=review_agent, case4_agent=adhoc_agent)
        registry = AgentRegistry()
        registry.register("review", router)
        session_service = SessionService(SessionFileStore(Path(tempfile.mkdtemp())))
        orchestrator = QueryOrchestrator(
            registry=registry,
            hooks=HookRegistry(),
            session_service=session_service,
        )
        gateway_app.state.container = _MinimalContainer(orchestrator, registry)

        gw_transport = ASGITransport(app=gateway_app)
        async with AsyncClient(transport=gw_transport, base_url="http://gw") as gw_http:
            response = await gw_http.post(
                "/query",
                json={
                    "task_type": "review",
                    "tenant_id": "adhoc-gw",
                    "thread_id": "adhoc-gw-thread",
                    "query": "Try pasted contract against policy",
                    "contract_text": SAMPLE_CONTRACT,
                    "policies": [{"title": "Vendor Policy", "text": SAMPLE_POLICY}],
                },
            )

    assert response.status_code == 200
    body = response.json()
    assert body["success"] is True
    assert body["artifacts"]["review_mode"] == "adhoc_test"
    assert body["artifacts"]["review_mode_reason"] == "hard_rule"
    assert "Compliance Review" in body["output"]

    state = session_service.get_session("adhoc-gw", "adhoc-gw-thread")
    assert state is not None
    assert state.matter.adhoc is None
