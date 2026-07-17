"""Phase 3 — review response contract matrix tests."""

from __future__ import annotations

from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from document_core.schemas.compliance import (
    ComplianceFinding,
    ComplianceStatus,
    ReviewReport,
    Severity,
)
from legal_ai_platform.agents.base.base_agent import BaseAgent
from legal_ai_platform.agents.review.review_agent import ReviewAgent
from legal_ai_platform.models.agent import AgentRequest, AgentResponse
from legal_ai_platform.review_orch import FixedIntentLLM, ReviewRouter
from legal_ai_platform.review_orch.modes import ERROR_ROUTING_UNAVAILABLE
from legal_ai_platform.review_orch.response_envelope import apply_response_envelope
from review_agent.services.review_trust_precedence import compute_response_usable_case3


class _StubDocumentClient:
    pass


def test_compute_response_usable_case3_table():
    assert compute_response_usable_case3(outcome="completed") is True
    assert compute_response_usable_case3(outcome="clause_not_found") is True
    assert compute_response_usable_case3(outcome="insufficient_policy_evidence") is True
    assert compute_response_usable_case3(outcome="error") is False


def test_envelope_policy_compare_failure_not_usable():
    response = AgentResponse(
        agent="review",
        task_type="review",
        success=False,
        error="review produced no report",
        artifacts={"error_code": "REVIEW_NO_REPORT"},
    )
    out = apply_response_envelope(response, review_mode="policy_compare")
    assert out.response_usable is False
    assert out.error_code == "REVIEW_NO_REPORT"
    assert (out.error or "").strip()


def test_envelope_preflight_infer_code():
    response = AgentResponse(
        agent="review",
        task_type="review",
        success=False,
        error="preflight failed: policy document not found",
        artifacts={},
    )
    out = apply_response_envelope(response, review_mode="policy_compare")
    assert out.error_code == "REVIEW_PREFLIGHT_FAILED"
    assert (out.error or "").strip()


def test_envelope_scoped_clause_not_found_usable():
    response = AgentResponse(
        agent="scoped_check",
        task_type="review",
        success=True,
        output="Clause not found.",
        artifacts={
            "scoped_check": {
                "outcome": "clause_not_found",
                "verdict": "clause_not_found",
                "summary": "Clause not found.",
            }
        },
    )
    out = apply_response_envelope(response, review_mode="scoped_check")
    assert out.response_usable is True


def test_envelope_scoped_error_not_usable():
    response = AgentResponse(
        agent="scoped_check",
        task_type="review",
        success=False,
        error="ingest failed",
        artifacts={
            "scoped_check": {"outcome": "error"},
            "error_code": "SCOPED_INGEST_FAILED",
        },
    )
    out = apply_response_envelope(response, review_mode="scoped_check")
    assert out.response_usable is False
    assert out.error_code == "SCOPED_INGEST_FAILED"


def test_envelope_hydrates_trust_from_audit():
    response = AgentResponse(
        agent="review",
        task_type="review",
        success=True,
        output="# report",
        artifacts={
            "audit": {
                "incomplete": True,
                "incomplete_reasons": ["grounding_fail_open"],
                "response_usable": False,
                "degraded": False,
                "degraded_reasons": [],
            },
            "report": {"findings": []},
        },
    )
    out = apply_response_envelope(response, review_mode="policy_compare")
    assert out.incomplete is True
    assert out.response_usable is False


def test_envelope_adhoc_ingest_infer_code():
    response = AgentResponse(
        agent="adhoc_test",
        task_type="review",
        success=False,
        error="Adhoc policy ingest failed: timeout",
        artifacts={},
    )
    out = apply_response_envelope(response, review_mode="adhoc_test")
    assert out.response_usable is False
    assert out.error_code == "ADHOC_INGEST_FAILED"
    assert (out.error or "").strip()


def test_envelope_hydrates_findings_counts_from_report():
    finding = {
        "finding_id": "f1",
        "dimension_id": "7:x",
        "dimension_label": "Cap",
        "status": "NON_COMPLIANT",
        "severity": "critical",
        "contract_quote": "q",
        "rationale": "r",
    }
    response = AgentResponse(
        agent="review",
        task_type="review",
        success=True,
        artifacts={"report": {"findings": [finding]}},
    )
    out = apply_response_envelope(response, review_mode="policy_compare")
    assert out.artifacts["findings_counts"]["total"] == 1
    assert out.artifacts["findings_counts"]["critical"] == 1


