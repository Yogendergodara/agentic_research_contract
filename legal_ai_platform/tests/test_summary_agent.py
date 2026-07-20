"""Tests for SummaryAgent + ReasoningMCPClient wiring."""

from __future__ import annotations

import pytest

from legal_ai_platform.agents.summary.summary_agent import SummaryAgent
from legal_ai_platform.models.agent import AgentRequest


class _FakeReasoningClient:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    async def summarize(self, content, *, source_type="raw_text", length="brief", focus=None):
        self.calls.append(
            {
                "content": content,
                "source_type": source_type,
                "length": length,
                "focus": focus,
            }
        )
        return {
            "summary": "A short summary.",
            "key_points": ["Point one", "Point two"],
            "model_used": "mock-fast",
            "tokens_used": 42,
            "latency_ms": 10,
            "request_id": "test-req",
        }


@pytest.mark.asyncio
async def test_summary_agent_raw_text():
    client = _FakeReasoningClient()
    agent = SummaryAgent(reasoning_client=client)  # type: ignore[arg-type]
    response = await agent.execute(
        AgentRequest(
            query="Summarize this",
            task_type="summary",
            context={"content": "Section 27 of the Contract Act voids restraint of trade."},
        )
    )
    assert response.success is True
    assert "A short summary." in response.output
    assert "Point one" in response.output
    assert client.calls[0]["source_type"] == "raw_text"
    assert client.calls[0]["length"] == "brief"


@pytest.mark.asyncio
async def test_summary_agent_chat_history():
    client = _FakeReasoningClient()
    agent = SummaryAgent(reasoning_client=client)  # type: ignore[arg-type]
    response = await agent.execute(
        AgentRequest(
            query="Summarize our conversation",
            conversation_history=[
                {"role": "user", "content": "What is IPC 415?"},
                {"role": "assistant", "content": "Cheating definition."},
            ],
        )
    )
    assert response.success is True
    assert client.calls[0]["source_type"] == "chat_history"
    assert "IPC 415" in client.calls[0]["content"]


@pytest.mark.asyncio
async def test_summary_agent_detailed_length():
    client = _FakeReasoningClient()
    agent = SummaryAgent(reasoning_client=client)  # type: ignore[arg-type]
    await agent.execute(
        AgentRequest(
            query="Give a detailed summary",
            context={"raw_text": "Long contract text about indemnity."},
        )
    )
    assert client.calls[0]["length"] == "detailed"


@pytest.mark.asyncio
async def test_summary_agent_session_transcript():
    client = _FakeReasoningClient()
    agent = SummaryAgent(reasoning_client=client)  # type: ignore[arg-type]
    response = await agent.execute(
        AgentRequest(
            query="Summarize this chat",
            context={
                "session": {
                    "transcript_recent": [
                        {"role": "user", "content": "Explain Section 27"},
                        {"role": "assistant", "content": "It voids restraint of trade."},
                    ]
                }
            },
        )
    )
    assert response.success is True
    assert client.calls[0]["source_type"] == "chat_history"
    assert "Section 27" in client.calls[0]["content"]


@pytest.mark.asyncio
async def test_summary_agent_missing_content():
    client = _FakeReasoningClient()
    agent = SummaryAgent(reasoning_client=client)  # type: ignore[arg-type]
    response = await agent.execute(AgentRequest(query="Summarize"))
    assert response.success is False
    assert "No content" in (response.error or "")
    assert client.calls == []


@pytest.mark.asyncio
async def test_summary_agent_uploaded_file_without_text():
    client = _FakeReasoningClient()
    agent = SummaryAgent(reasoning_client=client)  # type: ignore[arg-type]
    response = await agent.execute(
        AgentRequest(
            query="summarize this pdf",
            context={"uploaded_file": True},
            conversation_history=[
                {"role": "user", "content": "How to terminate an employee?"},
                {"role": "assistant", "content": "Under the IDA 1947..."},
            ],
        )
    )
    assert response.success is False
    assert "extract readable text" in (response.error or "").lower()
    assert client.calls == []
    assert "IDA" not in (response.output or "")


@pytest.mark.asyncio
async def test_summary_agent_uploaded_file_uses_document_not_history():
    client = _FakeReasoningClient()
    agent = SummaryAgent(reasoning_client=client)  # type: ignore[arg-type]
    response = await agent.execute(
        AgentRequest(
            query="summerize this",
            context={
                "uploaded_file": True,
                "content": "Twelve-Factor App: codebase, dependencies, config.",
                "source_type": "uploaded_document",
            },
            conversation_history=[
                {"role": "user", "content": "How to terminate an employee?"},
                {"role": "assistant", "content": "Under the IDA 1947..."},
            ],
        )
    )
    assert response.success is True
    assert client.calls[0]["source_type"] == "uploaded_document"
    assert "Twelve-Factor" in client.calls[0]["content"]
    assert "IDA" not in client.calls[0]["content"]


class _FailingReasoningClient:
    async def summarize(self, content, *, source_type="raw_text", length="brief", focus=None):
        raise RuntimeError(
            "reasoning-mcp tool 'summarize' failed after 2 attempts: Server error "
            "'502 Bad Gateway' for url 'http://reasoning-mcp:8003/tools/summarize'"
        )


@pytest.mark.asyncio
async def test_summary_agent_reasoning_client_failure_returns_friendly_message():
    """Regression: a raw upstream exception (with internal hostnames/URLs) must
    never reach the user — only a generic, safe message."""
    agent = SummaryAgent(reasoning_client=_FailingReasoningClient())  # type: ignore[arg-type]
    response = await agent.execute(
        AgentRequest(
            query="Summarize this",
            context={"content": "Some contract text to summarize."},
        )
    )
    assert response.success is False
    assert "reasoning-mcp" not in (response.error or "")
    assert "http://" not in (response.error or "")
    assert "502" not in (response.error or "")
    assert "temporarily unavailable" in (response.error or "").lower()
