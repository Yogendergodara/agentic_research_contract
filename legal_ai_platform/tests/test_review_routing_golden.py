"""Golden routing fixture table — docs contract, no live intent LLM in CI."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from legal_ai_platform.agents.base.base_agent import BaseAgent
from legal_ai_platform.agents.contracts.contract_agent import ContractAgent
from legal_ai_platform.agents.contracts.qa_llm import ContractQaResult, FixedContractQaLLM
from legal_ai_platform.models.agent import AgentRequest, AgentResponse, PolicyInput
from legal_ai_platform.review_orch import FixedIntentLLM, ReviewRouter
from legal_ai_platform.review_orch.prompts import INTENT_SYSTEM_PROMPT, build_intent_user_prompt

_FIXTURE_PATH = Path(__file__).parent / "fixtures" / "review_routing_golden.json"


def _load_golden_rows() -> list[dict[str, Any]]:
    with _FIXTURE_PATH.open(encoding="utf-8") as fh:
        return json.load(fh)


GOLDEN_ROWS = _load_golden_rows()
GOLDEN_IDS = [row["id"] for row in GOLDEN_ROWS]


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
        )


def _case1_agent() -> ContractAgent:
    return ContractAgent(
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


def _build_request(row_id: str) -> AgentRequest:
    """Map golden row id → AgentRequest that exercises the intended routing path."""
    policies = [PolicyInput(title="P", text="Policy body for routing test.")]
    contract_text = "Payment within 45 days. Indemnity covers third-party claims."

    if row_id == "hard_paste_no_quote":
        return AgentRequest(
            query="Test this draft against the pasted policies",
            contract_text=contract_text,
            policies=policies,
        )

    if row_id == "paste_quote_clause_comply":
        return AgentRequest(
            query="Does this indemnity clause comply with the pasted policy?",
            contract_text=contract_text,
            policies=policies,
            context={"contract_quote": "Indemnity covers third-party claims."},
        )

    if row_id == "paste_quote_full_review":
        return AgentRequest(
            query="Please run a full review of this draft against the pasted policies",
            contract_text=contract_text,
            policies=policies,
            context={"contract_quote": "Indemnity covers third-party claims."},
        )

    if row_id == "session_quote_stale_full_test":
        return AgentRequest(
            query="Run a full test of the whole agreement against these pasted policies",
            contract_text=contract_text,
            policies=policies,
            context={
                "session": {
                    "matter": {
                        "contract_quote": "leftover quote from prior scoped turn",
                    }
                }
            },
        )

    if row_id == "no_policy_contract_qa":
        return AgentRequest(
            query="What does the contract say about indemnity?",
            contract_text=contract_text,
        )

    if row_id == "indexed_full_review":
        return AgentRequest(
            query="Review the whole contract against our indexed policies",
            contract_document_id=str(uuid4()),
            policy_document_ids=[str(uuid4())],
        )

    if row_id == "topic_vs_policy_no_paste":
        return AgentRequest(
            query="Does payment match our policy?",
            contract_text=contract_text,
            policy_document_ids=[str(uuid4())],
        )

    if row_id == "hybrid_survival_vs_policy":
        return AgentRequest(
            query=(
                "What's the confidentiality survival period in the contract, "
                "and does the policy specify anything different?"
            ),
            contract_text=(
                "Confidentiality obligations survive termination for three (3) years."
            ),
        )

    raise ValueError(f"unknown golden row id: {row_id}")


def _row_by_id(row_id: str) -> dict[str, Any]:
    for row in GOLDEN_ROWS:
        if row["id"] == row_id:
            return row
    raise KeyError(row_id)


def test_golden_fixture_has_minimum_rows():
    assert len(GOLDEN_ROWS) >= 6
    for required in (
        "hard_paste_no_quote",
        "paste_quote_clause_comply",
        "paste_quote_full_review",
        "session_quote_stale_full_test",
        "no_policy_contract_qa",
        "indexed_full_review",
        "topic_vs_policy_no_paste",
        "hybrid_survival_vs_policy",
    ):
        assert required in GOLDEN_IDS


def test_intent_prompt_has_full_review_quote_tiebreak():
    prompt = INTENT_SYSTEM_PROMPT.lower()
    assert "full" in prompt and "whole-contract" in prompt
    assert "adhoc_test" in prompt
    assert "this clause/quote" in prompt or "this clause" in prompt
    assert "scoped_check" in prompt


def test_intent_prompt_mirrors_hard_rule_no_quote():
    prompt = INTENT_SYSTEM_PROMPT.lower()
    assert "no has_request_quote" in prompt or "no request quote" in prompt
    assert "prefer adhoc_test" in prompt
    assert "hard-routes" in prompt

    user_note = build_intent_user_prompt(
        "test",
        {
            "has_pasted_policies": True,
            "has_contract_text": True,
            "has_request_quote": False,
        },
    ).lower()
    assert "no request quote" in user_note
    assert "adhoc_test" in user_note


@pytest.mark.parametrize("row_id", [r["id"] for r in GOLDEN_ROWS if r.get("hard_rule")])
@pytest.mark.asyncio
async def test_golden_hard_rule_rows(row_id: str):
    row = _row_by_id(row_id)
    engine = _TrackingReviewAgent()
    adhoc = _RecordingAdhocAgent()
    scoped = _RecordingScopedAgent()
    case1 = _case1_agent()
    router = ReviewRouter(
        case1_agent=case1,
        case2_agent=engine,
        case3_agent=scoped,
        case4_agent=adhoc,
    )

    response = await router.execute(_build_request(row_id))

    assert response.artifacts["review_mode"] == row["expected_mode"]
    assert response.artifacts["review_mode_reason"] == "hard_rule"
    expected = row["expected_mode"]
    if expected == "adhoc_test":
        assert adhoc.calls == 1
        assert engine.calls == 0
        assert scoped.calls == 0
    elif expected == "policy_compare":
        assert engine.calls == 1
        assert adhoc.calls == 0
        assert scoped.calls == 0
    elif expected == "scoped_check":
        assert scoped.calls == 1
        assert engine.calls == 0
        assert adhoc.calls == 0
    elif expected == "contract_qa":
        assert engine.calls == 0
        assert adhoc.calls == 0
        assert scoped.calls == 0
        assert response.success is True
    else:
        raise AssertionError(f"unexpected hard_rule mode: {expected}")


@pytest.mark.parametrize(
    "row_id",
    [r["id"] for r in GOLDEN_ROWS if not r.get("hard_rule")],
)
@pytest.mark.asyncio
async def test_golden_dispatch_fixed_intent(row_id: str):
    """Prove dispatch path for documented expected_mode (no live intent LLM)."""
    row = _row_by_id(row_id)
    expected = row["expected_mode"]

    engine = _TrackingReviewAgent()
    adhoc = _RecordingAdhocAgent()
    scoped = _RecordingScopedAgent()
    case1 = _case1_agent()

    router = ReviewRouter(
        case1_agent=case1,
        case2_agent=engine,
        case3_agent=scoped,
        case4_agent=adhoc,
        intent_llm=FixedIntentLLM(mode=expected),  # type: ignore[arg-type]
    )

    response = await router.execute(_build_request(row_id))

    assert response.success is True
    assert response.artifacts["review_mode"] == expected
    assert response.artifacts["review_mode_reason"] != "hard_rule"

    if expected == "contract_qa":
        assert response.output != "case2-ok"
        assert engine.calls == 0
    elif expected == "policy_compare":
        assert engine.calls == 1
        assert response.output == "case2-ok"
    elif expected == "scoped_check":
        assert scoped.calls == 1
        assert response.output == "scoped-ok"
    elif expected == "adhoc_test":
        assert adhoc.calls == 1
        assert response.output == "adhoc-ok"


@pytest.mark.asyncio
async def test_golden_hard_rule_paste_no_quote():
    row = _row_by_id("hard_paste_no_quote")
    engine = _TrackingReviewAgent()
    adhoc = _RecordingAdhocAgent()
    router = ReviewRouter(case2_agent=engine, case4_agent=adhoc)

    response = await router.execute(_build_request("hard_paste_no_quote"))

    assert response.artifacts["review_mode"] == row["expected_mode"]
    assert response.artifacts["review_mode_reason"] == "hard_rule"


@pytest.mark.asyncio
async def test_golden_dispatch_scoped_with_quote_comply():
    scoped = _RecordingScopedAgent()
    router = ReviewRouter(
        case2_agent=_TrackingReviewAgent(),
        case3_agent=scoped,
        case4_agent=_RecordingAdhocAgent(),
        intent_llm=FixedIntentLLM(mode="contract_qa"),  # hard rule must win
    )

    response = await router.execute(_build_request("paste_quote_clause_comply"))

    assert response.success is True
    assert scoped.calls == 1
    assert response.artifacts["review_mode"] == "scoped_check"
    assert response.artifacts["review_mode_reason"] == "hard_rule"


@pytest.mark.asyncio
async def test_golden_dispatch_adhoc_full_review_with_quote():
    adhoc = _RecordingAdhocAgent()
    router = ReviewRouter(
        case2_agent=_TrackingReviewAgent(),
        case3_agent=_RecordingScopedAgent(),
        case4_agent=adhoc,
        intent_llm=FixedIntentLLM(mode="scoped_check"),  # hard rule must win
    )

    response = await router.execute(_build_request("paste_quote_full_review"))

    assert response.success is True
    assert adhoc.calls == 1
    assert response.artifacts["review_mode"] == "adhoc_test"
    assert response.artifacts["review_mode_reason"] == "hard_rule"


@pytest.mark.asyncio
async def test_hybrid_survival_vs_policy_hard_routes_case3():
    scoped = _RecordingScopedAgent()
    router = ReviewRouter(
        case1_agent=_case1_agent(),
        case2_agent=_TrackingReviewAgent(),
        case3_agent=scoped,
        case4_agent=_RecordingAdhocAgent(),
        intent_llm=FixedIntentLLM(mode="contract_qa"),
    )
    response = await router.execute(_build_request("hybrid_survival_vs_policy"))
    assert response.artifacts["review_mode"] == "scoped_check"
    assert response.artifacts["review_mode_reason"] == "hard_rule"
    assert scoped.calls == 1