@pytest.mark.asyncio
async def test_review_agent_preflight_failure_code(monkeypatch):
    async def _boom(**_kwargs):
        from review_agent.services.review_preflight import ReviewPreflightError

        raise ReviewPreflightError("policy document not found: x")

    monkeypatch.setattr(
        "legal_ai_platform.agents.review.review_agent.run_review",
        _boom,
    )
    agent = ReviewAgent(document_client=_StubDocumentClient())  # type: ignore[arg-type]
    response = await agent.execute(
        AgentRequest(
            query="review",
            tenant_id="demo",
            contract_text="Vendor shall indemnify.",
        )
    )
    assert response.success is False
    assert response.artifacts["error_code"] == "REVIEW_PREFLIGHT_FAILED"
    assert "preflight failed" in (response.error or "")


@pytest.mark.asyncio
async def test_review_agent_success_emits_findings_counts(monkeypatch):
    report = ReviewReport(
        tenant_id="demo",
        contract_document_id=uuid4(),
        contract_title="NDA",
        findings=[
            ComplianceFinding(
                finding_id="f1",
                dimension_id="7:x",
                dimension_label="Indemnity",
                status=ComplianceStatus.NON_COMPLIANT,
                severity=Severity.CRITICAL,
                contract_quote="indemnify",
                rationale="gap",
            )
        ],
        summary_markdown="# Compliance Review",
        metadata={
            "artifact": {
                "obligations_summary": [],
                "obligations_status": "empty",
                "counsel_highlights": [],
                "counsel_highlights_status": "empty",
                "response_usable": True,
                "incomplete": False,
                "degraded": False,
            }
        },
    )

    async def _ok(**_kwargs):
        return {
            "report": report,
            "thread_id": "t1",
            "compliance_stats": {},
            "memory_saved": False,
            "memory_context": "",
            "contract_document_id": "",
            "policy_document_ids": [],
        }

    monkeypatch.setattr(
        "legal_ai_platform.agents.review.review_agent.run_review",
        _ok,
    )
    agent = ReviewAgent(document_client=_StubDocumentClient())  # type: ignore[arg-type]
    response = await agent.execute(
        AgentRequest(
            query="review",
            tenant_id="demo",
            contract_text="Vendor shall indemnify.",
        )
    )
    counts = response.artifacts["findings_counts"]
    assert counts["total"] == 1
    assert counts["critical"] == 1
    assert len(response.artifacts["report"]["findings"]) == 1


@pytest.mark.asyncio
async def test_router_applies_envelope_on_dispatch():
    class _FailReview(BaseAgent):
        agent_type = "review"

        async def execute(self, request: AgentRequest) -> AgentResponse:
            return AgentResponse(
                agent="review",
                task_type="review",
                success=False,
                error="review produced no report",
                artifacts={"error_code": "REVIEW_NO_REPORT"},
            )

    router = ReviewRouter(
        case2_agent=_FailReview(),
        case1_agent=_FailReview(),
        case3_agent=_FailReview(),
        case4_agent=_FailReview(),
        intent_llm=FixedIntentLLM(mode="policy_compare"),
    )
    response = await router.execute(
        AgentRequest(
            query="Full compliance review",
            tenant_id="demo",
            contract_text="Vendor shall indemnify.",
            context={"review_mode": "policy_compare"},
        )
    )
    assert response.response_usable is False
    assert response.error_code == "REVIEW_NO_REPORT"
    assert response.artifacts["review_mode"] == "policy_compare"


@pytest.mark.asyncio
async def test_router_routing_unavailable_envelope():
    class _UnavailableIntent:
        async def classify(self, _query, *, signals=None):
            from legal_ai_platform.review_orch.modes import ReviewModeDecision

            return ReviewModeDecision(
                mode="policy_compare",
                confidence=0.0,
                reason="llm_error",
                intent_source="unavailable",
                intent_fail_reason="429",
                routing_unavailable=True,
                rationale="rate limited",
                signals=signals or {},
            )

    router = ReviewRouter(
        case2_agent=AsyncMock(),
        intent_llm=_UnavailableIntent(),
    )
    response = await router.execute(
        AgentRequest(query="review", tenant_id="demo", contract_text="text")
    )
    assert response.success is False
    assert response.error_code == ERROR_ROUTING_UNAVAILABLE
    assert response.response_usable is False
