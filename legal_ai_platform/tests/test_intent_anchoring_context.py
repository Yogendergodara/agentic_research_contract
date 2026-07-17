"""Platform-side Track A gates: context manager + query rewriter isolation."""

from __future__ import annotations

import pytest

from legal_ai_platform.context.context_manager import ContextManager
from legal_ai_platform.context.query_rewriter import QueryRewriter


@pytest.mark.asyncio
async def test_self_contained_query_not_follow_up_and_not_rewritten():
    history = [
        {"role": "user", "content": "What is patent illegality under Section 34(2A)?"},
        {"role": "assistant", "content": "Patent illegality is a domestic-award ground..."},
    ]
    query = "Explain Section 185 of the Companies Act on loans to directors"
    summary = ContextManager().process(query, history)
    assert summary.is_follow_up is False
    assert summary.recent_messages == []

    rewriter = QueryRewriter(llm_client=None)
    rewritten = await rewriter.rewrite(query, summary)
    assert rewritten == query
    assert "patent" not in rewritten.lower()


@pytest.mark.asyncio
async def test_landlord_query_not_rewritten_with_prior_topic():
    history = [
        {"role": "user", "content": "What is patent illegality?"},
        {"role": "assistant", "content": "Patent illegality under Arbitration Act..."},
        {"role": "user", "content": "namaste, I need help with a different legal matter"},
        {"role": "assistant", "content": "Understood — what new question?"},
    ]
    query = "My landlord won't return my security deposit."
    summary = ContextManager().process(query, history)
    assert summary.is_follow_up is False

    rewriter = QueryRewriter(llm_client=None)
    rewritten = await rewriter.rewrite(query, summary)
    assert rewritten == query
    assert "patent" not in rewritten.lower()
    assert "regarding:" not in rewritten.lower()
