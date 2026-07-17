"""Case 1 ContractAgent — grounding, no-contract, router wiring."""

from __future__ import annotations

import pytest

from legal_ai_platform.agents.base.base_agent import BaseAgent
from legal_ai_platform.agents.contracts.contract_agent import ContractAgent
from legal_ai_platform.agents.contracts.qa_llm import ContractQaResult, FixedContractQaLLM
from legal_ai_platform.agents.contracts.quote_check import (
    QUOTE_MISSING_SUMMARY,
    QUOTE_VERIFY_FAILED_SUMMARY,
)
from legal_ai_platform.models.agent import AgentRequest, AgentResponse
from legal_ai_platform.orchestration.orchestrator import QueryOrchestrator
from legal_ai_platform.orchestration.registry import AgentRegistry
from legal_ai_platform.review_orch import FixedIntentLLM, ReviewRouter


def _qa(
    *,
    question_type: str = "explain",
    found: bool = True,
    summary: str = "Liability is capped at twelve months of fees.",
    quote: str = "The total liability shall not exceed the fees paid in the twelve (12) months.",
    suggestions: list[str] | None = None,
) -> FixedContractQaLLM:
    return FixedContractQaLLM(
        result=ContractQaResult(
            question_type=question_type,
            found=found,
            summary=summary,
            section_id="12.2",
            section_title="Limitation of Liability",
            contract_quote=quote,
            confidence=0.9,
            not_found_reason=None if found else "not_in_contract",
            suggestions=suggestions or [],
        )
    )


CONTRACT = (
    "12.2 Limitation of Liability\n"
    "The total liability shall not exceed the fees paid in the twelve (12) months.\n"
)


@pytest.mark.asyncio
async def test_no_contract_soft_not_found():
    agent = ContractAgent(qa_llm=_qa())
    response = await agent.execute(AgentRequest(query="What about indemnity?"))
    assert response.success is True
    qa = response.artifacts["contract_qa"]
    assert qa["found"] is False
    assert qa["not_found_reason"] == "no_contract"
    assert qa["contract_quote"] == ""
    assert qa["outcome"] == "not_found"


@pytest.mark.asyncio
async def test_explain_with_valid_quote():
    agent = ContractAgent(qa_llm=_qa())
    response = await agent.execute(
        AgentRequest(query="What is the liability cap?", contract_text=CONTRACT)
    )
    qa = response.artifacts["contract_qa"]
    assert qa["found"] is True
    assert qa["outcome"] == "answered"
    assert qa["question_type"] == "explain"
    assert "twelve (12) months" in qa["contract_quote"]
    assert response.output == qa["summary"]


@pytest.mark.asyncio
async def test_bad_quote_becomes_ungrounded():
    agent = ContractAgent(
        qa_llm=_qa(quote="Payment must be made within thirty days of invoice.")
    )
    response = await agent.execute(
        AgentRequest(query="payment?", contract_text=CONTRACT)
    )
    qa = response.artifacts["contract_qa"]
    assert qa["found"] is False
    assert qa["outcome"] == "not_found"
    assert qa["not_found_reason"] == "quote_not_in_contract"
    assert qa["contract_quote"] == ""
    assert qa["summary"] == QUOTE_VERIFY_FAILED_SUMMARY
    assert qa["suggestions"] == []


@pytest.mark.asyncio
async def test_missing_quote_on_needs_quote_type():
    agent = ContractAgent(qa_llm=_qa(quote=""))
    response = await agent.execute(
        AgentRequest(query="explain liability", contract_text=CONTRACT)
    )
    qa = response.artifacts["contract_qa"]
    assert qa["found"] is False
    assert qa["not_found_reason"] == "quote_missing"
    assert qa["summary"] == QUOTE_MISSING_SUMMARY


@pytest.mark.asyncio
async def test_summarize_allows_empty_quote():
    agent = ContractAgent(
        qa_llm=_qa(
            question_type="summarize",
            summary="This is a short liability-focused agreement.",
            quote="",
        )
    )
    response = await agent.execute(
        AgentRequest(query="Summarize this contract", contract_text=CONTRACT)
    )
    qa = response.artifacts["contract_qa"]
    assert qa["found"] is True
    assert qa["question_type"] == "summarize"
    assert qa["contract_quote"] == ""


