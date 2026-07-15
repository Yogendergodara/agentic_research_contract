"""Tests for matter-scoped episodic memory."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from langchain_core.messages import HumanMessage, SystemMessage

from deep_research_from_scratch.memory_backend import FileMemoryBackend, MemoryHit
from deep_research_from_scratch.memory_tools import build_session_context
from deep_research_from_scratch.postgres_memory_reader import format_matter_history_for_prompt
from deep_research_from_scratch.research_agent_scope import MEMORY_BLOCK_PREFIX, load_memory


def test_search_matter_returns_empty_when_no_matter_id():
    backend = FileMemoryBackend()
    hits = backend.search_matter("tenant-a", None, "limitation period")
    assert hits == []


def test_search_matter_excludes_current_session():
    backend = FileMemoryBackend()
    now = datetime.now(timezone.utc)
    rows = [
        {
            "thread_id": "session-current",
            "role": "user",
            "content": "limitation period for contract breach",
            "agent": None,
            "task_type": None,
            "created_at": now,
        },
        {
            "thread_id": "session-other",
            "role": "user",
            "content": "limitation period for tort claims",
            "agent": None,
            "task_type": None,
            "created_at": now - timedelta(days=1),
        },
    ]

    with patch.dict("os.environ", {"DATABASE_URL": "postgresql://x"}):
        with patch(
            "deep_research_from_scratch.memory_backend.fetch_matter_turns",
            return_value=rows,
        ):
            hits = backend.search_matter(
                "tenant-a",
                "matter-1",
                "limitation period",
                exclude_session_id="session-current",
                max_results=5,
            )
    assert hits
    assert all("session-other" in hit.text for hit in hits)
    assert all("session-current" not in hit.text for hit in hits)


def test_search_matter_returns_recency_weighted_results():
    backend = FileMemoryBackend()
    now = datetime.now(timezone.utc)
    rows = [
        {
            "thread_id": "session-old",
            "role": "user",
            "content": "old discussion about limitation period",
            "agent": None,
            "task_type": None,
            "created_at": now - timedelta(days=30),
        },
        {
            "thread_id": "session-new",
            "role": "user",
            "content": "recent discussion about limitation period",
            "agent": None,
            "task_type": None,
            "created_at": now - timedelta(hours=2),
        },
    ]

    with patch.dict("os.environ", {"DATABASE_URL": "postgresql://x"}):
        with patch(
            "deep_research_from_scratch.memory_backend.fetch_matter_turns",
            return_value=rows,
        ):
            hits = backend.search_matter(
                "tenant-a",
                "matter-1",
                "limitation period",
                max_results=2,
            )
    assert len(hits) == 2
    assert hits[0].score >= hits[1].score
    assert "session-new" in hits[0].text


def test_format_matter_history_omits_empty_header():
    assert format_matter_history_for_prompt([]) == ""
    section = format_matter_history_for_prompt(
        [MemoryHit(text="On 2026-06-14 discussed limitation", source="s1")]
    )
    assert "=== PRIOR SESSIONS ON THIS MATTER ===" in section


def test_load_memory_includes_matter_history_section(configure_test_memory_dir):
    now = datetime.now(timezone.utc)
    rows = [
        {
            "thread_id": "prior-session",
            "role": "user",
            "content": "We discussed limitation period last month",
            "agent": None,
            "task_type": None,
            "created_at": now - timedelta(days=10),
        }
    ]

    with patch.dict("os.environ", {"DATABASE_URL": "postgresql://x"}):
        with patch(
            "deep_research_from_scratch.memory_backend.fetch_matter_turns",
            return_value=rows,
        ):
            with patch(
                "deep_research_from_scratch.research_agent_scope.fetch_semantic_facts_sync",
                return_value=[],
            ):
                state = {"messages": [HumanMessage(content="What is the limitation period?")]}
                update = load_memory(
                        state,
                        config={
                            "configurable": {
                                "thread_id": "session-1",
                                "tenant_id": "tenant-a",
                                "matter_id": "matter-xyz",
                            }
                        },
                    )

    memory_msg = next(m for m in update["messages"] if isinstance(m, SystemMessage))
    assert "=== PRIOR SESSIONS ON THIS MATTER ===" in memory_msg.content
    assert "limitation period" in memory_msg.content.lower()


def test_load_memory_omits_matter_section_when_empty(configure_test_memory_dir):
    with patch.dict("os.environ", {"DATABASE_URL": "postgresql://x"}):
        with patch(
            "deep_research_from_scratch.research_agent_scope.fetch_semantic_facts_sync",
            return_value=[],
        ):
            state = {"messages": [HumanMessage(content="Hello")]}
            update = load_memory(
                state,
                config={
                    "configurable": {
                        "thread_id": "session-1",
                        "tenant_id": "tenant-a",
                        "matter_id": None,
                    }
                },
            )
    memory_msg = next(m for m in update["messages"] if isinstance(m, SystemMessage))
    assert "=== PRIOR SESSIONS ON THIS MATTER ===" not in memory_msg.content


def test_build_session_context_no_empty_matter_header(configure_test_memory_dir, monkeypatch):
    session_id = "ctx-session"
    monkeypatch.setenv("DATABASE_URL", "")
    ctx = build_session_context(session_id)
    assert "=== PRIOR SESSIONS ON THIS MATTER ===" not in ctx
