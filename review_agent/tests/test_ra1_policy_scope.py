"""RA-1: run_review must honor policy_scope=request (not leave settings indexed)."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from review_agent.graph import review_graph


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("policy_scope", "expected"),
    [
        ("indexed", "indexed"),
        ("session", "request"),
        ("request", "request"),
    ],
)
async def test_run_review_normalizes_policy_scope(
    monkeypatch,
    policy_scope: str,
    expected: str,
) -> None:
    captured: dict[str, object] = {}

    def _validate(**kwargs):
        captured.update(kwargs)
        return ("doc-id", ["policy-1"], [])

    class _FakeGraph:
        async def ainvoke(self, initial, config=None):
            return dict(initial)

    monkeypatch.setattr(review_graph, "build_review_graph", lambda *a, **k: _FakeGraph())
    monkeypatch.setattr(review_graph, "run_review_preflight", AsyncMock())
    monkeypatch.setattr(review_graph, "validate_review_inputs", _validate)

    await review_graph.run_review(
        client=MagicMock(),
        tenant_id="t1",
        contract_document_id="00000000-0000-4000-8000-000000000001",
        policy_document_ids=["policy-1"],
        policy_scope=policy_scope,
    )
    assert captured["policy_scope"] == expected
