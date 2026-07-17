"""Background semantic fact extraction via Reasoning MCP."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Protocol

from legal_ai_platform.session.semantic_facts import ExtractedFact, SemanticFactsStore

logger = logging.getLogger(__name__)

_EXTRACTION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "facts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "entity_type": {
                        "type": "string",
                        "enum": ["client", "matter", "party", "lawyer_preference"],
                    },
                    "entity_id": {"type": "string"},
                    "fact": {"type": "string"},
                    "confidence": {
                        "type": "string",
                        "enum": ["high", "medium", "low"],
                    },
                },
                "required": ["entity_type", "entity_id", "fact", "confidence"],
            },
        }
    },
    "required": ["facts"],
}

_EXTRACTION_PROMPT = """Extract durable facts from this legal research conversation.

Rules:
- Only extract facts EXPLICITLY stated in the conversation. Never infer or guess.
- Prefer extracting NOTHING over extracting a low-confidence guess.
- Facts must be self-contained sentences (e.g. "Client ABC Corp is based in Bengaluru").
- Do not duplicate facts already clearly restated with identical meaning.
- If a new statement contradicts an earlier explicit statement in the same conversation,
  include the latest explicit statement only and set confidence to medium.

Conversation:
{conversation}
"""


class StructuredOutputClient(Protocol):
    async def structured_output(
        self,
        prompt: str,
        json_schema: dict[str, Any],
        *,
        model_tier: str = "medium",
    ) -> dict[str, Any]: ...


async def extract_facts_from_session(
    client: StructuredOutputClient,
    *,
    conversation_text: str,
) -> list[ExtractedFact]:
    """Call Reasoning MCP structured_output to extract explicit facts."""
    prompt = _EXTRACTION_PROMPT.format(conversation=conversation_text[:12000])
    result = await client.structured_output(
        prompt,
        _EXTRACTION_SCHEMA,
        model_tier="fast",
    )
    parsed = result.get("parsed") or {}
    raw_facts = parsed.get("facts") or []
    out: list[ExtractedFact] = []
    for item in raw_facts:
        if not isinstance(item, dict):
            continue
        fact = (item.get("fact") or "").strip()
        entity_id = (item.get("entity_id") or "").strip()
        entity_type = (item.get("entity_type") or "").strip()
        if not fact or not entity_id or not entity_type:
            continue
        out.append(
            ExtractedFact(
                entity_type=entity_type,
                entity_id=entity_id,
                fact=fact,
                confidence=(item.get("confidence") or "medium"),
            )
        )
    return out


async def extract_and_store_facts(
    client: StructuredOutputClient,
    store: SemanticFactsStore,
    *,
    tenant_id: str,
    matter_id: str | None,
    session_id: str,
    conversation_text: str,
) -> None:
    """Extract and persist facts; errors are logged, never raised to caller."""
    try:
        facts = await extract_facts_from_session(client, conversation_text=conversation_text)
        if not facts:
            return
        # Sync SQLAlchemy call — offload so it doesn't block the event loop.
        await asyncio.to_thread(
            store.store_extracted_facts,
            tenant_id,
            matter_id,
            session_id,
            facts,
        )
    except Exception:  # noqa: BLE001
        logger.exception(
            "fact_extraction_failed session_id=%s matter_id=%s",
            session_id,
            matter_id,
        )


class BackgroundFactExtractionScheduler:
    """Schedule async fact extraction without blocking the user response."""

    def __init__(
        self,
        client: StructuredOutputClient,
        store: SemanticFactsStore,
    ) -> None:
        self._client = client
        self._store = store
        # asyncio only holds a weak reference to tasks created via
        # loop.create_task — without a strong reference here, a scheduled
        # extraction can be garbage-collected mid-run before it completes.
        self._background_tasks: set[asyncio.Task] = set()

    def schedule(
        self,
        *,
        tenant_id: str,
        matter_id: str | None,
        session_id: str,
        conversation_text: str,
    ) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        task = loop.create_task(
            extract_and_store_facts(
                self._client,
                self._store,
                tenant_id=tenant_id,
                matter_id=matter_id,
                session_id=session_id,
                conversation_text=conversation_text,
            )
        )
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)
