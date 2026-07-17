"""Phase 1 integration: ReviewRouter fail-closed end-to-end."""

from __future__ import annotations

import pytest

from legal_ai_platform.agents.base.base_agent import BaseAgent
from legal_ai_platform.models.agent import AgentRequest, AgentResponse
from legal_ai_platform.review_orch import ERROR_ROUTING_UNAVAILABLE, ReviewRouter
from legal_ai_platform.review_orch.intent_llm import HttpIntentLLM


class _StubCase2(BaseAgent):
    agent_type = "review"

    def __init__(self) -> None:
        super().__init__()
        self.calls = 0

    async def execute(self, request: AgentRequest) -> AgentResponse:
        self.calls += 1
        return AgentResponse(agent=self.agent_type, task_type="review", success=True)


@pytest.mark.asyncio
async def test_router_fail_closed_missing_key_returns_routing_unavailable():
    engine = _StubCase2()
    router = ReviewRouter(
        case2_agent=engine,  # type: ignore[arg-type]
        intent_llm=HttpIntentLLM(api_key="", fail_closed=True),
    )
    response = await router.execute(
        AgentRequest(
            query="Review this contract",
            contract_text="Vendor shall indemnify Client.",
        )
    )
    assert response.success is False
    assert engine.calls == 0
    assert response.artifacts.get("error_code") == ERROR_ROUTING_UNAVAILABLE
    assert response.artifacts.get("response_usable") is False
    assert response.artifacts.get("intent_fail_reason") == "missing_api_key"
