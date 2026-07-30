"""Tests for ReviewRouter on the review registry hook."""

from __future__ import annotations

from uuid import uuid4

import pytest

from legal_ai_platform.agents.base.base_agent import BaseAgent
from legal_ai_platform.agents.contracts.contract_agent import ContractAgent
from legal_ai_platform.agents.contracts.qa_llm import ContractQaResult, FixedContractQaLLM
from legal_ai_platform.models.agent import AgentRequest, AgentResponse, PolicyInput
from legal_ai_platform.orchestration.orchestrator import QueryOrchestrator
from legal_ai_platform.orchestration.registry import AgentRegistry
from legal_ai_platform.review_orch import (
    ERROR_NOT_IMPLEMENTED,
    FixedIntentLLM,
    ReviewModeDecision,
    ReviewRouter,
)


class _TrackingReviewAgent(BaseAgent):
    agent_type = "review"

    def __init__(self) -> None:
        super().__init__()
        self.calls = 0

    async def execute(self, request: AgentRequest) -> AgentResponse:
        self.calls += 1
        return AgentResponse(
            agent=self.agent_type,
            task_type="review",
            output="case2-ok",
            success=True,
        )


class _RecordingAdhocAgent(BaseAgent):
    agent_type = "adhoc_test"

    def __init__(self) -> None:
        super().__init__()
        self.calls = 0

    async def execute(self, request: AgentRequest) -> AgentResponse:
        self.calls += 1
        return AgentResponse(
            agent=self.agent_type,
            task_type="review",
            output="adhoc-ok",
            success=True,
        )


class _RecordingIntent:
    def __init__(self, mode: str = "policy_compare") -> None:
        self.mode = mode
        self.calls = 0
        self.last_query: str | None = None
        self.last_signals: dict | None = None

    async def classify(self, query: str, *, signals=None) -> ReviewModeDecision:
        self.calls += 1
        self.last_query = query
        self.last_signals = dict(signals or {})
        return ReviewModeDecision(
            mode=self.mode,  # type: ignore[arg-type]
            confidence=0.88,
            reason="llm_intent",
            intent_source="llm",
            rationale="test",
            signals=self.last_signals,
        )


@pytest.mark.asyncio
async def test_router_case2_calls_review_agent():
    engine = _TrackingReviewAgent()
    intent = _RecordingIntent(mode="policy_compare")
    router = ReviewRouter(case2_agent=engine, intent_llm=intent)

    response = await router.execute(
        AgentRequest(
            query="Review this NDA against policy",
            contract_document_id=str(uuid4()),
        )
    )

    assert response.success is True
    assert response.output == "case2-ok"
    assert engine.calls == 1
    assert intent.calls == 1
    assert response.artifacts["review_mode"] == "policy_compare"
    assert response.artifacts["intent_source"] == "llm"


@pytest.mark.asyncio
async def test_router_case1_live_does_not_call_case2():
    """Live ContractAgent wired: contract_qa intent → Case 1 runs, Case 2 not called."""
    engine = _TrackingReviewAgent()
    case1 = ContractAgent(
        qa_llm=FixedContractQaLLM(
            ContractQaResult(
                question_type="locate",
                found=True,
                summary="Indemnity covers third-party claims.",
                contract_quote="indemnity covers third-party claims",
                confidence=0.9,
                section_id=None,
                section_title=None,
                not_found_reason=None,
            )
        )
    )
    router = ReviewRouter(
        case2_agent=engine,
        case1_agent=case1,
        intent_llm=FixedIntentLLM(mode="contract_qa"),
    )
    response = await router.execute(
        AgentRequest(
            query="What does indemnity say?",
            contract_text="The indemnity covers third-party claims under section 5.",
        )
    )
    assert response.success is True
    assert engine.calls == 0
    assert response.artifacts["review_mode"] == "contract_qa"
    assert response.artifacts.get("contract_qa", {}).get("found") is True


@pytest.mark.asyncio
async def test_router_case1_without_agent_still_stubs():
    """Documents the footgun: omitting case1_agent → NOT_IMPLEMENTED for contract_qa."""
    engine = _TrackingReviewAgent()
    router = ReviewRouter(
        case2_agent=engine,
        intent_llm=FixedIntentLLM(mode="contract_qa"),
    )
    response = await router.execute(
        AgentRequest(
            query="What does indemnity say?",
            contract_document_id=str(uuid4()),
        )
    )
    assert response.success is False
    assert engine.calls == 0
    assert response.artifacts["review_mode"] == "contract_qa"
    assert response.artifacts["error_code"] == ERROR_NOT_IMPLEMENTED


