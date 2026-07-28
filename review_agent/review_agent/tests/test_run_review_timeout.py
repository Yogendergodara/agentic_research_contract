"""Phase 2 — run_review asyncio timeout."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

import review_agent.graph.review_graph as review_graph


@pytest.mark.asyncio
async def test_run_review_returns_timeout_state(monkeypatch):
    monkeypatch.setattr(review_graph, "run_review_preflight", AsyncMock(return_value=[]))
    monkeypatch.setattr(review_graph, "validate_review_inputs", lambda **_: (None, [], []))
    monkeypatch.setattr(review_graph, "apply_runtime_review_adjustments", lambda s, **_: (s, []))
    monkeypatch.setattr(review_graph, "set_runtime_review_override", lambda _: None)
    monkeypatch.setattr(review_graph, "estimate_reviewable_section_count", lambda _: 1)
    monkeypatch.setattr(review_graph, "resolve_pipeline_wiring", lambda *_: "serial")
    monkeypatch.setattr(review_graph, "build_review_graph", lambda *_, **__: MagicMock())
    monkeypatch.setattr(review_graph, "get_settings", review_graph.get_settings)
    monkeypatch.setattr(
        review_graph,
        "resolve_review_timeout_seconds",
        lambda **_: 0.05,
    )

    async def _slow_invoke(_initial, config=None):
        await asyncio.sleep(1.0)
        return {"compliance_stats": {}}

    graph = MagicMock()
    graph.ainvoke = _slow_invoke
    monkeypatch.setattr(review_graph, "build_review_graph", lambda *_, **__: graph)

    client = MagicMock()
    result = await review_graph.run_review(
        client=client,
        tenant_id="demo",
        contract_text="Vendor shall indemnify.",
        timeout_seconds=0.05,
    )

    stats = result.get("compliance_stats") or {}
    assert stats.get("review_timeout") is True
    assert stats.get("review_timeout_seconds") == 0.05
    assert result.get("report") is None
    assert any("review_timeout" in w for w in (result.get("warnings") or []))
    assert result.get("incomplete") is True
    assert result.get("response_usable") is False
    assert result.get("error_code") == "REVIEW_TIMEOUT"
    reasons = result.get("incomplete_reasons") or []
    assert reasons and "review_timeout" in reasons[0]
