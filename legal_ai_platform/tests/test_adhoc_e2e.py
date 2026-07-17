"""E2E: Case 4 adhoc_test with in-process document-mcp and mocked review LLM."""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from document_core.schemas.compliance import ComplianceStatus, Severity
from legal_ai_platform.agents.review.adhoc_test_agent import AdhocTestAgent
from legal_ai_platform.agents.review.review_agent import ReviewAgent
from legal_ai_platform.mcp.document_client import DocumentMCPClient
from legal_ai_platform.models.agent import AgentRequest, PolicyInput
from legal_ai_platform.observability.hooks import HookRegistry
from legal_ai_platform.review_orch import ReviewRouter
from mcp.document_server.main import app as document_app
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
async def test_adhoc_e2e_pasted_contract_and_policies(monkeypatch):
    """Full Case 4 path: sync_policies ingest → review graph → cleanup."""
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
            hooks=HookRegistry(),
        )
        router = ReviewRouter(case2_agent=review_agent, case4_agent=adhoc_agent)

        response = await router.execute(
            AgentRequest(
                query="Try this contract against my pasted policy",
                task_type="review",
                tenant_id="adhoc-e2e",
                thread_id="adhoc-e2e-thread",
                contract_text=SAMPLE_CONTRACT,
                policies=[PolicyInput(title="Vendor Policy", text=SAMPLE_POLICY)],
            )
        )

    assert response.success is True
    assert response.artifacts["review_mode"] == "adhoc_test"
    assert response.artifacts["review_mode_reason"] == "hard_rule"
    assert "Compliance Review" in (response.output or "")
    assert response.artifacts.get("report", {}).get("findings")
    assert response.artifacts.get("adhoc_ingest", {}).get("policy_refs")
    assert response.artifacts.get("policy_cleanup", {}).get("cleaned")