class _RecordingScopedAgent(BaseAgent):
    agent_type = "scoped_check"

    def __init__(self) -> None:
        super().__init__()
        self.calls = 0

    async def execute(self, request: AgentRequest) -> AgentResponse:
        self.calls += 1
        return AgentResponse(
            agent=self.agent_type,
            task_type="review",
            output="scoped-ok",
            success=True,
            artifacts={"scoped_check": {"verdict": "gap", "scope_note": "note"}},
        )


@pytest.mark.asyncio
async def test_router_case3_without_agent_still_stubs():
    engine = _TrackingReviewAgent()
    router = ReviewRouter(
        case2_agent=engine,
        intent_llm=FixedIntentLLM(mode="scoped_check"),
    )
    response = await router.execute(
        AgentRequest(query="check", contract_text="clause text")
    )
    assert response.success is False
    assert engine.calls == 0
    assert response.artifacts["review_mode"] == "scoped_check"
    assert response.artifacts["error_code"] == ERROR_NOT_IMPLEMENTED


@pytest.mark.asyncio
async def test_router_request_quote_plus_paste_hard_routes_scoped():
    """Fresh request quote + paste + clause check → hard-rule Case 3."""
    engine = _TrackingReviewAgent()
    adhoc = _RecordingAdhocAgent()
    scoped = _RecordingScopedAgent()
    intent = _RecordingIntent(mode="adhoc_test")
    router = ReviewRouter(
        case2_agent=engine,
        case3_agent=scoped,
        case4_agent=adhoc,
        intent_llm=intent,
    )
    response = await router.execute(
        AgentRequest(
            query="Does this clause match policy?",
            contract_text="Payment within 45 days.",
            policies=[PolicyInput(title="P", text="net 30")],
            context={"contract_quote": "Payment within 45 days."},
        )
    )
    assert response.success is True
    assert intent.calls == 0
    assert scoped.calls == 1
    assert adhoc.calls == 0
    assert response.artifacts["review_mode"] == "scoped_check"
    assert response.artifacts["review_mode_reason"] == "hard_rule"
    assert response.artifacts["signals"]["has_request_quote"] is True


@pytest.mark.asyncio
async def test_router_request_quote_plus_paste_hard_routes_adhoc_full_review():
    """Quote + paste + full/whole draft review → hard-rule Case 4."""
    engine = _TrackingReviewAgent()
    adhoc = _RecordingAdhocAgent()
    scoped = _RecordingScopedAgent()
    intent = _RecordingIntent(mode="scoped_check")
    router = ReviewRouter(
        case2_agent=engine,
        case3_agent=scoped,
        case4_agent=adhoc,
        intent_llm=intent,
    )
    response = await router.execute(
        AgentRequest(
            query="Review the whole pasted draft against these policies",
            contract_text="Payment within 45 days.",
            policies=[PolicyInput(title="P", text="net 30")],
            context={"contract_quote": "Payment within 45 days."},
        )
    )
    assert intent.calls == 0
    assert adhoc.calls == 1
    assert scoped.calls == 0
    assert response.artifacts["review_mode"] == "adhoc_test"
    assert response.artifacts["review_mode_reason"] == "hard_rule"


@pytest.mark.asyncio
async def test_router_paste_without_request_quote_still_case4():
    engine = _TrackingReviewAgent()
    adhoc = _RecordingAdhocAgent()
    scoped = _RecordingScopedAgent()
    intent = _RecordingIntent(mode="scoped_check")
    router = ReviewRouter(
        case2_agent=engine,
        case3_agent=scoped,
        case4_agent=adhoc,
        intent_llm=intent,
    )
    response = await router.execute(
        AgentRequest(
            query="test this draft against this policy",
            contract_text="My contract text",
            policies=[PolicyInput(title="P", text="Some policy text")],
        )
    )
    assert adhoc.calls == 1
    assert scoped.calls == 0
    assert intent.calls == 0
    assert response.artifacts["review_mode"] == "adhoc_test"


