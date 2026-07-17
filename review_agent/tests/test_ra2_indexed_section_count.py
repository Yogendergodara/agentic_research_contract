"""RA-2: auto-serial section count for contract_document_id reviews (no contract_text)."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from document_core.schemas.chunk import ChunkRole, DocumentKind, IndexedChunk

from review_agent.config import ReviewSettings
from review_agent.graph import review_graph
from review_agent.services.runtime_review_adjustment import (
    apply_runtime_review_adjustments,
    estimate_reviewable_section_count_from_index,
)


def _section(section_id: str, text: str) -> IndexedChunk:
    doc_id = uuid4()
    return IndexedChunk(
        chunk_id=f"c-{section_id}",
        document_id=doc_id,
        tenant_id="demo",
        kind=DocumentKind.CONTRACT,
        chunk_role=ChunkRole.PARENT,
        section_id=section_id,
        section_path=section_id,
        title=f"Section {section_id}",
        text=text,
    )


@pytest.mark.asyncio
async def test_estimate_reviewable_section_count_from_index_counts_reviewable_only():
    sections = [
        _section("1", "A" * 50),
        _section("2", "short"),
        _section("3", "B" * 60),
    ]

    class _Client:
        async def list_sections(self, _request):
            return sections

    count = await estimate_reviewable_section_count_from_index(
        _Client(),  # type: ignore[arg-type]
        tenant_id="demo",
        contract_document_id=str(sections[0].document_id),
        min_section_chars=40,
    )
    assert count == 2


@pytest.mark.asyncio
async def test_estimate_reviewable_section_count_from_index_fail_open():
    class _Client:
        async def list_sections(self, _request):
            raise RuntimeError("mcp down")

    count = await estimate_reviewable_section_count_from_index(
        _Client(),  # type: ignore[arg-type]
        tenant_id="demo",
        contract_document_id=str(uuid4()),
    )
    assert count is None


@pytest.mark.asyncio
async def test_run_review_uses_indexed_count_for_document_id_only(monkeypatch):
    doc_id = "00000000-0000-4000-8000-000000000001"
    captured: dict[str, object] = {}

    async def _indexed_count(client, *, tenant_id, contract_document_id, min_section_chars=None):
        captured["tenant_id"] = tenant_id
        captured["contract_document_id"] = contract_document_id
        return 21

    def _apply(settings, *, reviewable_sections):
        captured["reviewable_sections"] = reviewable_sections
        return settings, []

    class _FakeGraph:
        async def ainvoke(self, initial, config=None):
            return dict(initial)

    monkeypatch.setattr(
        review_graph,
        "estimate_reviewable_section_count_from_index",
        _indexed_count,
    )
    monkeypatch.setattr(review_graph, "apply_runtime_review_adjustments", _apply)
    monkeypatch.setattr(review_graph, "build_review_graph", lambda *a, **k: _FakeGraph())
    monkeypatch.setattr(review_graph, "run_review_preflight", AsyncMock())
    monkeypatch.setattr(
        review_graph,
        "validate_review_inputs",
        lambda **kwargs: (doc_id, ["policy-1"], []),
    )

    await review_graph.run_review(
        client=MagicMock(),
        tenant_id="ABC_Tech",
        contract_document_id=doc_id,
        policy_document_ids=["policy-1"],
        policy_scope="request",
    )
    assert captured["contract_document_id"] == doc_id
    assert captured["reviewable_sections"] == 21


@pytest.mark.asyncio
async def test_run_review_skips_indexed_count_when_contract_text_present(monkeypatch):
    indexed_called = False

    async def _indexed_count(*_args, **_kwargs):
        nonlocal indexed_called
        indexed_called = True
        return 99

    class _FakeGraph:
        async def ainvoke(self, initial, config=None):
            return dict(initial)

    monkeypatch.setattr(
        review_graph,
        "estimate_reviewable_section_count_from_index",
        _indexed_count,
    )
    monkeypatch.setattr(review_graph, "build_review_graph", lambda *a, **k: _FakeGraph())
    monkeypatch.setattr(review_graph, "run_review_preflight", AsyncMock())
    monkeypatch.setattr(
        review_graph,
        "validate_review_inputs",
        lambda **kwargs: ("doc-id", [], []),
    )

    await review_graph.run_review(
        client=MagicMock(),
        tenant_id="demo",
        contract_text="1. Payment\nVendor shall pay within thirty days of invoice receipt.\n",
        contract_document_id="00000000-0000-4000-8000-000000000002",
    )
    assert indexed_called is False


def test_indexed_count_triggers_auto_serial_at_threshold():
    settings = ReviewSettings(
        review_pipeline_mode="parallel_hybrid",
        section_compare_concurrency=2,
        runtime_auto_serial_section_threshold=12,
    )
    adjusted, warnings = apply_runtime_review_adjustments(settings, reviewable_sections=15)
    assert adjusted.review_pipeline_mode == "serial"
    assert adjusted.section_compare_concurrency == 1
    assert any("runtime:auto_serial" in w for w in warnings)
