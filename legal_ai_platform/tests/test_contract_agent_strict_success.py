"""Phase 2 — ContractAgent strict success (P0-4)."""

import pytest

from legal_ai_platform.agents.contracts.contract_agent import ContractAgent
from legal_ai_platform.agents.contracts.qa_llm import ContractQaResult
from legal_ai_platform.models.agent import AgentRequest

CONTRACT = (
    "Section 1. The Vendor shall indemnify the Client against third-party claims "
    "arising from the Vendor's negligence."
)


class _ErrorLLM:
    async def answer(self, *, query, contract_text, history_text, memory_text):
        return ContractQaResult(
            question_type="explain",
            found=False,
            summary="I couldn't complete contract Q&A right now (model/service error). Please retry.",
            section_id=None,
            section_title=None,
            contract_quote="",
            confidence=0.0,
            not_found_reason="llm_error",
            suggestions=[],
            raw_ok=False,
            error_reason="llm_error",
        )


@pytest.mark.asyncio
async def test_strict_success_false_legacy_error_success():
    agent = ContractAgent(qa_llm=_ErrorLLM(), strict_success=False)
    response = await agent.execute(
        AgentRequest(query="What is liability?", contract_text=CONTRACT)
    )
    assert response.success is True
    assert response.artifacts["response_usable"] is False
    assert response.artifacts["contract_qa"]["outcome"] == "error"


@pytest.mark.asyncio
async def test_strict_success_true_error_success_false():
    agent = ContractAgent(qa_llm=_ErrorLLM(), strict_success=True)
    response = await agent.execute(
        AgentRequest(query="What is liability?", contract_text=CONTRACT)
    )
    assert response.success is False
    assert response.artifacts["response_usable"] is False
    assert response.artifacts["contract_qa"]["outcome"] == "error"


@pytest.mark.asyncio
async def test_strict_success_true_not_found_still_success():
    class _NotFoundLLM:
        async def answer(self, *, query, contract_text, history_text, memory_text):
            return ContractQaResult(
                question_type="locate",
                found=False,
                summary="Not stated.",
                section_id=None,
                section_title=None,
                contract_quote="",
                confidence=0.0,
                not_found_reason="topic_not_in_contract",
                suggestions=[],
                raw_ok=True,
            )

    agent = ContractAgent(qa_llm=_NotFoundLLM(), strict_success=True)
    response = await agent.execute(
        AgentRequest(query="Is net 90 stated?", contract_text=CONTRACT)
    )
    assert response.success is True
    assert response.artifacts["response_usable"] is True
    assert response.artifacts["contract_qa"]["outcome"] == "not_found"