@pytest.mark.asyncio
async def test_router_session_quote_does_not_block_case4_hard_rule():
    """Stale matter.contract_quote must not steal Case 4 paste hard rule."""
    engine = _TrackingReviewAgent()
    adhoc = _RecordingAdhocAgent()
    scoped = _RecordingScopedAgent()
    intent = _RecordingIntent(mode="scoped_check")
    router = ReviewRouter(
        case2_agent=engine,
        case3_agent=scoped,
        case4_agent=adhoc,
        intent_llm=intent,
    )
    response = await router.execute(
        AgentRequest(
            query="Review the whole pasted draft",
            contract_text="My contract text",
            policies=[PolicyInput(title="P", text="Some policy text")],
            context={
                "session": {
                    "matter": {
                        "contract_quote": "leftover quote from prior scoped turn",
                    }
                }
            },
        )
    )
    assert adhoc.calls == 1
    assert scoped.calls == 0
    assert intent.calls == 0
    assert response.artifacts["review_mode"] == "adhoc_test"
    assert response.artifacts["signals"]["has_request_quote"] is False
    assert response.artifacts["signals"]["has_session_quote"] is True


@pytest.mark.asyncio
async def test_router_topic_query_hard_routes_scoped_check():
    """Topic vs policy → hard-rule Case 3 (IDs optional; indexed KB)."""
    engine = _TrackingReviewAgent()
    scoped = _RecordingScopedAgent()
    intent = _RecordingIntent(mode="contract_qa")
    router = ReviewRouter(
        case2_agent=engine,
        case3_agent=scoped,
        intent_llm=intent,
    )
    response = await router.execute(
        AgentRequest(
            query="Does payment match our policy?",
            contract_text="Payment within 45 days.",
            policy_document_ids=[str(uuid4())],
        )
    )
    assert intent.calls == 0
    assert scoped.calls == 1
    assert response.artifacts["review_mode"] == "scoped_check"
    assert response.artifacts["review_mode_reason"] == "hard_rule"


@pytest.mark.asyncio
async def test_router_section_id_alone_does_not_hard_route_case3():
    engine = _TrackingReviewAgent()
    scoped = _RecordingScopedAgent()
    intent = _RecordingIntent(mode="contract_qa")
    case1 = ContractAgent(
        qa_llm=FixedContractQaLLM(
            ContractQaResult(
                question_type="explain",
                found=True,
                summary="ok",
                contract_quote="Payment within 45 days.",
                confidence=0.8,
                section_id="2.1",
                section_title=None,
                not_found_reason=None,
            )
        )
    )
    router = ReviewRouter(
        case1_agent=case1,
        case2_agent=engine,
        case3_agent=scoped,
        intent_llm=intent,
    )
    response = await router.execute(
        AgentRequest(
            query="What does section 2 say?",
            contract_text="2.1 Payment within 45 days.",
            policy_document_ids=[str(uuid4())],
            context={"section_id": "2.1"},
        )
    )
    assert intent.calls == 0
    assert scoped.calls == 0
    assert response.artifacts["review_mode"] == "contract_qa"
    assert response.artifacts["review_mode_reason"] == "hard_rule"
    assert response.artifacts["signals"]["has_request_section_id"] is True


@pytest.mark.asyncio
async def test_explicit_scoped_without_contract_adds_routing_warning():
    engine = _TrackingReviewAgent()
    scoped = _RecordingScopedAgent()
    intent = _RecordingIntent(mode="policy_compare")
    router = ReviewRouter(
        case2_agent=engine,
        case3_agent=scoped,
        intent_llm=intent,
    )
    response = await router.execute(
        AgentRequest(
            query="check",
            context={"review_mode": "scoped_check"},
        )
    )
    assert intent.calls == 0
    assert scoped.calls == 1
    assert "scoped_check_without_contract" in response.artifacts.get("routing_warnings", [])
    assert "scoped_check_without_policy_signal" in response.artifacts.get(
        "routing_warnings", []
    )


@pytest.mark.asyncio
async def test_router_hard_rule_full_policy_compare():
    """Full compliance / whole-contract vs policies must not fall into contract_qa."""
    engine = _TrackingReviewAgent()
    intent = _RecordingIntent(mode="contract_qa")
    router = ReviewRouter(case2_agent=engine, intent_llm=intent)

    response = await router.execute(
        AgentRequest(
            query=(
                "Do a full compliance review of this entire contract against our "
                "knowledge base policies. Flag any red flags or deviations."
            ),
            contract_text="Mutual NDA between BrightLabs and Helix.",
        )
    )

    assert response.success is True
    assert engine.calls == 1
    assert intent.calls == 0
    assert response.artifacts["review_mode"] == "policy_compare"
    assert response.artifacts["review_mode_reason"] == "hard_rule"
    assert response.artifacts["intent_rationale"] == (
        "full_compliance_review_against_indexed_policies"
    )