@pytest.mark.asyncio
async def test_truncation_metadata_and_note():
    long_text = ("CLAUSE " + "x" * 200) 
    agent = ContractAgent(qa_llm=_qa(question_type="summarize", quote=""), max_contract_chars=50)
    response = await agent.execute(
        AgentRequest(query="Summarize", contract_text=long_text)
    )
    qa = response.artifacts["contract_qa"]
    assert qa["truncation"]["applied"] is True
    assert "truncated" in qa["summary"].lower()


@pytest.mark.asyncio
async def test_suggestions_capped_at_three():
    agent = ContractAgent(
        qa_llm=_qa(
            question_type="summarize",
            quote="",
            suggestions=["a", "b", "c", "d", "e"],
        )
    )
    response = await agent.execute(
        AgentRequest(query="overview", contract_text=CONTRACT)
    )
    assert len(response.artifacts["contract_qa"]["suggestions"]) == 3


@pytest.mark.asyncio
async def test_history_passed_to_llm():
    seen: dict = {}

    class _CaptureLLM:
        async def answer(self, *, query, contract_text, history_text, memory_text):
            seen["history"] = history_text
            seen["memory"] = memory_text
            return ContractQaResult(
                question_type="summarize",
                found=True,
                summary="ok",
                section_id=None,
                section_title=None,
                contract_quote="",
                confidence=0.5,
                not_found_reason=None,
                suggestions=[],
            )

    agent = ContractAgent(qa_llm=_CaptureLLM())
    await agent.execute(
        AgentRequest(
            query="again?",
            contract_text=CONTRACT,
            context={
                "session": {
                    "transcript_recent": [
                        {"role": "user", "content": "earlier ask"},
                        {"role": "assistant", "content": "earlier answer"},
                    ],
                    "memory_snippets": "prior matter note",
                    "matter": {},
                }
            },
        )
    )
    assert "earlier ask" in seen["history"]
    assert "prior matter note" in seen["memory"]


@pytest.mark.asyncio
async def test_router_case1_live_does_not_call_case2():
    class _TrackingReview(BaseAgent):
        agent_type = "review"

        def __init__(self) -> None:
            super().__init__()
            self.calls = 0

        async def execute(self, request: AgentRequest) -> AgentResponse:
            self.calls += 1
            return AgentResponse(agent="review", task_type="review", output="case2")

    case2 = _TrackingReview()
    case1 = ContractAgent(qa_llm=_qa())
    router = ReviewRouter(
        case1_agent=case1,
        case2_agent=case2,
        intent_llm=FixedIntentLLM(mode="contract_qa"),
    )
    response = await router.execute(
        AgentRequest(query="What is liability?", contract_text=CONTRACT)
    )
    assert case2.calls == 0
    assert response.success is True
    assert response.artifacts["review_mode"] == "contract_qa"
    assert response.artifacts["contract_qa"]["found"] is True


@pytest.mark.asyncio
async def test_orch_case1_via_same_review_hook():
    case1 = ContractAgent(qa_llm=_qa())
    router = ReviewRouter(
        case1_agent=case1,
        case2_agent=_TrackingPass(),
        intent_llm=FixedIntentLLM(mode="contract_qa"),
    )
    registry = AgentRegistry()
    registry.register("review", router)
    orch = QueryOrchestrator(registry=registry)
    response = await orch.handle(
        AgentRequest(
            query="What is the liability cap?",
            task_type="review",
            contract_text=CONTRACT,
            context={"review_mode": "contract_qa"},
        )
    )
    assert response.artifacts["review_mode"] == "contract_qa"
    assert "contract_qa" in response.artifacts


class _TrackingPass(BaseAgent):
    agent_type = "review"

    async def execute(self, request: AgentRequest) -> AgentResponse:
        return AgentResponse(agent="review", task_type="review", output="case2", success=True)


