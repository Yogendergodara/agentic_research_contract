"""Postgres integration tests for matter episodic memory + RLS."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from sqlalchemy import text

from legal_ai_platform.session.models import MatterSnapshot, SessionState, Turn
from legal_ai_platform.session.postgres_store import SessionPostgresStore
from legal_ai_platform.session.tenant_rls import set_tenant_local


@pytest.fixture
def postgres_session_store(database_url: str) -> SessionPostgresStore:
    return SessionPostgresStore(database_url)


def test_list_matter_turns_cross_session(postgres_session_store, platform_tables, database_url):
    store = postgres_session_store
    matter_id = "matter-abc"
    state_a = SessionState(
        thread_id="thread-a",
        tenant_id="tenant-1",
        matter=MatterSnapshot(matter_id=matter_id),
        turns=[
            Turn(role="user", content="First session on matter", matter_id=matter_id),
        ],
    )
    state_b = SessionState(
        thread_id="thread-b",
        tenant_id="tenant-1",
        matter=MatterSnapshot(matter_id=matter_id),
        turns=[
            Turn(role="user", content="Second session on matter", matter_id=matter_id),
        ],
    )
    store.save(state_a)
    store.save(state_b)

    rows = store.list_matter_turns("tenant-1", matter_id, exclude_thread_id="thread-b")
    assert len(rows) == 1
    assert rows[0]["thread_id"] == "thread-a"


def test_rls_blocks_cross_tenant_reads(database_url, platform_tables, pg_engine):
    store = SessionPostgresStore(database_url)
    matter_id = "matter-rls"
    state = SessionState(
        thread_id="thread-rls",
        tenant_id="tenant-a",
        matter=MatterSnapshot(matter_id=matter_id),
        turns=[Turn(role="user", content="secret", matter_id=matter_id)],
    )
    store.save(state)

    with pg_engine.connect() as conn:
        set_tenant_local(conn, "tenant-b")
        count = conn.execute(
            text(
                """
                SELECT COUNT(*) FROM platform_session_turns
                WHERE matter_id = :matter_id
                """
            ),
            {"matter_id": matter_id},
        ).scalar_one()
    assert count == 0

    with pg_engine.connect() as conn:
        set_tenant_local(conn, "tenant-a")
        count = conn.execute(
            text(
                """
                SELECT COUNT(*) FROM platform_session_turns
                WHERE matter_id = :matter_id
                """
            ),
            {"matter_id": matter_id},
        ).scalar_one()
    assert count == 1
