"""Semantic facts store — keyed lookup of verified tenant/matter facts."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Engine

from legal_ai_platform.db.session import get_engine
from legal_ai_platform.session.tenant_rls import set_tenant_local

logger = logging.getLogger(__name__)

_CONFIDENCE_ORDER = {"high": 0, "medium": 1, "low": 2}


@dataclass
class SemanticFact:
    id: str
    entity_type: str
    entity_id: str
    fact: str
    confidence: str
    verified_at: datetime
    matter_id: str | None = None


@dataclass
class ExtractedFact:
    entity_type: str
    entity_id: str
    fact: str
    confidence: str = "medium"


class SemanticFactsStore:
    """Postgres-backed semantic facts with supersede chain and RLS."""

    def __init__(self, database_url: str) -> None:
        self._engine: Engine = get_engine(database_url)

    def get_semantic_facts(
        self,
        tenant_id: str,
        matter_id: str | None,
        current_query: str,
        *,
        max_facts: int = 10,
    ) -> list[SemanticFact]:
        """Keyed lookup — not vector search. Returns active, non-expired facts."""
        tid = tenant_id or "default"
        query_text = (current_query or "").strip().lower()
        with self._engine.connect() as conn:
            set_tenant_local(conn, tid)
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

        facts: list[SemanticFact] = []
        for row in rows:
            fact_text = row["fact"] or ""
            entity_id = row["entity_id"] or ""
            if not matter_id:
                if not query_text:
                    continue
                if entity_id.lower() not in query_text and fact_text.lower() not in query_text:
                    continue
            facts.append(
                SemanticFact(
                    id=str(row["id"]),
                    matter_id=row["matter_id"],
                    entity_type=row["entity_type"],
                    entity_id=entity_id,
                    fact=fact_text,
                    confidence=row["confidence"] or "medium",
                    verified_at=_as_utc(row["verified_at"]),
                )
            )
            if len(facts) >= max_facts:
                break

        if len(facts) >= max_facts and matter_id:
            logger.warning(
                "semantic_facts cap reached matter_id=%s fact_count=%d max=%d",
                matter_id,
                len(facts),
                max_facts,
            )
        if facts:
            logger.info(
                "semantic_facts_injected matter_id=%s fact_count=%d",
                matter_id,
                len(facts),
            )
        return facts

    def find_existing_fact(
        self,
        conn: Any,
        tenant_id: str,
        entity_type: str,
        entity_id: str,
    ) -> SemanticFact | None:
        row = conn.execute(
            text(
                """
                SELECT id, matter_id, entity_type, entity_id, fact, confidence, verified_at
                FROM semantic_facts
                WHERE entity_type = :entity_type
                  AND entity_id = :entity_id
                  AND superseded_by IS NULL
                  AND (expires_at IS NULL OR expires_at > now())
                ORDER BY verified_at DESC
                LIMIT 1
                """
            ),
            {"entity_type": entity_type, "entity_id": entity_id},
        ).mappings().first()
        if row is None:
            return None
        return SemanticFact(
            id=str(row["id"]),
            matter_id=row["matter_id"],
            entity_type=row["entity_type"],
            entity_id=row["entity_id"],
            fact=row["fact"],
            confidence=row["confidence"] or "medium",
            verified_at=_as_utc(row["verified_at"]),
        )

    def store_extracted_facts(
        self,
        tenant_id: str,
        matter_id: str | None,
        session_id: str,
        facts: list[ExtractedFact],
    ) -> int:
        """Persist extracted facts; supersede contradictory entries."""
        if not facts:
            return 0
        tid = tenant_id or "default"
        stored = 0
        with self._engine.begin() as conn:
            set_tenant_local(conn, tid)
            for item in facts:
                existing = self.find_existing_fact(conn, tid, item.entity_type, item.entity_id)
                if existing and existing.fact.strip() == item.fact.strip():
                    continue
                if existing and is_contradictory(existing.fact, item.fact):
                    new_id = self._insert_fact(
                        conn,
                        tenant_id=tid,
                        matter_id=matter_id,
                        entity_type=item.entity_type,
                        entity_id=item.entity_id,
                        fact=item.fact,
                        confidence=item.confidence,
                        session_id=session_id,
                    )
                    conn.execute(
                        text(
                            "UPDATE semantic_facts SET superseded_by = :new_id WHERE id = :old_id"
                        ),
                        {"new_id": new_id, "old_id": existing.id},
                    )
                    logger.info(
                        "fact_superseded entity_id=%s old_fact_preview=%s new_fact_preview=%s",
                        item.entity_id,
                        existing.fact[:100],
                        item.fact[:100],
                    )
                    stored += 1
                    continue
                self._insert_fact(
                    conn,
                    tenant_id=tid,
                    matter_id=matter_id,
                    entity_type=item.entity_type,
                    entity_id=item.entity_id,
                    fact=item.fact,
                    confidence=item.confidence,
                    session_id=session_id,
                )
                logger.info(
                    "fact_extracted entity_type=%s entity_id=%s confidence=%s",
                    item.entity_type,
                    item.entity_id,
                    item.confidence,
                )
                stored += 1
        return stored

    def _insert_fact(
        self,
        conn: Any,
        *,
        tenant_id: str,
        matter_id: str | None,
        entity_type: str,
        entity_id: str,
        fact: str,
        confidence: str,
        session_id: str,
    ) -> str:
        row = conn.execute(
            text(
                """
                INSERT INTO semantic_facts
                    (tenant_id, matter_id, entity_type, entity_id, fact, source,
                     source_session_id, confidence)
                VALUES
                    (:tenant_id, :matter_id, :entity_type, :entity_id, :fact,
                     'extracted_from_session', :session_id, :confidence)
                RETURNING id
                """
            ),
            {
                "tenant_id": tenant_id,
                "matter_id": matter_id,
                "entity_type": entity_type,
                "entity_id": entity_id,
                "fact": fact,
                "session_id": session_id,
                "confidence": confidence or "medium",
            },
        ).scalar_one()
        return str(row)


def is_contradictory(existing_fact: str, new_fact: str) -> bool:
    """Simple heuristic: same entity, different normalized text → contradictory."""
    old = (existing_fact or "").strip().lower()
    new = (new_fact or "").strip().lower()
    if not old or not new:
        return False
    if old == new:
        return False
    return True


def format_semantic_facts_section(facts: list[SemanticFact]) -> str:
    """Render semantic facts for prompt injection."""
    if not facts:
        return ""
    lines = ["=== KNOWN FACTS ABOUT THIS MATTER ==="]
    for item in facts:
        verified = item.verified_at.strftime("%Y-%m-%d")
        lines.append(
            f"- {item.fact} (confidence: {item.confidence}, verified {verified})"
        )
    lines.append(
        "These are stored facts, not verified against the current conversation. "
        "If the user's current message contradicts a known fact, trust the current "
        "message and flag the discrepancy in your response rather than silently "
        "overriding either source."
    )
    return "\n".join(lines)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
