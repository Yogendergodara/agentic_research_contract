"""Tests for entity resolution knowledge base and resolver."""

from __future__ import annotations

import pytest

from deep_research_from_scratch.entity_resolution.knowledge_base import get_knowledge_base
import asyncio
from types import SimpleNamespace

from deep_research_from_scratch.entity_resolution.resolver import (
    _verify_via_retrieval,
    resolve_entity_sync,
)
from deep_research_from_scratch.validation.models import ResolvedEntity


def test_kb_ram_rahim():
    kb = get_knowledge_base()
    entity, confidence = kb.lookup("Ram Rahim case")
    assert entity is not None
    assert "Gurmeet" in entity.canonical_name
    assert confidence >= 80


def test_kb_nirbhaya():
    kb = get_knowledge_base()
    entity, confidence = kb.lookup("Nirbhaya")
    assert entity is not None
    assert "Mukesh" in entity.canonical_name


def test_kb_natwarlal():
    kb = get_knowledge_base()
    entity, _ = kb.lookup("Natwarlal")
    assert entity is not None
    assert "Mithilesh" in entity.canonical_name or "Natwarlal" in entity.canonical_name


def test_kb_pune_porsche_temporal_hint():
    kb = get_knowledge_base()
    entity, _ = kb.lookup("Pune Porsche case")
    assert entity is not None
    assert entity.temporal_hint == "2024-05"


def test_resolve_entity_sync_kb_match():
    resolved = resolve_entity_sync("Tell me about Ram Rahim case", skip_verification=True)
    assert resolved is not None
    assert isinstance(resolved, ResolvedEntity)
    assert "Gurmeet" in resolved.entity
    assert resolved.confidence >= 80


class _FakeRetrievalClient:
    async def search(self, query: str, **kwargs):
        return [
            SimpleNamespace(
                title="Gurmeet Ram Rahim Singh v State of Haryana",
                content="Supreme Court judgment on the Ram Rahim case",
            )
        ]


def test_verify_via_retrieval_accepts_retrieval_result_models():
    resolved = ResolvedEntity(
        entity="Gurmeet Ram Rahim Singh",
        aliases=["Ram Rahim"],
        entity_type="person",
        confidence=80.0,
        expanded_search_terms=["Ram Rahim case"],
        resolution_method="knowledge_base",
    )
    verified = asyncio.run(_verify_via_retrieval(resolved, _FakeRetrievalClient()))
    assert verified.verified is True
    assert verified.confidence >= 80.0
