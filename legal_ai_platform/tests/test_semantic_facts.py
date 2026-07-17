"""Tests for semantic facts store and extraction."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest

from legal_ai_platform.session.fact_extraction import extract_and_store_facts, extract_facts_from_session
from legal_ai_platform.session.semantic_facts import (
    ExtractedFact,
    SemanticFactsStore,
    is_contradictory,
)


@pytest.fixture
def facts_store(database_url: str) -> SemanticFactsStore:
    return SemanticFactsStore(database_url)


def test_store_facts_skips_exact_duplicate(facts_store, platform_tables):
    facts_store.store_extracted_facts(
        "tenant-1",
        "matter-1",
        "session-1",
        [ExtractedFact(entity_type="client", entity_id="acme", fact="Client is in Bengaluru", confidence="high")],
    )
    stored = facts_store.store_extracted_facts(
        "tenant-1",
        "matter-1",
        "session-1",
        [ExtractedFact(entity_type="client", entity_id="acme", fact="Client is in Bengaluru", confidence="high")],
    )
    assert stored == 0
    active = facts_store.get_semantic_facts("tenant-1", "matter-1", "")
    assert len(active) == 1


def test_store_facts_supersedes_contradictory_entry(facts_store, platform_tables):
    facts_store.store_extracted_facts(
        "tenant-1",
        "matter-1",
        "session-1",
        [ExtractedFact(entity_type="client", entity_id="acme", fact="Client is in Bengaluru", confidence="high")],
    )
    facts_store.store_extracted_facts(
        "tenant-1",
        "matter-1",
        "session-2",
        [ExtractedFact(entity_type="client", entity_id="acme", fact="Client is in Mumbai", confidence="high")],
    )
    active = facts_store.get_semantic_facts("tenant-1", "matter-1", "")
    assert len(active) == 1
    assert "Mumbai" in active[0].fact


def test_get_semantic_facts_excludes_expired(facts_store, platform_tables, pg_engine):
    from sqlalchemy import text

    from legal_ai_platform.session.tenant_rls import set_tenant_local

    with pg_engine.begin() as conn:
        set_tenant_local(conn, "tenant-1")
        conn.execute(
            text(
                """
                INSERT INTO semantic_facts
                    (tenant_id, matter_id, entity_type, entity_id, fact, source,
                     confidence, expires_at)
                VALUES
                    ('tenant-1', 'matter-1', 'client', 'acme', 'Expired fact',
                     'manual_entry', 'high', now() - interval '1 day')
                """
            )
        )
    active = facts_store.get_semantic_facts("tenant-1", "matter-1", "")
    assert active == []


def test_get_semantic_facts_orders_by_confidence_then_recency(facts_store, platform_tables, pg_engine):
    from sqlalchemy import text

    from legal_ai_platform.session.tenant_rls import set_tenant_local

    with pg_engine.begin() as conn:
        set_tenant_local(conn, "tenant-1")
        conn.execute(
            text(
                """
                INSERT INTO semantic_facts
                    (tenant_id, matter_id, entity_type, entity_id, fact, source, confidence, verified_at)
                VALUES
                    ('tenant-1', 'matter-1', 'client', 'low', 'Low confidence fact', 'manual_entry', 'low', now() - interval '1 hour'),
                    ('tenant-1', 'matter-1', 'client', 'high-old', 'High old fact', 'manual_entry', 'high', now() - interval '2 days'),
                    ('tenant-1', 'matter-1', 'client', 'high-new', 'High new fact', 'manual_entry', 'high', now())
                """
            )
        )
    active = facts_store.get_semantic_facts("tenant-1", "matter-1", "", max_facts=3)
    assert active[0].fact == "High new fact"
    assert active[1].fact == "High old fact"
    assert active[2].fact == "Low confidence fact"


@pytest.mark.asyncio
async def test_extract_facts_only_pulls_explicit_statements():
    client = AsyncMock()
    client.structured_output = AsyncMock(
        return_value={
            "parsed": {
                "facts": [
                    {
                        "entity_type": "client",
                        "entity_id": "acme",
                        "fact": "Client ABC Corp is registered in Bengaluru",
                        "confidence": "high",
                    }
                ]
            }
        }
    )
    conversation = (
        "User: Client ABC Corp is registered in Bengaluru.\n"
        "Assistant: They might also operate in Mumbai (not stated by user)."
    )
    facts = await extract_facts_from_session(client, conversation_text=conversation)
    assert len(facts) == 1
    assert "Bengaluru" in facts[0].fact


@pytest.mark.asyncio
async def test_extraction_failure_does_not_block_response(facts_store, platform_tables):
    client = AsyncMock()
    client.structured_output = AsyncMock(side_effect=RuntimeError("reasoning down"))
    await extract_and_store_facts(
        client,
        facts_store,
        tenant_id="tenant-1",
        matter_id="matter-1",
        session_id="session-1",
        conversation_text="Client ABC Corp is in Bengaluru",
    )
    assert facts_store.get_semantic_facts("tenant-1", "matter-1", "") == []


def test_is_contradictory_detects_different_text():
    assert is_contradictory("Client is in Bengaluru", "Client is in Mumbai")
    assert not is_contradictory("Client is in Bengaluru", "Client is in Bengaluru")