# --- Case 1 ops polish (C1-A / C1-B / C1-C) ---


@pytest.mark.asyncio
async def test_outcome_answered_on_grounded():
    agent = ContractAgent(qa_llm=_qa())
    response = await agent.execute(
        AgentRequest(query="What is the liability cap?", contract_text=CONTRACT)
    )
    assert response.success is True
    assert response.artifacts["contract_qa"]["outcome"] == "answered"
    assert response.artifacts["contract_qa"]["found"] is True


@pytest.mark.asyncio
async def test_outcome_not_found_no_contract():
    agent = ContractAgent(qa_llm=_qa())
    response = await agent.execute(AgentRequest(query="anything"))
    assert response.success is True
    assert response.artifacts["contract_qa"]["outcome"] == "not_found"


@pytest.mark.asyncio
async def test_outcome_error_on_llm_failure():
    agent = ContractAgent(
        qa_llm=FixedContractQaLLM(
            result=ContractQaResult(
                question_type="explain",
                found=False,
                summary="I couldn’t complete contract Q&A right now (model/service error). Please retry.",
                section_id=None,
                section_title=None,
                contract_quote="",
                confidence=0.0,
                not_found_reason="llm_error",
                suggestions=[],
                raw_ok=False,
                error_reason="llm_error",
            )
        )
    )
    response = await agent.execute(
        AgentRequest(query="What is liability?", contract_text=CONTRACT)
    )
    assert response.success is True
    qa = response.artifacts["contract_qa"]
    assert qa["outcome"] == "error"
    assert qa["found"] is False
    assert "model/service error" in qa["summary"].lower()
    assert qa["not_found_reason"] == "llm_error"


@pytest.mark.asyncio
async def test_history_capped_by_chars():
    seen: dict = {}

    class _CaptureLLM:
        async def answer(self, *, query, contract_text, history_text, memory_text):
            seen["history"] = history_text
            return ContractQaResult(
                question_type="summarize",
                found=True,
                summary="ok",
                section_id=None,
                section_title=None,
                contract_quote="",
                confidence=0.5,
                not_found_reason=None,
                suggestions=[],
            )

    huge = "X" * 5000
    agent = ContractAgent(
        qa_llm=_CaptureLLM(),
        history_turns=10,
        history_max_chars=2000,
    )
    await agent.execute(
        AgentRequest(
            query="again?",
            contract_text=CONTRACT,
            context={
                "session": {
                    "transcript_recent": [
                        {"role": "user", "content": f"old {huge}"},
                        {"role": "assistant", "content": f"mid {huge}"},
                        {"role": "user", "content": "recent short ask"},
                    ],
                    "matter": {},
                }
            },
        )
    )
    assert len(seen["history"]) <= 2000
    assert "recent short ask" in seen["history"]


@pytest.mark.asyncio
async def test_memory_capped_by_chars():
    seen: dict = {}

    class _CaptureLLM:
        async def answer(self, *, query, contract_text, history_text, memory_text):
            seen["memory"] = memory_text
            return ContractQaResult(
                question_type="summarize",
                found=True,
                summary="ok",
                section_id=None,
                section_title=None,
                contract_quote="",
                confidence=0.5,
                not_found_reason=None,
                suggestions=[],
            )

    agent = ContractAgent(qa_llm=_CaptureLLM(), memory_max_chars=100)
    await agent.execute(
        AgentRequest(
            query="q",
            contract_text=CONTRACT,
            context={"session": {"memory_snippets": "M" * 500, "matter": {}}},
        )
    )
    assert len(seen["memory"]) <= 100