@pytest.mark.asyncio
async def test_router_hard_rule_adhoc_test():
    engine = _TrackingReviewAgent()
    intent = _RecordingIntent(mode="policy_compare")
    router = ReviewRouter(case2_agent=engine, intent_llm=intent)

    # When has_pasted_policies=True and has_contract_text=True, route to adhoc_test directly
    response = await router.execute(
        AgentRequest(
            query="Review paste",
            contract_text="My contract text",
            policies=[PolicyInput(title="P", text="Some policy text")],
        )
    )

    # Since Case 4 (adhoc_test) agent is None in this router construct, it should fail with unimplemented
    assert response.success is False
    assert engine.calls == 0
    assert intent.calls == 0  # Bypassed LLM completely
    assert response.artifacts["review_mode"] == "adhoc_test"
    assert response.artifacts["intent_source"] == "fallback"
    assert response.artifacts["review_mode_reason"] == "hard_rule"


@pytest.mark.asyncio
async def test_router_hard_rule_requires_contract_text_not_id_only():
    """contract_document_id + pasted policies must not hard-route to Case 4."""
    engine = _TrackingReviewAgent()
    intent = _RecordingIntent(mode="policy_compare")
    router = ReviewRouter(case2_agent=engine, intent_llm=intent)

    response = await router.execute(
        AgentRequest(
            query="Need a general compliance assessment of the document",
            contract_document_id=str(uuid4()),
            policies=[PolicyInput(title="P", text="Some policy text")],
        )
    )

    assert response.success is True
    assert engine.calls == 1
    assert intent.calls == 1
    assert response.artifacts["review_mode"] == "policy_compare"
    assert response.artifacts["intent_source"] == "llm"


@pytest.mark.asyncio
async def test_router_case4_live_hard_rule_dispatches_to_adhoc_agent():
    engine = _TrackingReviewAgent()
    adhoc = _RecordingAdhocAgent()
    intent = _RecordingIntent(mode="policy_compare")
    router = ReviewRouter(case2_agent=engine, case4_agent=adhoc, intent_llm=intent)

    response = await router.execute(
        AgentRequest(
            query="Review paste",
            contract_text="My contract text",
            policies=[PolicyInput(title="P", text="Some policy text")],
        )
    )

    assert response.success is True
    assert response.output == "adhoc-ok"
    assert adhoc.calls == 1
    assert engine.calls == 0
    assert intent.calls == 0
    assert response.artifacts["review_mode"] == "adhoc_test"
    assert response.artifacts["review_mode_reason"] == "hard_rule"


@pytest.mark.asyncio
async def test_signals_read_policies_from_session_matter():
    engine = _TrackingReviewAgent()
    adhoc = _RecordingAdhocAgent()
    intent = _RecordingIntent(mode="policy_compare")
    router = ReviewRouter(case2_agent=engine, case4_agent=adhoc, intent_llm=intent)

    response = await router.execute(
        AgentRequest(
            query="Review paste",
            contract_text="My contract text",
            context={
                "session": {
                    "matter": {
                        "policies": [{"title": "Stored P", "text": "Stored policy body"}],
                    }
                }
            },
        )
    )

    assert response.success is True
    assert adhoc.calls == 1
    assert intent.calls == 0
    assert response.artifacts["review_mode"] == "adhoc_test"
    assert response.artifacts["signals"]["has_pasted_policies"] is True


@pytest.mark.asyncio
async def test_explicit_review_mode_skips_intent_llm():
    engine = _TrackingReviewAgent()
    intent = _RecordingIntent(mode="contract_qa")
    router = ReviewRouter(case2_agent=engine, intent_llm=intent)

    response = await router.execute(
        AgentRequest(
            query="anything",
            contract_document_id=str(uuid4()),
            context={"review_mode": "policy_compare"},
        )
    )
    assert intent.calls == 0
    assert engine.calls == 1
    assert response.artifacts["intent_source"] == "explicit"
    assert response.artifacts["review_mode"] == "policy_compare"


