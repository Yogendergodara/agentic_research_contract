"""Tests for ResearchAgent session threading and timeout handling.

The LangGraph graph is replaced with a fake so no real LLM/HTTP calls happen.
"""

import asyncio

import pytest
from langchain_core.messages import AIMessage

from legal_ai_platform.agents.research.research_agent import (
    ResearchAgent,
    _ConfidenceMarkerStreamFilter,
    _strip_confidence_markers,
)
from legal_ai_platform.models.agent import AgentRequest
from legal_ai_platform.models.research import ResearchMode


class _FakeGraph:
    def __init__(self, state, delay: float = 0.0):
        self._state = state
        self._delay = delay
        self.last_config = None

    async def ainvoke(self, _input, config=None):
        self.last_config = config
        if self._delay:
            await asyncio.sleep(self._delay)
        return self._state


def _make_agent(state, delay: float = 0.0, timeout: float | None = None) -> ResearchAgent:
    agent = ResearchAgent(retrieval_client=object(), timeout_seconds=timeout)
    fake = _FakeGraph(state, delay=delay)
    for mode in ResearchMode:
        agent._strategies[mode]._graph = fake
    agent._graph = fake
    return agent


@pytest.mark.asyncio
async def test_completed_report_sets_session_and_not_awaiting():
    agent = _make_agent({"final_report": "# Memo\nFindings.", "messages": []})
    response = await agent.execute(
        AgentRequest(query="limitation period?", session_id="session-abc")
    )
    assert response.success is True
    assert response.output.startswith("# Memo")
    assert response.awaiting_input is False
    assert response.session_id == "session-abc"


@pytest.mark.asyncio
async def test_clarification_surfaces_question_and_awaiting_input():
    state = {"messages": [AIMessage(content="Which jurisdiction and contract type?")]}
    agent = _make_agent(state)
    response = await agent.execute(
        AgentRequest(query="contract help", session_id="session-abc")
    )
    assert response.awaiting_input is True
    assert "jurisdiction" in response.output


@pytest.mark.asyncio
async def test_research_directions_surfaces_awaiting_input():
    state = {
        "messages": [AIMessage(content="I can research this from these angles:\n\n1. Option A")],
        "research_directions": [
            "IAMAI v RBI — RBI cryptocurrency restrictions",
            "PMLA enforcement on virtual digital assets",
        ],
    }
    agent = _make_agent(state)
    response = await agent.execute(
        AgentRequest(query="cryptocurrency regulation", session_id="session-abc")
    )
    assert response.awaiting_input is True
    assert len(response.research_directions) == 2
    assert "IAMAI" in response.research_directions[0]


@pytest.mark.asyncio
async def test_user_id_and_role_passed_to_graph():
    agent = _make_agent({"final_report": "ok", "messages": []})
    response = await agent.execute(
        AgentRequest(
            query="follow up",
            session_id="session-123",
            tenant_id="tenant-abc",
            user_id="user-xyz",
            role="tenant_user",
        )
    )
    assert response.session_id == "session-123"
    assert agent._graph.last_config == {
        "configurable": {
            "thread_id": "session-123",
            "tenant_id": "tenant-abc",
            "user_id": "user-xyz",
            "role": "tenant_user",
            "research_mode": "normal",
        },
        "recursion_limit": 150,
    }


@pytest.mark.asyncio
async def test_session_id_and_tenant_id_passed_to_graph():
    agent = _make_agent({"final_report": "ok", "messages": []})
    response = await agent.execute(
        AgentRequest(query="follow up", session_id="session-123", tenant_id="tenant-abc")
    )
    assert response.session_id == "session-123"
    assert agent._graph.last_config == {
        "configurable": {
            "thread_id": "session-123",
            "tenant_id": "tenant-abc",
            "research_mode": "normal",
        },
        "recursion_limit": 150,
    }


@pytest.mark.asyncio
async def test_sources_populated_from_state():
    state = {
        "final_report": "# Memo",
        "messages": [],
        "turn_retrieved_sources": [
            {
                "url": "https://indiankanoon.org/doc/1/",
                "title": "Test Case",
                "authority_tier": "primary",
                "fetched": True,
                "citation": "2024 INSC 1",
                "excerpt": "Ratio text",
                "source_type": "indiankanoon",
            }
        ],
    }
    agent = _make_agent(state)
    response = await agent.execute(
        AgentRequest(query="case law?", session_id="session-abc")
    )
    research = response.artifacts["research"]
    assert len(research["sources"]) == 1
    assert research["sources"][0]["source"] == "indiankanoon"
    assert research["sources"][0]["metadata"]["fetched"] is True