@pytest.mark.asyncio
async def test_window_late_clause_query_anchor():
    late_quote = (
        "Customer shall pay undisputed invoices within ninety (90) days of UNIQUE_LATE_PAY."
    )
    long_contract = ("PADDING " * 3000) + "\n" + late_quote + "\n"
    max_chars = 800
    assert late_quote not in long_contract[:max_chars]

    seen: dict = {}

    class _CaptureLLM:
        async def answer(self, *, query, contract_text, history_text, memory_text):
            seen["contract"] = contract_text
            return ContractQaResult(
                question_type="explain",
                found=True,
                summary="Payment is net 90.",
                section_id=None,
                section_title=None,
                contract_quote=late_quote,
                confidence=0.9,
                not_found_reason=None,
                suggestions=[],
            )

    agent = ContractAgent(qa_llm=_CaptureLLM(), max_contract_chars=max_chars)
    response = await agent.execute(
        AgentRequest(
            query="What are the payment terms UNIQUE_LATE_PAY?",
            contract_text=long_contract,
        )
    )
    qa = response.artifacts["contract_qa"]
    assert qa["truncation"]["applied"] is True
    assert qa["truncation"]["mode"] in {
        "query_window",
        "quote_window",
        "section_window",
        "head",
    }
    # Query keyword UNIQUE_LATE_PAY should pull window onto late clause
    assert "UNIQUE_LATE_PAY" in seen["contract"]
    assert qa["found"] is True
    assert qa["outcome"] == "answered"


@pytest.mark.asyncio
async def test_quote_grounding_uses_full_contract():
    """Quote may sit outside the LLM window but still verify against full text."""
    late_quote = "The indemnity UNIQUE_FULL_GATE covers third-party IP claims only."
    long_contract = ("HEAD " * 2000) + late_quote
    max_chars = 200
    # Force head window (no useful query tokens matching late clause)
    agent = ContractAgent(
        qa_llm=_qa(quote=late_quote, summary="Indemnity is IP-only."),
        max_contract_chars=max_chars,
    )
    response = await agent.execute(
        AgentRequest(
            query="zzzz",  # no useful anchor → head truncate
            contract_text=long_contract,
            context={"contract_quote": late_quote},  # window around quote for LLM
        )
    )
    qa = response.artifacts["contract_qa"]
    # User quote anchors window; grounding still uses full contract
    assert qa["found"] is True
    assert qa["contract_quote"] == late_quote
    assert qa["outcome"] == "answered"
    assert qa["truncation"]["mode"] == "quote_window"


@pytest.mark.asyncio
async def test_id_only_still_soft_not_found():
    agent = ContractAgent(qa_llm=_qa())
    response = await agent.execute(
        AgentRequest(
            query="What is liability?",
            contract_document_id="11111111-1111-1111-1111-111111111111",
        )
    )
    assert response.success is True
    qa = response.artifacts["contract_qa"]
    assert qa["found"] is False
    assert qa["not_found_reason"] == "contract_id_only"
    assert qa["outcome"] == "not_found"
    assert "document id" in qa["summary"].lower() or "document ID" in qa["summary"] or "id" in qa["summary"].lower()


# --- Case 1 prompt polish (CP-1…CP-4) ---


def test_contract_prompt_ambiguous_query_rule():
    from legal_ai_platform.agents.contracts.prompts import CONTRACT_QA_SYSTEM_PROMPT

    text = CONTRACT_QA_SYSTEM_PROMPT
    assert "ambiguous_query" in text
    assert "Short topic queries" in text


def test_contract_prompt_yes_no_format():
    from legal_ai_platform.agents.contracts.prompts import CONTRACT_QA_SYSTEM_PROMPT

    text = CONTRACT_QA_SYSTEM_PROMPT
    assert "Yes, No, or Unclear" in text
    assert "question_type=yes_no" in text or "yes_no" in text


def test_contract_prompt_suggestion_rules():
    from legal_ai_platform.agents.contracts.prompts import CONTRACT_QA_SYSTEM_PROMPT

    text = CONTRACT_QA_SYSTEM_PROMPT
    assert "Default suggestions to []" in text
    assert "open exploratory" in text.casefold() or "exploratory asks" in text
    assert "Direct factual questions" not in text  # vague wording removed


def test_contract_prompt_language_rule():
    from legal_ai_platform.agents.contracts.prompts import CONTRACT_QA_SYSTEM_PROMPT

    text = CONTRACT_QA_SYSTEM_PROMPT
    assert "same language as the user query" in text
    assert "verbatim from the contract text" in text