@pytest.mark.asyncio
async def test_signals_include_pasted_policies():
    engine = _TrackingReviewAgent()
    intent = _RecordingIntent(mode="adhoc_test")
    router = ReviewRouter(case2_agent=engine, intent_llm=intent)

    await router.execute(
        AgentRequest(
            query="try this",
            policies=[PolicyInput(title="P", text="Policy body")],
        )
    )
    assert intent.last_signals is not None
    assert intent.last_signals["has_contract"] is False
    assert intent.last_signals["has_contract_text"] is False
    assert intent.last_signals["has_pasted_policies"] is True


@pytest.mark.asyncio
async def test_orch_same_hook_uses_router():
    """Main orch still uses registry key 'review' — router sits on that hook."""
    engine = _TrackingReviewAgent()
    router = ReviewRouter(
        case2_agent=engine,
        intent_llm=FixedIntentLLM(mode="policy_compare"),
    )
    registry = AgentRegistry()
    registry.register("review", router)
    orch = QueryOrchestrator(registry=registry)

    response = await orch.handle(
        AgentRequest(
            query="Review this NDA for compliance",
            task_type="review",
            contract_document_id=str(uuid4()),
            policy_document_ids=[str(uuid4())],
        )
    )
    assert response.agent == "review"
    assert response.success is True
    assert engine.calls == 1
    assert response.artifacts["review_mode"] == "policy_compare"


@pytest.mark.asyncio
async def test_orch_case1_live_via_router_does_not_run_case2():
    """Orch routes contract_qa to live Case 1; Case 2 agent is never called."""
    engine = _TrackingReviewAgent()
    case1 = ContractAgent(
        qa_llm=FixedContractQaLLM(
            ContractQaResult(
                question_type="explain",
                found=True,
                summary="Payment is due in 30 days.",
                contract_quote="payment is due in 30 days",
                confidence=0.85,
                section_id=None,
                section_title=None,
                not_found_reason=None,
            )
        )
    )
    router = ReviewRouter(
        case2_agent=engine,
        case1_agent=case1,
        intent_llm=FixedIntentLLM(mode="contract_qa"),
    )
    registry = AgentRegistry()
    registry.register("review", router)
    orch = QueryOrchestrator(registry=registry)

    response = await orch.handle(
        AgentRequest(
            query="What does the contract say about payment?",
            task_type="review",
            contract_text="The payment is due in 30 days of invoice receipt.",
        )
    )
    assert response.success is True
    assert engine.calls == 0
    assert response.artifacts["review_mode"] == "contract_qa"
    assert response.artifacts.get("contract_qa", {}).get("found") is True


class _UnavailableIntent:
    async def classify(self, query: str, *, signals=None) -> ReviewModeDecision:
        return ReviewModeDecision(
            mode="policy_compare",
            confidence=0.0,
            reason="intent_unavailable",
            intent_source="unavailable",
            rationale="intent llm unavailable",
            signals=dict(signals or {}),
            routing_unavailable=True,
            intent_fail_reason="rate_limit",
            llm_retry_count=2,
        )


@pytest.mark.asyncio
async def test_router_routing_unavailable_does_not_dispatch_case2():
    engine = _TrackingReviewAgent()
    router = ReviewRouter(case2_agent=engine, intent_llm=_UnavailableIntent())

    response = await router.execute(
        AgentRequest(
            # Ambiguous enough to skip hard rules and hit the intent LLM.
            query="Thoughts on next steps for this?",
            contract_text="Vendor shall indemnify Client.",
        )
    )

    assert response.success is False
    assert engine.calls == 0
    assert response.artifacts["error_code"] == "ROUTING_UNAVAILABLE"
    assert response.artifacts["response_usable"] is False
    assert response.artifacts["intent_fail_reason"] == "rate_limit"
    assert "routing_warnings" not in (response.artifacts or {})


@pytest.mark.asyncio
async def test_router_hard_rule_still_dispatches_when_intent_would_fail():
    engine = _TrackingReviewAgent()
    adhoc = _RecordingAdhocAgent()
    router = ReviewRouter(
        case2_agent=engine,
        case4_agent=adhoc,
        intent_llm=_UnavailableIntent(),
    )

    response = await router.execute(
        AgentRequest(
            query="Review paste",
            contract_text="My contract text",
            policies=[PolicyInput(title="P", text="Some policy text")],
        )
    )

    assert response.success is True
    assert adhoc.calls == 1
    assert engine.calls == 0
    assert response.artifacts["review_mode"] == "adhoc_test"
    assert response.artifacts["review_mode_reason"] == "hard_rule"
