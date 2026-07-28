"""Tests for obligation routing candidate merge at index_policies (Phase 4 G1)."""

from __future__ import annotations

from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from document_core.schemas.chunk import ChunkRole, DocumentKind, IndexedChunk, ListSectionsRequest

from review_agent.config import ReviewSettings
from review_agent.graph.nodes import index_policies_node


def _policy_section(*, tenant_id: str, document_id, title: str) -> IndexedChunk:
    return IndexedChunk(
        chunk_id="c1",
        document_id=document_id,
        tenant_id=tenant_id,
        kind=DocumentKind.POLICY,
        chunk_role=ChunkRole.PARENT,
        section_id="s1",
        section_path="s1",
        title=title,
        text="Policy text",
        metadata={"document_title": title},
    )


def _mock_client(*, tenant_id: str, policies: dict[str, str]) -> AsyncMock:
    client = AsyncMock()

    async def list_sections(request: ListSectionsRequest) -> list[IndexedChunk]:
        doc_id = str(request.document_id)
        title = policies.get(doc_id)
        if title is None:
            return []
        return [_policy_section(tenant_id=tenant_id, document_id=request.document_id, title=title)]

    client.list_sections = list_sections
    return client


@pytest.mark.asyncio
async def test_default_order_merges_candidates_at_index(monkeypatch):
    settings = ReviewSettings(obligation_routing_enabled=True, obligation_routing_tenant_allowlist="")
    monkeypatch.setattr("review_agent.graph.nodes.get_settings", lambda: settings)

    tenant_id = "demo"
    p1 = str(uuid4())
    p2 = str(uuid4())
    client = _mock_client(tenant_id=tenant_id, policies={p1: "Policy 1", p2: "Policy 2"})
    state = {
        "tenant_id": tenant_id,
        "discovered_policies": [{"document_id": p1, "title": "Policy 1"}],
        "discovered_policy_document_ids": [p1],
        "obligation_routing_candidate_doc_ids": [p2],
        "indexed_policies": [],
    }

    result = await index_policies_node(state, client)

    assert len(result["indexed_policies"]) == 2
    indexed_ids = {entry["document_id"] for entry in result["indexed_policies"]}
    assert indexed_ids == {p1, p2}
    assert result["discovered_policy_document_ids"] == [p1, p2]
    assert result["policy_document_ids"] == [p1, p2]
    assert result["compliance_stats"]["routing_candidates_merged_at_index"] == 1


@pytest.mark.asyncio
async def test_legacy_order_dedupes_already_indexed(monkeypatch):
    settings = ReviewSettings(obligation_routing_enabled=True, obligation_routing_tenant_allowlist="")
    monkeypatch.setattr("review_agent.graph.nodes.get_settings", lambda: settings)

    tenant_id = "demo"
    p1 = str(uuid4())
    p2 = str(uuid4())
    client = _mock_client(tenant_id=tenant_id, policies={p1: "Policy 1", p2: "Policy 2"})
    state = {
        "tenant_id": tenant_id,
        "discovered_policies": [
            {"document_id": p1, "title": "Policy 1"},
            {"document_id": p2, "title": "Policy 2"},
        ],
        "discovered_policy_document_ids": [p1, p2],
        "obligation_routing_candidate_doc_ids": [p2],
        "indexed_policies": [],
    }

    result = await index_policies_node(state, client)

    assert len(result["indexed_policies"]) == 2
    assert result["compliance_stats"]["routing_candidates_merged_at_index"] == 0


@pytest.mark.asyncio
async def test_routing_inactive_skips_candidates(monkeypatch):
    settings = ReviewSettings(obligation_routing_enabled=False)
    monkeypatch.setattr("review_agent.graph.nodes.get_settings", lambda: settings)

    tenant_id = "demo"
    p1 = str(uuid4())
    p2 = str(uuid4())
    client = _mock_client(tenant_id=tenant_id, policies={p1: "Policy 1", p2: "Policy 2"})
    state = {
        "tenant_id": tenant_id,
        "discovered_policies": [{"document_id": p1, "title": "Policy 1"}],
        "discovered_policy_document_ids": [p1],
        "obligation_routing_candidate_doc_ids": [p2],
        "indexed_policies": [],
    }

    result = await index_policies_node(state, client)

    assert len(result["indexed_policies"]) == 1
    assert result["indexed_policies"][0]["document_id"] == p1
    assert "discovered_policy_document_ids" not in result
    assert "routing_candidates_merged_at_index" not in str(result)
