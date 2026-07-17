"""Platform-layer sanitization — DIRECT_LLM and summary outputs must be scrubbed.

Research-graph answers are sanitized inside the graph; these two paths bypass
the graph entirely and previously shipped raw LLM text to the user.
"""

from __future__ import annotations

import pytest

from legal_ai_platform.agents.summary.summary_agent import SummaryAgent
from legal_ai_platform.intent_classification.routing_engine import RoutingEngine
from legal_ai_platform.models.agent import AgentRequest


class _LeakyLlmClient:
    async def call(self, prompt: str, model: str = "summarizer") -> str:
        return (
            "USER_INTENT: general_legal_info\n"
            "Mens rea is the mental element of a crime.\n"
            "RETRIEVAL_MODE: 1 — no retrieval needed"
        )


class _LeakyReasoningClient:
    async def summarize(self, content, *, source_type="raw_text", length="brief", focus=None):
        return {
            "summary": "TURN_TYPE: SUMMARY\nThe contract voids restraint of trade.",
            "key_points": ["Restraint of trade is void"],
        }


@pytest.mark.asyncio
async def test_direct_llm_response_is_sanitized():
    router = RoutingEngine(llm_client=_LeakyLlmClient())
    text = await router._generate_direct_response("Define mens rea")

    assert "Mens rea is the mental element of a crime." in text
    assert "USER_INTENT" not in text
    assert "RETRIEVAL_MODE" not in text


@pytest.mark.asyncio
async def test_summary_output_is_sanitized():
    agent = SummaryAgent(reasoning_client=_LeakyReasoningClient())  # type: ignore[arg-type]
    response = await agent.execute(
        AgentRequest(
            query="Summarize this",
            task_type="summary",
            context={"content": "Some contract text."},
        )
    )

    assert response.success is True
    assert "restraint of trade" in response.output.lower()
    assert "TURN_TYPE" not in response.output