@pytest.mark.asyncio
async def test_session_id_is_preserved_and_passed_to_graph():
    agent = _make_agent({"final_report": "ok", "messages": []})
    response = await agent.execute(
        AgentRequest(query="follow up", session_id="session-123")
    )
    assert response.session_id == "session-123"
    assert agent._graph.last_config == {
        "configurable": {
            "thread_id": "session-123",
            "tenant_id": None,
            "research_mode": "normal",
        },
        "recursion_limit": 150,
    }


@pytest.mark.asyncio
async def test_timeout_returns_error_response():
    agent = _make_agent({"final_report": "late"}, delay=0.2, timeout=0.01)
    response = await agent.execute(
        AgentRequest(query="slow query", session_id="session-retry")
    )
    assert response.success is False
    assert "timed out" in (response.error or "")
    assert response.session_id == "session-retry"


def test_missing_session_id_allowed_for_guest():
    req = AgentRequest(query="guest query")
    assert req.session_id is None


def test_strip_confidence_markers_removes_inline_tags():
    text = (
        "## Direct Answer\n\n"
        "**[ESTABLISHED]** Section 302 IPC defines murder [Indian Kanoon:1].\n"
        "[LIKELY] The court will follow precedent. [NOT FOUND] No data.\n"
        "[UNCERTAIN] Outcome unclear.\n"
        "## Key Authorities\n\n"
        "[Indian Kanoon:1] [VERIFIED] — Alpha v Beta\n"
        "[Indian Kanoon:2] [SNIPPET] — Gamma v Delta\n"
    )
    cleaned = _strip_confidence_markers(text)
    assert "[ESTABLISHED]" not in cleaned
    assert "[LIKELY]" not in cleaned
    assert "[NOT FOUND]" not in cleaned
    assert "[UNCERTAIN]" not in cleaned
    assert "[VERIFIED]" not in cleaned
    assert "[SNIPPET]" not in cleaned
    # Legitimate citations are preserved.
    assert "[Indian Kanoon:1]" in cleaned
    assert "Section 302 IPC defines murder" in cleaned


def test_report_in_response_is_stripped():
    state = {
        "final_report": "**[ESTABLISHED]** Murder is defined in s.302.",
        "messages": [],
    }
    agent = _make_agent(state)

    async def _run():
        return await agent.execute(
            AgentRequest(query="s302?", session_id="session-abc")
        )

    response = asyncio.run(_run())
    assert "[ESTABLISHED]" not in response.output
    assert response.output.startswith("Murder is defined")


@pytest.mark.parametrize(
    "chunks",
    [
        ["**[ESTABLISHED]** ", "Section 302 defines murder."],
        ["**[", "ESTABLISHED]", "** Section 302 defines murder."],
        ["**", "[EST", "ABL", "ISHED]", "** Section 302 defines murder."],
        ["[LIKELY] ", "Section 302 defines murder."],
    ],
)
def test_stream_filter_strips_markers_across_chunk_boundaries(chunks):
    flt = _ConfidenceMarkerStreamFilter()
    out = "".join(flt.push(c) for c in chunks) + flt.flush()
    assert "ESTABLISHED" not in out
    assert "LIKELY" not in out
    assert "[" not in out
    assert "Section 302 defines murder." in out


def test_stream_filter_preserves_citations_and_bold():
    flt = _ConfidenceMarkerStreamFilter()
    chunks = ["**Murder** is ", "defined ", "[Indian Kanoon:1]", " in s.302."]
    out = "".join(flt.push(c) for c in chunks) + flt.flush()
    assert out == "**Murder** is defined [Indian Kanoon:1] in s.302."


@pytest.mark.asyncio
async def test_retrieval_rounds_metric_emitted_from_state():
    """Regression: retrieval_round_count from the graph state must reach the
    ResearchCompleted event (the metric silently reported 0 for months)."""
    from legal_ai_platform.observability.events import ResearchCompleted

    state = {"final_report": "# Memo", "messages": [], "retrieval_round_count": 3}
    agent = _make_agent(state)

    class _RecorderHooks:
        def __init__(self):
            self.events = []

        def emit(self, event):
            self.events.append(event)

    agent.hooks = _RecorderHooks()
    await agent.execute(AgentRequest(query="case law?", session_id="session-abc"))

    completed = [e for e in agent.hooks.events if isinstance(e, ResearchCompleted)]
    assert len(completed) == 1
    assert completed[0].retrieval_rounds == 3
