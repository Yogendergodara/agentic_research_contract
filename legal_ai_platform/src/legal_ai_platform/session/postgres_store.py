"""Postgres-backed session persistence (normal relational tables, not pgvector)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Engine

from legal_ai_platform.db.session import get_engine
from legal_ai_platform.session.models import MatterSnapshot, SessionState, Turn
from legal_ai_platform.session.tenant_rls import set_tenant_local


class SessionPostgresStore:
    """Session header + append-only turns in platform_sessions / platform_session_turns."""

    def __init__(self, database_url: str, *, load_limit: int = 500) -> None:
        self._engine: Engine = get_engine(database_url)
        self._load_limit = max(1, load_limit)

    def load(self, tenant_id: str, thread_id: str) -> SessionState | None:
        tid = tenant_id or "default"
        with self._engine.connect() as conn:
            set_tenant_local(conn, tid)
            row = conn.execute(
                text(
                    """
                    SELECT summary, matter, matter_id
                    FROM platform_sessions
                    WHERE tenant_id = :tenant_id AND thread_id = :thread_id
                    """
                ),
                {"tenant_id": tid, "thread_id": thread_id},
            ).mappings().first()
            if row is None:
                return None

            # Most-recent load_limit turns (not the oldest) — a long-running
            # session should keep recent context, not stale history. Fetched
            # newest-first then reversed below to restore chronological order.
            turn_rows = conn.execute(
                text(
                    """
                    SELECT role, content, agent, task_type, matter_id, created_at
                    FROM platform_session_turns
                    WHERE tenant_id = :tenant_id AND thread_id = :thread_id
                    ORDER BY created_at DESC, id DESC
                    LIMIT :limit
                    """
                ),
                {
                    "tenant_id": tid,
                    "thread_id": thread_id,
                    "limit": self._load_limit,
                },
            ).mappings().all()

        matter_data = row["matter"] or {}
        if isinstance(matter_data, str):
            matter_data = json.loads(matter_data)
        matter = MatterSnapshot.model_validate(matter_data)
        if row.get("matter_id") and not matter.matter_id:
            matter.matter_id = row["matter_id"]

        turns = [
            Turn(
                role=tr["role"],
                content=tr["content"],
                agent=tr["agent"],
                task_type=tr["task_type"],
                matter_id=tr.get("matter_id"),
                timestamp=_as_utc(tr["created_at"]),
            )
            for tr in reversed(turn_rows)
        ]
        state = SessionState(
            thread_id=thread_id,
            tenant_id=tid,
            summary=row["summary"] or "",
            turns=turns,
            matter=matter,
        )
        # Every loaded turn is already durable; save() appends only what
        # gets added to `turns` past this point (see save() below).
        state._persisted_turn_count = len(turns)
        return state

    def exists(self, tenant_id: str, thread_id: str) -> bool:
        tid = tenant_id or "default"
        with self._engine.connect() as conn:
            set_tenant_local(conn, tid)
            count = conn.execute(
                text(
                    """
                    SELECT 1 FROM platform_sessions
                    WHERE tenant_id = :tenant_id AND thread_id = :thread_id
                    """
                ),
                {"tenant_id": tid, "thread_id": thread_id},
            ).scalar()
        return count is not None

    def save(self, state: SessionState) -> None:
        matter_json = json.dumps(state.matter.model_dump(mode="json"))
        matter_id = state.matter.matter_id
        tid = state.tenant_id or "default"
        with self._engine.begin() as conn:
            set_tenant_local(conn, tid)
            conn.execute(
                text(
                    """
                    INSERT INTO platform_sessions
                        (tenant_id, thread_id, summary, matter, matter_id, updated_at)
                    VALUES
                        (:tenant_id, :thread_id, :summary, CAST(:matter AS jsonb),
                         :matter_id, now())
                    ON CONFLICT (tenant_id, thread_id) DO UPDATE SET
                        summary = EXCLUDED.summary,
                        matter = EXCLUDED.matter,
                        matter_id = EXCLUDED.matter_id,
                        updated_at = now()
                    """
                ),
                {
                    "tenant_id": tid,
                    "thread_id": state.thread_id,
                    "summary": state.summary or "",
                    "matter": matter_json,
                    "matter_id": matter_id,
                },
            )
            # Insert only turns appended since load() (tracked on the state
            # object, not re-derived from a row count — that count drifts
            # once a session's turn history exceeds the store's load_limit,
            # which previously caused new turns to be silently dropped).
            new_turns = state.turns[state._persisted_turn_count :]
            for turn in new_turns:
                conn.execute(
                    text(
                        """
                        INSERT INTO platform_session_turns
                            (tenant_id, thread_id, role, content, agent, task_type,
                             matter_id, created_at)
                        VALUES
                            (:tenant_id, :thread_id, :role, :content, :agent, :task_type,
                             :matter_id, :created_at)
                        """
                    ),
                    {
                        "tenant_id": tid,
                        "thread_id": state.thread_id,
                        "role": turn.role,
                        "content": turn.content,
                        "agent": turn.agent,
                        "task_type": turn.task_type,
                        "matter_id": turn.matter_id or matter_id,
                        "created_at": turn.timestamp,
                    },
                )
        state._persisted_turn_count = len(state.turns)

    def list_matter_turns(
        self,
        tenant_id: str,
        matter_id: str,
        *,
        exclude_thread_id: str | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        """Return turns from all sessions on a matter (RLS-scoped)."""
        tid = tenant_id or "default"
        with self._engine.connect() as conn:
            set_tenant_local(conn, tid)
            rows = conn.execute(
                text(
                    """
                    SELECT thread_id, role, content, agent, task_type, created_at
                    FROM platform_session_turns
                    WHERE matter_id = :matter_id
                      AND (:exclude_thread_id IS NULL OR thread_id != :exclude_thread_id)
                    ORDER BY created_at DESC
                    LIMIT :limit
                    """
                ),
                {
                    "matter_id": matter_id,
                    "exclude_thread_id": exclude_thread_id,
                    "limit": limit,
                },
            ).mappings().all()
        return [dict(row) for row in rows]

    def delete(self, tenant_id: str, thread_id: str) -> bool:
        tid = tenant_id or "default"
        existed = self.exists(tid, thread_id)
        with self._engine.begin() as conn:
            set_tenant_local(conn, tid)
            conn.execute(
                text(
                    """
                    DELETE FROM platform_session_turns
                    WHERE tenant_id = :tenant_id AND thread_id = :thread_id
                    """
                ),
                {"tenant_id": tid, "thread_id": thread_id},
            )
            conn.execute(
                text(
                    """
                    DELETE FROM platform_sessions
                    WHERE tenant_id = :tenant_id AND thread_id = :thread_id
                    """
                ),
                {"tenant_id": tid, "thread_id": thread_id},
            )
        return existed


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
