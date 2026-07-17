"""Sync Postgres readers for matter-scoped episodic memory and semantic facts.

Used by the research agent's sync ``load_memory`` node. Platform writes via
``SessionPostgresStore`` and ``SemanticFactsStore``.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

logger = logging.getLogger(__name__)

_ENGINE: Engine | None = None


def _get_engine() -> Engine | None:
    global _ENGINE  # noqa: PLW0603
    if _ENGINE is not None:
        return _ENGINE
    url = (os.environ.get("DATABASE_URL") or "").strip()
    if not url or url.startswith("sqlite"):
        return None
    _ENGINE = create_engine(url, future=True)
    return _ENGINE


def _set_tenant(conn: Any, tenant_id: str) -> None:
    tid = (tenant_id or "default").strip() or "default"
    conn.execute(text("SELECT set_config('app.tenant_id', :tid, true)"), {"tid": tid})


def _postgres_read(operation: str, fn: Any) -> list[dict[str, Any]]:
    """Run a Postgres read; return [] when the DB is unavailable or misconfigured."""
    try:
        return fn()
    except SQLAlchemyError as exc:
        logger.warning("postgres memory %s failed (continuing without DB memory): %s", operation, exc)
        return []


def fetch_matter_turns(
    tenant_id: str,
    matter_id: str,
    *,
    exclude_session_id: str | None = None,
    limit: int = 200,
) -> list[dict[str, Any]]:
    """Load turns from other sessions on the same matter (RLS-scoped)."""
    engine = _get_engine()
    if engine is None:
        return []

    def _read() -> list[dict[str, Any]]:
        tid = tenant_id or "default"
        with engine.connect() as conn:
            _set_tenant(conn, tid)
            rows = conn.execute(
                text(
                    """
                    SELECT thread_id, role, content, agent, task_type, created_at
                    FROM platform_session_turns
                    WHERE matter_id = :matter_id
                      AND (:exclude_session_id IS NULL OR thread_id != :exclude_session_id)
                    ORDER BY created_at DESC
                    LIMIT :limit
                    """
                ),
                {
                    "matter_id": matter_id,
                    "exclude_session_id": exclude_session_id,
                    "limit": limit,
                },
            ).mappings().all()
        return [dict(row) for row in rows]

    return _postgres_read("fetch_matter_turns", _read)


def fetch_semantic_facts_sync(
    tenant_id: str,
    matter_id: str | None,
    current_query: str,
    *,
    max_facts: int = 10,
) -> list[dict[str, Any]]:
    """Sync semantic facts lookup for load_memory injection."""
    engine = _get_engine()
    if engine is None:
        return []

    def _read() -> list[dict[str, Any]]:
        tid = tenant_id or "default"
        query_text = (current_query or "").strip().lower()
        with engine.connect() as conn:
            _set_tenant(conn, tid)
            if matter_id:
                rows = conn.execute(
                    text(
                        """
                        SELECT id, matter_id, entity_type, entity_id, fact, confidence, verified_at
                        FROM semantic_facts
                        WHERE superseded_by IS NULL
                          AND (expires_at IS NULL OR expires_at > now())
                          AND matter_id = :matter_id
                        ORDER BY
                            CASE confidence
                                WHEN 'high' THEN 0
                                WHEN 'medium' THEN 1
                                ELSE 2
                            END,
                            verified_at DESC
                        LIMIT :fetch_limit
                        """
                    ),
                    {"matter_id": matter_id, "fetch_limit": max_facts},
                ).mappings().all()
            else:
                rows = conn.execute(
                    text(
                        """
                        SELECT id, matter_id, entity_type, entity_id, fact, confidence, verified_at
                        FROM semantic_facts
                        WHERE superseded_by IS NULL
                          AND (expires_at IS NULL OR expires_at > now())
                        ORDER BY verified_at DESC
                        LIMIT :fetch_limit
                        """
                    ),
                    {"fetch_limit": max(max_facts * 5, max_facts)},
                ).mappings().all()

        facts: list[dict[str, Any]] = []
        for row in rows:
            fact_text = row["fact"] or ""
            entity_id = row["entity_id"] or ""
            if not matter_id:
                if not query_text:
                    continue
                if entity_id.lower() not in query_text and fact_text.lower() not in query_text:
                    continue
            facts.append(
                {
                    "id": str(row["id"]),
                    "matter_id": row["matter_id"],
                    "entity_type": row["entity_type"],
                    "entity_id": entity_id,
                    "fact": fact_text,
                    "confidence": row["confidence"] or "medium",
                    "verified_at": row["verified_at"],
                }
            )
            if len(facts) >= max_facts:
                break
        if facts:
            logger.info(
                "semantic_facts_injected matter_id=%s fact_count=%d",
                matter_id,
                len(facts),
            )
        return facts

    return _postgres_read("fetch_semantic_facts_sync", _read)


def format_semantic_facts_for_prompt(facts: list[dict[str, Any]]) -> str:
    if not facts:
        return ""
    lines = ["=== KNOWN FACTS ABOUT THIS MATTER ==="]
    for item in facts:
        verified = item.get("verified_at")
        if isinstance(verified, datetime):
            verified_str = verified.strftime("%Y-%m-%d")
        else:
            verified_str = str(verified or "")[:10]
        lines.append(
            f"- {item['fact']} (confidence: {item.get('confidence', 'medium')}, "
            f"verified {verified_str})"
        )
    lines.append(
        "These are stored facts, not verified against the current conversation. "
        "If the user's current message contradicts a known fact, trust the current "
        "message and flag the discrepancy in your response rather than silently "
        "overriding either source."
    )
    return "\n".join(lines)


def format_matter_history_for_prompt(hits: list[Any]) -> str:
    """Format MemoryHit list as PRIOR SESSIONS section."""
    if not hits:
        return ""
    lines = ["=== PRIOR SESSIONS ON THIS MATTER ==="]
    for hit in hits:
        lines.append(hit.text)
    lines.append(
        "PRIOR SESSIONS ON THIS MATTER are historical context — use them for continuity "
        "(e.g. 'as previously discussed...') but the CURRENT CONVERSATION's most recent "
        "message always takes priority for determining what the user is asking right now."
    )
    return "\n".join(lines)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
